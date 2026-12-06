"""Pydantic schemas for investigations, evidence records, and reports."""

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.url_security import URLSecurityError, validate_and_normalize_url
from app.models.investigation import EvidenceVerdict, InvestigationStatus


class InvestigationCreateRequest(BaseModel):
    """Payload to create a new company investigation."""

    company_name: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="Target company name to investigate.",
        examples=["Anthropic"],
    )
    website_url: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Optional official company website URL (http:// or https://).",
        examples=["https://www.anthropic.com"],
    )
    additional_urls: List[str] = Field(
        default_factory=list,
        max_length=10,
        description="Optional additional public company URLs (e.g., About, Newsroom, Investor Relations).",
    )

    @field_validator("company_name")
    @classmethod
    def validate_company_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("company_name must not be empty or whitespace only.")
        return cleaned

    @field_validator("website_url")
    @classmethod
    def validate_website_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            return validate_and_normalize_url(cleaned)
        except URLSecurityError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("additional_urls")
    @classmethod
    def validate_additional_urls(cls, values: List[str]) -> List[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in values:
            cleaned = (raw or "").strip()
            if not cleaned:
                continue
            try:
                norm = validate_and_normalize_url(cleaned)
            except URLSecurityError as exc:
                raise ValueError(f"Invalid additional URL '{cleaned}': {exc}") from exc
            if norm not in seen:
                seen.add(norm)
                normalized.append(norm)
        return normalized


class EvidenceReferenceSchema(BaseModel):
    """Traceable reference linking an evidence claim to a persisted ResearchSource."""

    source_id: str
    source_url: str
    source_name: str
    excerpt: str


class EvidenceRecordResponse(BaseModel):
    """Serialized evidence ledger entry."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    investigation_id: str
    claim: str
    category: str = "general"
    source_name: str
    source_url: str
    evidence_excerpt: str
    supporting_evidence: List[EvidenceReferenceSchema] = Field(default_factory=list)
    contradicting_evidence: List[EvidenceReferenceSchema] = Field(default_factory=list)
    verdict: EvidenceVerdict
    confidence_score: float = Field(ge=0.0, le=1.0)
    verified_at: Optional[datetime] = None
    created_at: datetime


class InvestigationReportSummary(BaseModel):
    """Structured final report sections (populated by Analysis Agent in a later phase)."""

    executive_summary: Optional[str] = None
    verified_findings: List[str] = Field(default_factory=list)
    contradictions: List[str] = Field(default_factory=list)
    unverified_claims: List[str] = Field(default_factory=list)
    sources: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)


class InvestigationSummaryResponse(BaseModel):
    """Summary representation of an investigation for list endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    company_name: str
    website_url: Optional[str] = None
    additional_urls: List[str] = Field(default_factory=list)
    status: InvestigationStatus
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class InvestigationDetailResponse(InvestigationSummaryResponse):
    """Detailed representation of a single investigation."""

    evidence_records: List[EvidenceRecordResponse] = Field(default_factory=list)
    report: Optional[InvestigationReportSummary] = None


class InvestigationListResponse(BaseModel):
    """Collection response for listing investigations."""

    items: List[InvestigationSummaryResponse]
    total: int


class ResearchSourceResponse(BaseModel):
    """Serialized retrieved web source persisted by the Research Agent."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    investigation_id: str
    source_url: str
    canonical_url: str
    page_title: str
    meta_description: Optional[str] = None
    headings: List[str] = Field(default_factory=list)
    extracted_text: str
    extracted_facts: List[str] = Field(default_factory=list)
    content_hash: str
    http_status: Optional[int] = None
    retrieval_status: str
    is_truncated: bool = False
    bytes_retrieved: Optional[int] = None
    error_detail: Optional[str] = None
    retrieved_at: datetime


class InvestigationEventResponse(BaseModel):
    """Serialized audit event emitted during an investigation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    investigation_id: str
    stage: str
    event_type: str
    message: str
    source_url: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class InvestigationEventsListResponse(BaseModel):
    """Response for GET /api/investigations/{id}/events."""

    investigation_id: str
    status: InvestigationStatus
    events: List[InvestigationEventResponse]
    total: int


class InvestigationEvidenceResponse(BaseModel):
    """Response for GET /api/investigations/{id}/evidence."""

    investigation_id: str
    status: InvestigationStatus
    sources: List[ResearchSourceResponse] = Field(default_factory=list)
    total_sources: int
    evidence_records: List[EvidenceRecordResponse] = Field(default_factory=list)
    total_evidence_records: int


class InvestigationRunResponse(BaseModel):
    """Response returned after running the investigation pipeline stage."""

    investigation_id: str
    status: InvestigationStatus
    sources_retrieved: int
    events_recorded: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    updated_at: datetime


class GroundedReportStatementSchema(BaseModel):
    """Factual report statement strictly linked to persisted verified claim IDs."""

    statement: str
    claim_ids: List[str] = Field(default_factory=list)


class AnalyticalInferenceSchema(BaseModel):
    """Explicitly labeled analytical inference derived from verified claims."""

    inference: str
    based_on_claim_ids: List[str] = Field(default_factory=list)
    confidence_note: str = ""
    is_inference: bool = True


class ReportSourceReferenceSchema(BaseModel):
    """Persisted source attribution included in the intelligence report."""

    source_id: str
    source_url: str
    page_title: str
    retrieval_status: str
    is_truncated: bool = False
    retrieved_at: Optional[datetime] = None


class ConfidenceAssessmentSchema(BaseModel):
    """Overall confidence summary computed deterministically from verified evidence."""

    overall_confidence: float = Field(ge=0.0, le=1.0)
    confidence_label: str
    rationale: str
    supported_claims: int = 0
    contradicted_claims: int = 0
    unverified_claims: int = 0


class InvestigationReportResponse(BaseModel):
    """Full 12-section structured intelligence report returned by GET /api/investigations/{id}/report."""

    id: str
    investigation_id: str
    company_name: str
    website_url: Optional[str] = None
    report_status: str
    generated_at: datetime
    updated_at: datetime
    company_overview: List[GroundedReportStatementSchema] = Field(default_factory=list)
    executive_summary: Optional[str] = None
    executive_summary_statements: List[GroundedReportStatementSchema] = Field(default_factory=list)
    company_identity_and_background: List[GroundedReportStatementSchema] = Field(default_factory=list)
    products_and_services: List[GroundedReportStatementSchema] = Field(default_factory=list)
    business_activities: List[GroundedReportStatementSchema] = Field(default_factory=list)
    corporate_governance_and_audit: List[GroundedReportStatementSchema] = Field(default_factory=list)
    verified_findings: List[GroundedReportStatementSchema] = Field(default_factory=list)
    contradictions: List[GroundedReportStatementSchema] = Field(default_factory=list)
    unverified_claims: List[GroundedReportStatementSchema] = Field(default_factory=list)
    analytical_assessment: List[AnalyticalInferenceSchema] = Field(default_factory=list)
    information_gaps_and_limitations: List[str] = Field(default_factory=list)
    sources_and_evidence_references: List[ReportSourceReferenceSchema] = Field(default_factory=list)
    overall_confidence_assessment: ConfidenceAssessmentSchema
    verified_claim_ids: List[str] = Field(default_factory=list)


class InvestigationAnalyzeResponse(BaseModel):
    """Response returned after running the Analysis Agent stage."""

    investigation_id: str
    status: InvestigationStatus
    report_id: Optional[str] = None
    overall_confidence: Optional[float] = None
    events_recorded: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    updated_at: datetime


class InvestigationExecuteResponse(BaseModel):
    """Response returned after running the full end-to-end investigation pipeline."""

    investigation_id: str
    status: InvestigationStatus
    sources_retrieved: int = 0
    claims_verified: int = 0
    report_id: Optional[str] = None
    overall_confidence: Optional[float] = None
    events_recorded: int
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    updated_at: datetime


class InvestigationVerifyResponse(BaseModel):
    """Response returned after running the Verification Agent stage."""

    investigation_id: str
    status: InvestigationStatus
    claims_verified: int
    supported_count: int
    contradicted_count: int
    unverified_count: int
    events_recorded: int
    error_message: Optional[str] = None
    updated_at: datetime
