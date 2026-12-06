"""Autonomous Analysis Agent synthesizing verified claims into an intelligence report."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from app.agents.base import AgentStage, BaseAgent
from app.core.config import Settings, get_settings
from app.models.investigation import EvidenceRecord, ResearchSource
from app.services.gemini_service import GeminiService, GeminiServiceError
from app.services.report_validator import (
    ReportValidationError,
    ValidatedReportData,
    validate_analysis_report_output,
)


@dataclass(slots=True)
class AnalysisEventData:
    """Audit event emitted during an Analysis Agent run."""

    stage: str
    event_type: str
    message: str
    source_url: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class AnalysisAgentError(Exception):
    """Raised when AnalysisAgent fails to produce a validly grounded report."""

    def __init__(
        self,
        message: str,
        events: Optional[list[AnalysisEventData]] = None,
    ) -> None:
        super().__init__(message)
        self.events = events or []


class AnalysisAgent(BaseAgent):
    """Synthesizes persisted verified claims and sources into a structured report."""

    stage = AgentStage.ANALYSIS

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def _serialize_claims_for_prompt(claims: list[EvidenceRecord]) -> list[dict[str, Any]]:
        return [
            {
                "claim_id": rec.id,
                "claim": rec.claim,
                "category": rec.category,
                "verdict": rec.verdict,
                "confidence_score": rec.confidence_score,
                "supporting_evidence": rec.supporting_evidence,
                "contradicting_evidence": rec.contradicting_evidence,
            }
            for rec in claims
        ]

    async def run(self, investigation_id: str, context: dict[str, Any]) -> dict[str, Any]:
        """Generate and deterministically validate an intelligence report."""
        company_name = str(context.get("company_name") or "").strip()
        website_url = context.get("website_url")
        claims: list[EvidenceRecord] = list(context.get("claims") or [])
        sources: list[ResearchSource] = list(context.get("sources") or [])

        if not claims:
            raise AnalysisAgentError(
                "Cannot generate intelligence report without verified EvidenceRecord entries."
            )

        events: list[AnalysisEventData] = [
            AnalysisEventData(
                stage=self.stage.value,
                event_type="analysis_started",
                message=f"Starting intelligence synthesis across {len(claims)} verified claim(s).",
                source_url=website_url,
            )
        ]

        claim_payloads = self._serialize_claims_for_prompt(claims)

        try:
            raw_json = await asyncio.to_thread(
                GeminiService.generate_intelligence_report,
                self.settings,
                company_name=company_name,
                website_url=website_url,
                verified_claims=claim_payloads,
            )
        except GeminiServiceError as exc:
            events.append(
                AnalysisEventData(
                    stage=self.stage.value,
                    event_type="analysis_error",
                    message=str(exc),
                    source_url=website_url,
                )
            )
            raise AnalysisAgentError(str(exc), events=events) from exc

        try:
            validated_report: ValidatedReportData = validate_analysis_report_output(
                raw_json, claims, sources
            )
        except ReportValidationError as exc:
            events.append(
                AnalysisEventData(
                    stage=self.stage.value,
                    event_type="analysis_error",
                    message=str(exc),
                    source_url=website_url,
                )
            )
            raise AnalysisAgentError(str(exc), events=events) from exc

        if (
            validated_report.rejected_statements > 0
            or validated_report.rejected_claim_ids > 0
            or validated_report.rejected_inferences > 0
        ):
            events.append(
                AnalysisEventData(
                    stage=self.stage.value,
                    event_type="report_sanitized",
                    message=(
                        f"Deterministic validator discarded {validated_report.rejected_statements} "
                        f"unsupported statement(s), {validated_report.rejected_claim_ids} invalid claim "
                        f"reference(s), and {validated_report.rejected_inferences} ungrounded inference(s)."
                    ),
                    source_url=website_url,
                )
            )

        events.append(
            AnalysisEventData(
                stage=self.stage.value,
                event_type="report_validated",
                message=(
                    f"Validated report referencing {len(validated_report.verified_claim_ids)} claim(s) "
                    f"with overall confidence {validated_report.overall_confidence:.2f} "
                    f"({validated_report.confidence_label})."
                ),
                source_url=website_url,
            )
        )

        return {
            "investigation_id": investigation_id,
            "report": validated_report,
            "events": events,
        }
