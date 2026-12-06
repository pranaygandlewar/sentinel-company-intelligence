"""Investigation REST API endpoints."""

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.agents.orchestrator import InvestigationOrchestrator
from app.core.config import Settings, get_settings
from app.database import get_db
from app.schemas.investigation import (
    EvidenceRecordResponse,
    InvestigationAnalyzeResponse,
    InvestigationCreateRequest,
    InvestigationDetailResponse,
    InvestigationEventResponse,
    InvestigationEventsListResponse,
    InvestigationEvidenceResponse,
    InvestigationExecuteResponse,
    InvestigationListResponse,
    InvestigationReportResponse,
    InvestigationRunResponse,
    InvestigationSummaryResponse,
    InvestigationVerifyResponse,
    ResearchSourceResponse,
)
from app.services.investigation_service import InvestigationService
from app.services.report_exporter import render_report_markdown

router = APIRouter(prefix="/api/investigations", tags=["Investigations"])


def get_orchestrator(
    settings: Settings = Depends(get_settings),
) -> InvestigationOrchestrator:
    """Provide an InvestigationOrchestrator instance configured from settings."""
    return InvestigationOrchestrator(settings=settings)


@router.get("", response_model=InvestigationListResponse)
def list_investigations(db: Session = Depends(get_db)) -> InvestigationListResponse:
    """List all recorded investigations ordered newest first."""
    investigations = InvestigationService.list_investigations(db)
    items = [InvestigationSummaryResponse.model_validate(item) for item in investigations]
    return InvestigationListResponse(items=items, total=len(items))


@router.post(
    "",
    response_model=InvestigationDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_investigation(
    payload: InvestigationCreateRequest,
    db: Session = Depends(get_db),
) -> InvestigationDetailResponse:
    """Create a new investigation stored with a pending status."""
    investigation = InvestigationService.create_investigation(db, payload)
    return InvestigationDetailResponse(
        id=investigation.id,
        company_name=investigation.company_name,
        website_url=investigation.website_url,
        additional_urls=investigation.additional_urls,
        status=investigation.status,
        error_code=investigation.error_code,
        error_message=investigation.error_message,
        created_at=investigation.created_at,
        updated_at=investigation.updated_at,
        evidence_records=[],
        report=None,
    )


@router.get("/{investigation_id}", response_model=InvestigationDetailResponse)
def get_investigation(
    investigation_id: str,
    db: Session = Depends(get_db),
) -> InvestigationDetailResponse:
    """Retrieve an investigation and its stored evidence ledger entries."""
    investigation = InvestigationService.get_investigation_by_id(db, investigation_id)
    return InvestigationDetailResponse.model_validate(investigation)


@router.delete(
    "/{investigation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_investigation(
    investigation_id: str,
    db: Session = Depends(get_db),
) -> Response:
    """Delete an investigation and cascade-remove its sources, evidence, events, and report."""
    InvestigationService.delete_investigation(db, investigation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{investigation_id}/run", response_model=InvestigationRunResponse)
async def run_investigation(
    investigation_id: str,
    db: Session = Depends(get_db),
    orchestrator: InvestigationOrchestrator = Depends(get_orchestrator),
) -> InvestigationRunResponse:
    """Execute the Research Agent stage for an investigation."""
    investigation, sources_retrieved, events_recorded = await orchestrator.run_research(
        db, investigation_id
    )
    return InvestigationRunResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        sources_retrieved=sources_retrieved,
        events_recorded=events_recorded,
        error_code=investigation.error_code,
        error_message=investigation.error_message,
        updated_at=investigation.updated_at,
    )


@router.post("/{investigation_id}/verify", response_model=InvestigationVerifyResponse)
async def verify_investigation(
    investigation_id: str,
    db: Session = Depends(get_db),
    orchestrator: InvestigationOrchestrator = Depends(get_orchestrator),
) -> InvestigationVerifyResponse:
    """Execute the Evidence Verification Agent stage for an investigation."""
    investigation, counts, events_recorded = await orchestrator.run_verification(
        db, investigation_id
    )
    return InvestigationVerifyResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        claims_verified=counts["total"],
        supported_count=counts["supported"],
        contradicted_count=counts["contradicted"],
        unverified_count=counts["unverified"],
        events_recorded=events_recorded,
        error_message=investigation.error_message,
        updated_at=investigation.updated_at,
    )


@router.post("/{investigation_id}/analyze", response_model=InvestigationAnalyzeResponse)
async def analyze_investigation(
    investigation_id: str,
    db: Session = Depends(get_db),
    orchestrator: InvestigationOrchestrator = Depends(get_orchestrator),
) -> InvestigationAnalyzeResponse:
    """Execute the Intelligence Analysis Agent stage to persist the final report."""
    investigation, report_record, events_recorded = await orchestrator.run_analysis(
        db, investigation_id
    )
    return InvestigationAnalyzeResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        report_id=report_record.id if report_record else None,
        overall_confidence=report_record.overall_confidence if report_record else None,
        events_recorded=events_recorded,
        error_message=investigation.error_message,
        updated_at=investigation.updated_at,
    )


@router.post("/{investigation_id}/execute", response_model=InvestigationExecuteResponse)
async def execute_investigation_pipeline(
    investigation_id: str,
    db: Session = Depends(get_db),
    orchestrator: InvestigationOrchestrator = Depends(get_orchestrator),
) -> InvestigationExecuteResponse:
    """Execute the full Research -> Verification -> Analysis pipeline in sequence."""
    summary = await orchestrator.execute(db, investigation_id)
    investigation = summary["investigation"]
    report_record = summary["report"]
    return InvestigationExecuteResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        sources_retrieved=summary["sources_retrieved"],
        claims_verified=summary["claims_verified"],
        report_id=report_record.id if report_record else None,
        overall_confidence=report_record.overall_confidence if report_record else None,
        events_recorded=summary["events_recorded"],
        error_code=investigation.error_code,
        error_message=investigation.error_message,
        updated_at=investigation.updated_at,
    )


@router.get("/{investigation_id}/report", response_model=InvestigationReportResponse)
def get_investigation_report(
    investigation_id: str,
    db: Session = Depends(get_db),
) -> InvestigationReportResponse:
    """Retrieve the persisted structured intelligence report for an investigation."""
    return InvestigationService.get_investigation_report(db, investigation_id)


@router.get("/{investigation_id}/report/export")
def export_investigation_report(
    investigation_id: str,
    db: Session = Depends(get_db),
) -> Response:
    """Export the persisted intelligence report as Markdown."""
    report = InvestigationService.get_investigation_report(db, investigation_id)
    markdown_body = render_report_markdown(report)
    return Response(
        content=markdown_body,
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="sentinel-report-{investigation_id}.md"'
        },
    )


@router.get("/{investigation_id}/events", response_model=InvestigationEventsListResponse)
def get_investigation_events(
    investigation_id: str,
    db: Session = Depends(get_db),
) -> InvestigationEventsListResponse:
    """Retrieve ordered lifecycle and agent execution events for an investigation."""
    investigation, events = InvestigationService.get_investigation_events(
        db, investigation_id
    )
    return InvestigationEventsListResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        events=[InvestigationEventResponse.model_validate(event) for event in events],
        total=len(events),
    )


@router.get("/{investigation_id}/evidence", response_model=InvestigationEvidenceResponse)
def get_investigation_evidence(
    investigation_id: str,
    db: Session = Depends(get_db),
) -> InvestigationEvidenceResponse:
    """Retrieve persisted research sources and evidence ledger records."""
    investigation, sources = InvestigationService.get_investigation_evidence(
        db, investigation_id
    )
    source_items = [ResearchSourceResponse.model_validate(src) for src in sources]
    record_items = [
        EvidenceRecordResponse.model_validate(rec)
        for rec in investigation.evidence_records
    ]
    return InvestigationEvidenceResponse(
        investigation_id=investigation.id,
        status=investigation.status,
        sources=source_items,
        total_sources=len(source_items),
        evidence_records=record_items,
        total_evidence_records=len(record_items),
    )
