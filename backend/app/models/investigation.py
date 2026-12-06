"""SQLAlchemy ORM models for company investigations and evidence records."""

from datetime import datetime, timezone
from enum import Enum
import json
import uuid
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class InvestigationStatus(str, Enum):
    """Lifecycle states of a SENTINEL company investigation."""

    PENDING = "pending"
    RESEARCHING = "researching"
    RESEARCH_COMPLETED = "research_completed"
    VERIFYING = "verifying"
    VERIFIED = "verified"
    ANALYZING = "analyzing"
    COMPLETED = "completed"
    FAILED = "failed"


class EvidenceVerdict(str, Enum):
    """Verification outcomes supported by the SENTINEL Evidence Ledger."""

    SUPPORTED = "Supported"
    CONTRADICTED = "Contradicted"
    UNVERIFIED = "Unverified"


def utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class Investigation(Base):
    """Represents a company intelligence investigation record."""

    __tablename__ = "investigations"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    company_name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    additional_urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=InvestigationStatus.PENDING.value,
        index=True,
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    evidence_records: Mapped[list["EvidenceRecord"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="EvidenceRecord.created_at.asc()",
    )
    research_sources: Mapped[list["ResearchSource"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="ResearchSource.retrieved_at.asc()",
    )
    events: Mapped[list["InvestigationEvent"]] = relationship(
        back_populates="investigation",
        cascade="all, delete-orphan",
        order_by="InvestigationEvent.created_at.asc()",
    )
    report_record: Mapped["InvestigationReport | None"] = relationship(
        back_populates="investigation",
        uselist=False,
        cascade="all, delete-orphan",
    )

    @property
    def additional_urls(self) -> list[str]:
        """Deserialize stored additional public company URLs."""
        try:
            data = json.loads(self.additional_urls_json or "[]")
            return [str(item) for item in data] if isinstance(data, list) else []
        except Exception:
            return []

    @property
    def report(self) -> dict | None:
        """Backward-compatible report summary projection for InvestigationDetailResponse."""
        if self.report_record is None:
            return None
        sections = self.report_record.sections
        sources = sections.get("sources_and_evidence_references", [])
        return {
            "executive_summary": self.report_record.executive_summary,
            "verified_findings": [
                item["statement"]
                for item in sections.get("verified_findings", [])
                if isinstance(item, dict) and item.get("statement")
            ],
            "contradictions": [
                item["statement"]
                for item in sections.get("contradictions", [])
                if isinstance(item, dict) and item.get("statement")
            ],
            "unverified_claims": [
                item["statement"]
                for item in sections.get("unverified_claims", [])
                if isinstance(item, dict) and item.get("statement")
            ],
            "sources": [
                src.get("source_url", "")
                for src in sources
                if isinstance(src, dict) and src.get("source_url")
            ],
            "limitations": self.report_record.information_gaps,
        }


class ResearchSource(Base):
    """Represents a retrieved public web source and its extracted company content."""

    __tablename__ = "research_sources"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    investigation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(1000), nullable=False, index=True)
    page_title: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    meta_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    headings_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    extracted_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extracted_facts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retrieval_status: Mapped[str] = mapped_column(String(32), nullable=False, default="retrieved")
    is_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    bytes_retrieved: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    investigation: Mapped[Investigation] = relationship(back_populates="research_sources")

    @property
    def headings(self) -> list[str]:
        """Deserialize stored JSON headings list."""
        try:
            data = json.loads(self.headings_json or "[]")
            return [str(item) for item in data] if isinstance(data, list) else []
        except Exception:
            return []

    @property
    def extracted_facts(self) -> list[str]:
        """Deserialize stored JSON extracted facts list."""
        try:
            data = json.loads(self.extracted_facts_json or "[]")
            return [str(item) for item in data] if isinstance(data, list) else []
        except Exception:
            return []


class InvestigationEvent(Base):
    """Audit timeline event emitted during an investigation's lifecycle."""

    __tablename__ = "investigation_events"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    investigation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    details_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    investigation: Mapped[Investigation] = relationship(back_populates="events")

    @property
    def details(self) -> dict:
        """Deserialize structured diagnostic metadata attached to the event."""
        try:
            data = json.loads(self.details_json or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


class EvidenceRecord(Base):
    """Represents a single traceable claim-to-evidence entry in the Evidence Ledger."""

    __tablename__ = "evidence_records"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    investigation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="general")
    source_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    evidence_excerpt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    supporting_evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    contradicting_evidence_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    verdict: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=EvidenceVerdict.UNVERIFIED.value,
    )
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=utc_now,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    investigation: Mapped[Investigation] = relationship(back_populates="evidence_records")

    @property
    def supporting_evidence(self) -> list[dict[str, str]]:
        """Deserialize supporting source references and excerpts."""
        return _parse_evidence_refs(self.supporting_evidence_json)

    @property
    def contradicting_evidence(self) -> list[dict[str, str]]:
        """Deserialize contradicting source references and excerpts."""
        return _parse_evidence_refs(self.contradicting_evidence_json)


def _parse_evidence_refs(raw_json: str) -> list[dict[str, str]]:
    try:
        data = json.loads(raw_json or "[]")
        if not isinstance(data, list):
            return []
        cleaned: list[dict[str, str]] = []
        for item in data:
            if isinstance(item, dict):
                cleaned.append(
                    {
                        "source_id": str(item.get("source_id", "")),
                        "source_url": str(item.get("source_url", "")),
                        "source_name": str(item.get("source_name", "")),
                        "excerpt": str(item.get("excerpt", "")),
                    }
                )
        return cleaned
    except Exception:
        return []


class InvestigationReport(Base):
    """Persisted structured intelligence report generated by the Analysis Agent."""

    __tablename__ = "investigation_reports"

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    investigation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("investigations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    report_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="generated",
    )
    executive_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    sections_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    verified_claim_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    analytical_inferences_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    information_gaps_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    overall_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    confidence_label: Mapped[str] = mapped_column(String(32), nullable=False, default="low")
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    investigation: Mapped[Investigation] = relationship(back_populates="report_record")

    @property
    def sections(self) -> dict:
        try:
            data = json.loads(self.sections_json or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    @property
    def verified_claim_ids(self) -> list[str]:
        try:
            data = json.loads(self.verified_claim_ids_json or "[]")
            return [str(x) for x in data] if isinstance(data, list) else []
        except Exception:
            return []

    @property
    def analytical_inferences(self) -> list[dict]:
        try:
            data = json.loads(self.analytical_inferences_json or "[]")
            return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
        except Exception:
            return []

    @property
    def information_gaps(self) -> list[str]:
        try:
            data = json.loads(self.information_gaps_json or "[]")
            return [str(x) for x in data] if isinstance(data, list) else []
        except Exception:
            return []
