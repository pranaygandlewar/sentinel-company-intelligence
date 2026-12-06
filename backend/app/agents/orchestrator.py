"""Pipeline orchestrator coordinating autonomous investigation stages."""

import json
from typing import Any, Optional
import httpx
from sqlalchemy import asc, delete, select
from sqlalchemy.orm import Session

from app.agents.analysis_agent import (
    AnalysisAgent,
    AnalysisAgentError,
    AnalysisEventData,
)
from app.agents.base import AgentStage
from app.agents.research_agent import (
    ResearchAgent,
    ResearchAgentError,
    ResearchEventData,
    RetrievedSourceData,
)
from app.agents.verification_agent import (
    VerificationAgent,
    VerificationAgentError,
    VerificationEventData,
)
from app.core.config import Settings, get_settings
from app.core.errors import SentinelAPIError
from app.models.investigation import (
    EvidenceRecord,
    EvidenceVerdict,
    Investigation,
    InvestigationEvent,
    InvestigationReport,
    InvestigationStatus,
    ResearchSource,
    utc_now,
)
from app.services.evidence_validator import ValidatedClaim
from app.services.investigation_service import InvestigationService
from app.services.report_validator import ValidatedReportData


class InvestigationOrchestrator:
    """Coordinates Research, Verification, and Analysis pipeline stages.

    Full lifecycle:
    PENDING -> RESEARCHING -> RESEARCH_COMPLETED -> VERIFYING -> VERIFIED -> ANALYZING -> COMPLETED
    (transitions to FAILED on any unrecoverable stage failure).
    """

    PIPELINE_ORDER: tuple[AgentStage, ...] = (
        AgentStage.RESEARCH,
        AgentStage.VERIFICATION,
        AgentStage.ANALYSIS,
    )

    def __init__(
        self,
        settings: Optional[Settings] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.transport = transport

    async def execute(
        self,
        db: Session,
        investigation_id: str,
    ) -> dict[str, Any]:
        """Execute the full end-to-end Research -> Verification -> Analysis pipeline."""
        investigation, sources_retrieved, research_events = await self.run_research(
            db, investigation_id
        )
        if investigation.status == InvestigationStatus.FAILED.value:
            return {
                "investigation": investigation,
                "sources_retrieved": sources_retrieved,
                "claims_verified": 0,
                "report": None,
                "events_recorded": research_events,
            }

        investigation, verify_counts, verify_events = await self.run_verification(
            db, investigation_id
        )
        total_events = research_events + verify_events
        if investigation.status == InvestigationStatus.FAILED.value:
            return {
                "investigation": investigation,
                "sources_retrieved": sources_retrieved,
                "claims_verified": verify_counts.get("total", 0),
                "report": None,
                "events_recorded": total_events,
            }

        investigation, report_record, analysis_events = await self.run_analysis(
            db, investigation_id
        )
        total_events += analysis_events
        return {
            "investigation": investigation,
            "sources_retrieved": sources_retrieved,
            "claims_verified": verify_counts.get("total", 0),
            "report": report_record,
            "events_recorded": total_events,
        }

    async def run_research(
        self,
        db: Session,
        investigation_id: str,
    ) -> tuple[Investigation, int, int]:
        """Run the Research Agent for an investigation with real state transitions."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)

        if investigation.status == InvestigationStatus.RESEARCHING.value:
            raise SentinelAPIError(
                status_code=409,
                code="INVESTIGATION_ALREADY_RUNNING",
                message=f"Investigation '{investigation_id}' is currently executing research.",
            )

        if not investigation.website_url and not investigation.additional_urls:
            raise SentinelAPIError(
                status_code=400,
                code="MISSING_WEBSITE_URL",
                message="A valid website_url or additional_urls is required to run the Research Agent.",
            )

        # Clear previously retrieved research sources, evidence, and report on re-run
        db.execute(
            delete(InvestigationReport).where(
                InvestigationReport.investigation_id == investigation.id
            )
        )
        db.execute(
            delete(EvidenceRecord).where(EvidenceRecord.investigation_id == investigation.id)
        )
        db.execute(
            delete(ResearchSource).where(ResearchSource.investigation_id == investigation.id)
        )

        previous_status = investigation.status
        investigation.status = InvestigationStatus.RESEARCHING.value
        investigation.error_code = None
        investigation.error_message = None
        db.add(
            InvestigationEvent(
                investigation_id=investigation.id,
                stage=AgentStage.RESEARCH.value,
                event_type="status_changed",
                message=f"Status transitioned from '{previous_status}' to 'researching'.",
                source_url=investigation.website_url,
            )
        )
        db.commit()
        db.refresh(investigation)

        events_added = 1
        agent = ResearchAgent(settings=self.settings, transport=self.transport)

        try:
            result = await agent.run(
                investigation.id,
                {
                    "company_name": investigation.company_name,
                    "website_url": investigation.website_url,
                    "additional_urls": investigation.additional_urls,
                },
            )
            sources: list[RetrievedSourceData] = result.get("sources", [])
            agent_events: list[ResearchEventData] = result.get("events", [])
            homepage_warning: Optional[str] = result.get("homepage_warning")
            homepage_error_code: Optional[str] = result.get("homepage_error_code")

            for event in agent_events:
                db.add(
                    InvestigationEvent(
                        investigation_id=investigation.id,
                        stage=event.stage,
                        event_type=event.event_type,
                        message=event.message,
                        source_url=event.source_url,
                        details_json=json.dumps(event.details),
                        created_at=event.created_at,
                    )
                )
                events_added += 1

            if not sources:
                raise ResearchAgentError("Research Agent retrieved zero valid public sources.")

            for src in sources:
                db.add(
                    ResearchSource(
                        investigation_id=investigation.id,
                        source_url=src.source_url,
                        canonical_url=src.canonical_url,
                        page_title=src.page_title,
                        meta_description=src.meta_description,
                        headings_json=json.dumps(src.headings),
                        extracted_text=src.extracted_text,
                        extracted_facts_json=json.dumps(src.extracted_facts),
                        content_hash=src.content_hash,
                        http_status=src.http_status,
                        retrieval_status=src.retrieval_status,
                        is_truncated=src.is_truncated,
                        bytes_retrieved=src.bytes_retrieved,
                        retrieved_at=src.retrieved_at,
                    )
                )

            investigation.status = InvestigationStatus.RESEARCH_COMPLETED.value
            investigation.error_code = homepage_error_code
            investigation.error_message = homepage_warning
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.RESEARCH.value,
                    event_type="research_completed",
                    message=(
                        f"Research completed with {len(sources)} source(s) persisted. "
                        + (
                            f"Note: {homepage_warning} "
                            if homepage_warning
                            else ""
                        )
                        + "Awaiting verification and analysis stages."
                    ),
                    source_url=investigation.website_url,
                )
            )
            events_added += 1

            db.commit()
            db.refresh(investigation)
            return investigation, len(sources), events_added

        except ResearchAgentError as exc:
            for event in exc.events:
                db.add(
                    InvestigationEvent(
                        investigation_id=investigation.id,
                        stage=event.stage,
                        event_type=event.event_type,
                        message=event.message,
                        source_url=event.source_url,
                        details_json=json.dumps(event.details),
                        created_at=event.created_at,
                    )
                )
                events_added += 1

            # Retain any valid sources already collected before failure
            for src in exc.partial_sources:
                db.add(
                    ResearchSource(
                        investigation_id=investigation.id,
                        source_url=src.source_url,
                        canonical_url=src.canonical_url,
                        page_title=src.page_title,
                        meta_description=src.meta_description,
                        headings_json=json.dumps(src.headings),
                        extracted_text=src.extracted_text,
                        extracted_facts_json=json.dumps(src.extracted_facts),
                        content_hash=src.content_hash,
                        http_status=src.http_status,
                        retrieval_status=src.retrieval_status,
                        is_truncated=src.is_truncated,
                        bytes_retrieved=src.bytes_retrieved,
                        retrieved_at=src.retrieved_at,
                    )
                )

            error_text = str(exc)
            investigation.status = InvestigationStatus.FAILED.value
            investigation.error_code = exc.error_code
            investigation.error_message = error_text
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.RESEARCH.value,
                    event_type="research_failed",
                    message=error_text,
                    source_url=investigation.website_url,
                )
            )
            events_added += 1
            db.commit()
            db.refresh(investigation)
            return investigation, len(exc.partial_sources), events_added

        except Exception as exc:
            error_text = f"Unexpected research failure: {type(exc).__name__}."
            investigation.status = InvestigationStatus.FAILED.value
            investigation.error_code = "unexpected_error"
            investigation.error_message = error_text
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.RESEARCH.value,
                    event_type="research_failed",
                    message=error_text,
                    source_url=investigation.website_url,
                )
            )
            events_added += 1
            db.commit()
            db.refresh(investigation)
            return investigation, 0, events_added

    async def run_verification(
        self,
        db: Session,
        investigation_id: str,
    ) -> tuple[Investigation, dict[str, int], int]:
        """Run the Verification Agent on persisted ResearchSource records."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)

        if investigation.status == InvestigationStatus.VERIFYING.value:
            raise SentinelAPIError(
                status_code=409,
                code="INVESTIGATION_ALREADY_VERIFYING",
                message=f"Investigation '{investigation_id}' is currently verifying evidence.",
            )

        sources = list(
            db.scalars(
                select(ResearchSource)
                .where(ResearchSource.investigation_id == investigation.id)
                .order_by(asc(ResearchSource.retrieved_at))
            ).all()
        )

        if (
            investigation.status
            in {InvestigationStatus.PENDING.value, InvestigationStatus.RESEARCHING.value}
            or not sources
        ):
            raise SentinelAPIError(
                status_code=400,
                code="RESEARCH_REQUIRED",
                message="Research must be completed with persisted sources before running verification.",
            )

        # Persist intermediate state: clear prior evidence/report and enter VERIFYING
        db.execute(
            delete(InvestigationReport).where(
                InvestigationReport.investigation_id == investigation.id
            )
        )
        db.execute(
            delete(EvidenceRecord).where(EvidenceRecord.investigation_id == investigation.id)
        )
        previous_status = investigation.status
        investigation.status = InvestigationStatus.VERIFYING.value
        investigation.error_code = None
        investigation.error_message = None
        db.add(
            InvestigationEvent(
                investigation_id=investigation.id,
                stage=AgentStage.VERIFICATION.value,
                event_type="status_changed",
                message=f"Status transitioned from '{previous_status}' to 'verifying'.",
                source_url=investigation.website_url,
            )
        )
        db.commit()
        db.refresh(investigation)

        events_added = 1
        agent = VerificationAgent(settings=self.settings)

        try:
            result = await agent.run(
                investigation.id,
                {
                    "company_name": investigation.company_name,
                    "website_url": investigation.website_url,
                    "sources": sources,
                },
            )
            validated_claims: list[ValidatedClaim] = result.get("claims", [])
            agent_events: list[VerificationEventData] = result.get("events", [])

            for event in agent_events:
                db.add(
                    InvestigationEvent(
                        investigation_id=investigation.id,
                        stage=event.stage,
                        event_type=event.event_type,
                        message=event.message,
                        source_url=event.source_url,
                        created_at=event.created_at,
                    )
                )
                events_added += 1

            db.flush()

            verified_timestamp = utc_now()
            counts = {
                "total": len(validated_claims),
                "supported": 0,
                "contradicted": 0,
                "unverified": 0,
            }

            for claim in validated_claims:
                if claim.verdict == EvidenceVerdict.SUPPORTED:
                    counts["supported"] += 1
                elif claim.verdict == EvidenceVerdict.CONTRADICTED:
                    counts["contradicted"] += 1
                else:
                    counts["unverified"] += 1

                db.add(
                    EvidenceRecord(
                        investigation_id=investigation.id,
                        claim=claim.claim_text,
                        category=claim.category,
                        source_name=claim.primary_source_name,
                        source_url=claim.primary_source_url,
                        evidence_excerpt=claim.primary_excerpt,
                        supporting_evidence_json=json.dumps(
                            [ref.to_dict() for ref in claim.supporting_evidence]
                        ),
                        contradicting_evidence_json=json.dumps(
                            [ref.to_dict() for ref in claim.contradicting_evidence]
                        ),
                        verdict=claim.verdict.value,
                        confidence_score=claim.confidence_score,
                        verified_at=verified_timestamp,
                    )
                )

            investigation.status = InvestigationStatus.VERIFIED.value
            investigation.error_message = None
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.VERIFICATION.value,
                    event_type="verification_completed",
                    message=(
                        f"Verification completed: {counts['supported']} Supported, "
                        f"{counts['contradicted']} Contradicted, "
                        f"{counts['unverified']} Unverified."
                    ),
                    source_url=investigation.website_url,
                )
            )
            events_added += 1

            db.commit()
            db.refresh(investigation)
            return investigation, counts, events_added

        except VerificationAgentError as exc:
            for event in exc.events:
                db.add(
                    InvestigationEvent(
                        investigation_id=investigation.id,
                        stage=event.stage,
                        event_type=event.event_type,
                        message=event.message,
                        source_url=event.source_url,
                        created_at=event.created_at,
                    )
                )
                events_added += 1

            error_text = str(exc)
            investigation.status = InvestigationStatus.FAILED.value
            investigation.error_message = error_text
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.VERIFICATION.value,
                    event_type="verification_failed",
                    message=error_text,
                    source_url=investigation.website_url,
                )
            )
            events_added += 1
            db.commit()
            db.refresh(investigation)
            return investigation, {"total": 0, "supported": 0, "contradicted": 0, "unverified": 0}, events_added

        except Exception as exc:
            error_text = f"Unexpected verification failure: {type(exc).__name__}."
            investigation.status = InvestigationStatus.FAILED.value
            investigation.error_message = error_text
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.VERIFICATION.value,
                    event_type="verification_failed",
                    message=error_text,
                    source_url=investigation.website_url,
                )
            )
            events_added += 1
            db.commit()
            db.refresh(investigation)
            return investigation, {"total": 0, "supported": 0, "contradicted": 0, "unverified": 0}, events_added

    async def run_analysis(
        self,
        db: Session,
        investigation_id: str,
    ) -> tuple[Investigation, Optional[InvestigationReport], int]:
        """Run the Analysis Agent to synthesize and persist the intelligence report."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)

        if investigation.status == InvestigationStatus.ANALYZING.value:
            raise SentinelAPIError(
                status_code=409,
                code="INVESTIGATION_ALREADY_ANALYZING",
                message=f"Investigation '{investigation_id}' is currently generating its report.",
            )

        claims = list(
            db.scalars(
                select(EvidenceRecord)
                .where(EvidenceRecord.investigation_id == investigation.id)
                .order_by(asc(EvidenceRecord.created_at))
            ).all()
        )
        sources = list(
            db.scalars(
                select(ResearchSource)
                .where(ResearchSource.investigation_id == investigation.id)
                .order_by(asc(ResearchSource.retrieved_at))
            ).all()
        )

        if (
            investigation.status
            in {
                InvestigationStatus.PENDING.value,
                InvestigationStatus.RESEARCHING.value,
                InvestigationStatus.RESEARCH_COMPLETED.value,
                InvestigationStatus.VERIFYING.value,
            }
            or not claims
        ):
            raise SentinelAPIError(
                status_code=400,
                code="VERIFICATION_REQUIRED",
                message="Evidence verification must be completed with persisted claims before running analysis.",
            )

        # Clear any prior report and persist ANALYZING transition
        db.execute(
            delete(InvestigationReport).where(
                InvestigationReport.investigation_id == investigation.id
            )
        )
        previous_status = investigation.status
        investigation.status = InvestigationStatus.ANALYZING.value
        investigation.error_code = None
        investigation.error_message = None
        db.add(
            InvestigationEvent(
                investigation_id=investigation.id,
                stage=AgentStage.ANALYSIS.value,
                event_type="status_changed",
                message=f"Status transitioned from '{previous_status}' to 'analyzing'.",
                source_url=investigation.website_url,
            )
        )
        db.commit()
        db.refresh(investigation)

        events_added = 1
        agent = AnalysisAgent(settings=self.settings)

        try:
            result = await agent.run(
                investigation.id,
                {
                    "company_name": investigation.company_name,
                    "website_url": investigation.website_url,
                    "claims": claims,
                    "sources": sources,
                },
            )
            validated_report: ValidatedReportData = result["report"]
            agent_events: list[AnalysisEventData] = result.get("events", [])

            for event in agent_events:
                db.add(
                    InvestigationEvent(
                        investigation_id=investigation.id,
                        stage=event.stage,
                        event_type=event.event_type,
                        message=event.message,
                        source_url=event.source_url,
                        created_at=event.created_at,
                    )
                )
                events_added += 1

            report_record = InvestigationReport(
                investigation_id=investigation.id,
                report_status="generated",
                executive_summary=validated_report.executive_summary,
                sections_json=json.dumps(validated_report.sections),
                verified_claim_ids_json=json.dumps(validated_report.verified_claim_ids),
                analytical_inferences_json=json.dumps(validated_report.analytical_inferences),
                information_gaps_json=json.dumps(validated_report.information_gaps),
                overall_confidence=validated_report.overall_confidence,
                confidence_label=validated_report.confidence_label,
                generated_at=utc_now(),
            )
            db.add(report_record)
            # Persist report before marking investigation COMPLETED
            db.flush()

            investigation.status = InvestigationStatus.COMPLETED.value
            investigation.error_message = None
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.ANALYSIS.value,
                    event_type="analysis_completed",
                    message=(
                        f"Intelligence report generated (confidence: "
                        f"{validated_report.overall_confidence:.2f} / "
                        f"{validated_report.confidence_label})."
                    ),
                    source_url=investigation.website_url,
                )
            )
            events_added += 1

            db.commit()
            db.refresh(report_record)
            db.refresh(investigation)
            return investigation, report_record, events_added

        except AnalysisAgentError as exc:
            for event in exc.events:
                db.add(
                    InvestigationEvent(
                        investigation_id=investigation.id,
                        stage=event.stage,
                        event_type=event.event_type,
                        message=event.message,
                        source_url=event.source_url,
                        created_at=event.created_at,
                    )
                )
                events_added += 1

            error_text = str(exc)
            investigation.status = InvestigationStatus.FAILED.value
            investigation.error_message = error_text
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.ANALYSIS.value,
                    event_type="analysis_failed",
                    message=error_text,
                    source_url=investigation.website_url,
                )
            )
            events_added += 1
            db.commit()
            db.refresh(investigation)
            return investigation, None, events_added

        except Exception as exc:
            error_text = f"Unexpected analysis failure: {type(exc).__name__}."
            investigation.status = InvestigationStatus.FAILED.value
            investigation.error_message = error_text
            db.add(
                InvestigationEvent(
                    investigation_id=investigation.id,
                    stage=AgentStage.ANALYSIS.value,
                    event_type="analysis_failed",
                    message=error_text,
                    source_url=investigation.website_url,
                )
            )
            events_added += 1
            db.commit()
            db.refresh(investigation)
            return investigation, None, events_added
