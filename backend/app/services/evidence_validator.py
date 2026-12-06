"""Deterministic evidence validation for AI-extracted company claims."""

from dataclasses import dataclass, field
import json
import math
import re
from typing import Any
from urllib.parse import urlparse
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.models.investigation import EvidenceVerdict, ResearchSource

ALLOWED_CLAIM_CATEGORIES = frozenset(
    {
        "company_identity",
        "products_services",
        "business_activities",
        "leadership",
        "locations",
        "technology",
        "milestones",
        "general",
    }
)


class EvidenceValidationError(ValueError):
    """Raised when Gemini returns unparseable or structurally invalid claim output."""


class RawEvidenceReference(BaseModel):
    """Raw source reference returned by Gemini before deterministic grounding."""

    source_id: str
    excerpt: str

    @field_validator("source_id", "excerpt")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()


class RawExtractedClaim(BaseModel):
    """Raw structured claim object parsed from Gemini JSON output."""

    claim_text: str
    category: str = "general"
    verdict: str = "UNVERIFIED"
    supporting_evidence: list[RawEvidenceReference] = Field(default_factory=list)
    contradicting_evidence: list[RawEvidenceReference] = Field(default_factory=list)
    confidence_score: float = Field(ge=0.0, le=1.0)

    @field_validator("claim_text")
    @classmethod
    def validate_claim_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("claim_text must not be empty.")
        return cleaned

    @field_validator("category")
    @classmethod
    def normalize_category(cls, value: str) -> str:
        cleaned = value.strip().lower().replace(" ", "_")
        return cleaned if cleaned in ALLOWED_CLAIM_CATEGORIES else "general"

    @field_validator("verdict")
    @classmethod
    def normalize_verdict(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if cleaned not in {"SUPPORTED", "CONTRADICTED", "UNVERIFIED"}:
            raise ValueError(f"Unsupported verdict value: '{value}'.")
        return cleaned

    @field_validator("confidence_score")
    @classmethod
    def validate_finite_confidence(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("confidence_score must be a finite number.")
        return float(value)


@dataclass(slots=True)
class ValidatedEvidenceRef:
    """Verified reference grounded to a persisted ResearchSource and verbatim excerpt."""

    source_id: str
    source_url: str
    source_name: str
    excerpt: str

    def to_dict(self) -> dict[str, str]:
        return {
            "source_id": self.source_id,
            "source_url": self.source_url,
            "source_name": self.source_name,
            "excerpt": self.excerpt,
        }


@dataclass(slots=True)
class ValidatedClaim:
    """Deterministically verified claim ready for EvidenceRecord persistence."""

    claim_text: str
    category: str
    verdict: EvidenceVerdict
    confidence_score: float
    supporting_evidence: list[ValidatedEvidenceRef] = field(default_factory=list)
    contradicting_evidence: list[ValidatedEvidenceRef] = field(default_factory=list)
    primary_source_name: str = ""
    primary_source_url: str = ""
    primary_excerpt: str = ""


@dataclass(slots=True)
class ValidationReport:
    """Result of deterministic validation across an extraction payload."""

    claims: list[ValidatedClaim] = field(default_factory=list)
    rejected_references: int = 0
    rejected_claims: int = 0
    notes: list[str] = field(default_factory=list)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _strip_code_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _source_corpus(source: ResearchSource) -> str:
    parts = [
        source.page_title or "",
        source.meta_description or "",
        *source.headings,
        source.extracted_text or "",
    ]
    return _normalize_ws(" ".join(parts))


def _source_display_name(source: ResearchSource) -> str:
    if source.page_title and source.page_title.strip():
        return source.page_title.strip()[:255]
    netloc = urlparse(source.source_url).netloc
    return (netloc or source.source_url)[:255]


def _validate_ref_list(
    raw_refs: list[RawEvidenceReference],
    sources_by_id: dict[str, ResearchSource],
    corpora_by_id: dict[str, str],
    notes: list[str],
    claim_preview: str,
) -> tuple[list[ValidatedEvidenceRef], int]:
    validated: list[ValidatedEvidenceRef] = []
    seen_keys: set[tuple[str, str]] = set()
    rejected = 0

    for ref in raw_refs:
        source = sources_by_id.get(ref.source_id)
        if source is None:
            rejected += 1
            notes.append(
                f"Rejected nonexistent source_id '{ref.source_id}' on claim '{claim_preview}'."
            )
            continue

        normalized_excerpt = _normalize_ws(ref.excerpt)
        corpus = corpora_by_id.get(source.id, "")
        min_len = 12 if len(corpus) >= 12 else 1

        if len(normalized_excerpt) < min_len or normalized_excerpt.lower() not in corpus.lower():
            rejected += 1
            notes.append(
                f"Rejected ungrounded excerpt from source '{source.id}' on claim '{claim_preview}'."
            )
            continue

        dedup_key = (source.id, normalized_excerpt.lower())
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        validated.append(
            ValidatedEvidenceRef(
                source_id=source.id,
                source_url=source.source_url,
                source_name=_source_display_name(source),
                excerpt=normalized_excerpt,
            )
        )

    return validated, rejected


def validate_gemini_claims_output(
    raw_json_text: str,
    sources: list[ResearchSource],
) -> ValidationReport:
    """Parse Gemini structured JSON and verify every claim against persisted sources."""
    cleaned_text = _strip_code_fences(raw_json_text)
    try:
        parsed_obj: Any = json.loads(cleaned_text)
    except json.JSONDecodeError as exc:
        raise EvidenceValidationError("Gemini returned invalid JSON output.") from exc

    if not isinstance(parsed_obj, dict) or not isinstance(parsed_obj.get("claims"), list):
        raise EvidenceValidationError(
            "Gemini JSON output must be an object containing a 'claims' list."
        )

    raw_claims_list = parsed_obj["claims"]
    sources_by_id = {src.id: src for src in sources}
    corpora_by_id = {src.id: _source_corpus(src) for src in sources}

    report = ValidationReport()
    seen_claims: set[str] = set()

    for idx, item in enumerate(raw_claims_list):
        if not isinstance(item, dict):
            report.rejected_claims += 1
            report.notes.append(f"Rejected non-object claim at index {idx}.")
            continue

        try:
            raw_claim = RawExtractedClaim.model_validate(item)
        except ValidationError as exc:
            report.rejected_claims += 1
            report.notes.append(f"Rejected malformed claim at index {idx}: {exc.error_count()} validation error(s).")
            continue

        claim_key = _normalize_ws(raw_claim.claim_text).lower()
        if claim_key in seen_claims:
            continue
        seen_claims.add(claim_key)

        preview = raw_claim.claim_text[:70]
        valid_support, rej_support = _validate_ref_list(
            raw_claim.supporting_evidence,
            sources_by_id,
            corpora_by_id,
            report.notes,
            preview,
        )
        valid_conflict, rej_conflict = _validate_ref_list(
            raw_claim.contradicting_evidence,
            sources_by_id,
            corpora_by_id,
            report.notes,
            preview,
        )

        claim_rejected_refs = rej_support + rej_conflict
        report.rejected_references += claim_rejected_refs

        has_support = len(valid_support) > 0
        has_conflict = len(valid_conflict) > 0

        # Deterministic verdict rules
        if has_conflict:
            verdict = EvidenceVerdict.CONTRADICTED
        elif has_support:
            if raw_claim.verdict == "SUPPORTED":
                verdict = EvidenceVerdict.SUPPORTED
            else:
                verdict = EvidenceVerdict.UNVERIFIED
        else:
            verdict = EvidenceVerdict.UNVERIFIED

        # Deterministic confidence rules
        penalty = min(0.30, 0.15 * claim_rejected_refs)
        adjusted = max(0.0, raw_claim.confidence_score - penalty)

        if verdict == EvidenceVerdict.UNVERIFIED:
            cap = 0.35 if has_support else 0.20
            confidence = round(min(adjusted, cap), 3)
        elif verdict == EvidenceVerdict.CONTRADICTED:
            if has_support and has_conflict:
                confidence = round(min(adjusted, 0.70), 3)
            else:
                distinct_conflicts = len({ref.source_id for ref in valid_conflict})
                cap = 0.95 if distinct_conflicts >= 2 else 0.85
                confidence = round(min(adjusted, cap), 3)
        else:
            distinct_supports = len({ref.source_id for ref in valid_support})
            cap = 0.95 if distinct_supports >= 2 else 0.85
            confidence = round(min(adjusted, cap), 3)

        primary_ref = (
            valid_conflict[0]
            if (verdict == EvidenceVerdict.CONTRADICTED and valid_conflict)
            else (valid_support[0] if valid_support else None)
        )

        # Build concise verbatim excerpt summary for backward-compatible EvidenceRecord.evidence_excerpt
        excerpt_parts: list[str] = []
        if valid_support:
            excerpt_parts.append(valid_support[0].excerpt)
        if valid_conflict:
            conflict_text = valid_conflict[0].excerpt
            if conflict_text not in excerpt_parts:
                excerpt_parts.append(f"[Contradicting] {conflict_text}")

        report.claims.append(
            ValidatedClaim(
                claim_text=_normalize_ws(raw_claim.claim_text),
                category=raw_claim.category,
                verdict=verdict,
                confidence_score=confidence,
                supporting_evidence=valid_support,
                contradicting_evidence=valid_conflict,
                primary_source_name=primary_ref.source_name if primary_ref else "",
                primary_source_url=primary_ref.source_url if primary_ref else "",
                primary_excerpt=" | ".join(excerpt_parts),
            )
        )

    # If Gemini returned claim items and every single one was structurally malformed, reject cleanly
    if raw_claims_list and not report.claims and report.rejected_claims > 0:
        raise EvidenceValidationError(
            "All extracted claim items failed structural validation."
        )

    return report
