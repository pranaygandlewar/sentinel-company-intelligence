"""Service layer for managing investigation lifecycle, events, and evidence."""

import json
from typing import Optional
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import SentinelAPIError
from app.models.investigation import (
    Investigation,
    InvestigationEvent,
    InvestigationReport,
    InvestigationStatus,
    ResearchSource,
)
from app.schemas.investigation import (
    ConfidenceAssessmentSchema,
    InvestigationCreateRequest,
    InvestigationReportResponse,
)


class InvestigationService:
    """Encapsulates persistence and retrieval logic for investigations."""

    @staticmethod
    def create_investigation(
        db: Session,
        payload: InvestigationCreateRequest,
    ) -> Investigation:
        """Create and persist a new investigation in pending state."""
        filtered_additional = [
            url for url in payload.additional_urls if url != payload.website_url
        ]
        investigation = Investigation(
            company_name=payload.company_name,
            website_url=payload.website_url,
            additional_urls_json=json.dumps(filtered_additional),
            status=InvestigationStatus.PENDING.value,
        )
        db.add(investigation)
        db.flush()

        db.add(
            InvestigationEvent(
                investigation_id=investigation.id,
                stage="lifecycle",
                event_type="investigation_created",
                message=f"Investigation created for '{investigation.company_name}' with status 'pending'.",
                source_url=investigation.website_url,
            )
        )
        db.commit()
        db.refresh(investigation)
        return investigation

    @staticmethod
    def list_investigations(db: Session) -> list[Investigation]:
        """Return all investigations ordered newest first."""
        stmt = select(Investigation).order_by(desc(Investigation.created_at))
        return list(db.scalars(stmt).all())

    @staticmethod
    def get_investigation_by_id(
        db: Session,
        investigation_id: str,
    ) -> Investigation:
        """Retrieve a single investigation with its evidence ledger entries."""
        stmt = (
            select(Investigation)
            .options(
                selectinload(Investigation.evidence_records),
                selectinload(Investigation.report_record),
            )
            .where(Investigation.id == investigation_id)
        )
        investigation: Optional[Investigation] = db.scalars(stmt).first()
        if investigation is None:
            raise SentinelAPIError(
                status_code=404,
                code="INVESTIGATION_NOT_FOUND",
                message=f"Investigation '{investigation_id}' was not found.",
            )
        return investigation

    @staticmethod
    def get_investigation_events(
        db: Session,
        investigation_id: str,
    ) -> tuple[Investigation, list[InvestigationEvent]]:
        """Retrieve ordered lifecycle and agent events for an investigation."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)
        stmt = (
            select(InvestigationEvent)
            .where(InvestigationEvent.investigation_id == investigation.id)
            .order_by(asc(InvestigationEvent.created_at))
        )
        events = list(db.scalars(stmt).all())
        return investigation, events

    @staticmethod
    def get_investigation_evidence(
        db: Session,
        investigation_id: str,
    ) -> tuple[Investigation, list[ResearchSource]]:
        """Retrieve persisted research sources and evidence ledger entries."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)
        stmt = (
            select(ResearchSource)
            .where(ResearchSource.investigation_id == investigation.id)
            .order_by(asc(ResearchSource.retrieved_at))
        )
        sources = list(db.scalars(stmt).all())
        return investigation, sources

    @staticmethod
    def delete_investigation(
        db: Session,
        investigation_id: str,
    ) -> None:
        """Delete an investigation and all cascade-owned records."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)
        db.delete(investigation)
        db.commit()

    @staticmethod
    def get_investigation_report(
        db: Session,
        investigation_id: str,
    ) -> InvestigationReportResponse:
        """Retrieve and deserialize the persisted structured intelligence report."""
        investigation = InvestigationService.get_investigation_by_id(db, investigation_id)
        report: Optional[InvestigationReport] = investigation.report_record
        if report is None:
            raise SentinelAPIError(
                status_code=404,
                code="REPORT_NOT_FOUND",
                message=f"No intelligence report has been generated for investigation '{investigation_id}'.",
            )

        sections = report.sections
        conf_data = sections.get("overall_confidence_assessment") or {
            "overall_confidence": report.overall_confidence,
            "confidence_label": report.confidence_label,
            "rationale": "",
        }
        return InvestigationReportResponse(
            id=report.id,
            investigation_id=investigation.id,
            company_name=investigation.company_name,
            website_url=investigation.website_url,
            report_status=report.report_status,
            generated_at=report.generated_at,
            updated_at=report.updated_at,
            company_overview=sections.get("company_overview", []),
            executive_summary=report.executive_summary,
            executive_summary_statements=sections.get("executive_summary_statements", []),
            company_identity_and_background=sections.get(
                "company_identity_and_background", []
            ),
            products_and_services=sections.get("products_and_services", []),
            business_activities=sections.get("business_activities", []),
            corporate_governance_and_audit=sections.get(
                "corporate_governance_and_audit", []
            ),
            verified_findings=sections.get("verified_findings", []),
            contradictions=sections.get("contradictions", []),
            unverified_claims=sections.get("unverified_claims", []),
            analytical_assessment=report.analytical_inferences,
            information_gaps_and_limitations=report.information_gaps,
            sources_and_evidence_references=sections.get(
                "sources_and_evidence_references", []
            ),
            overall_confidence_assessment=ConfidenceAssessmentSchema.model_validate(
                conf_data
            ),
            verified_claim_ids=report.verified_claim_ids,
        )
