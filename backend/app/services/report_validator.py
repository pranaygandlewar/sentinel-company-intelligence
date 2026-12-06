"""Deterministic validation and grounding checks for AnalysisAgent reports."""

from dataclasses import dataclass, field
import json
import re
from typing import Any
from pydantic import BaseModel, Field, ValidationError, field_validator

from app.models.investigation import EvidenceRecord, EvidenceVerdict, ResearchSource


class ReportValidationError(ValueError):
    """Raised when Gemini returns invalid JSON or an ungrounded intelligence report."""


class RawGroundedStatement(BaseModel):
    """Raw factual report statement returned by Gemini."""

    statement: str
    claim_ids: list[str] = Field(default_factory=list)

    @field_validator("statement")
    @classmethod
    def clean_statement(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("statement must not be empty.")
        return cleaned


class RawAnalyticalInference(BaseModel):
    """Raw analytical inference returned by Gemini."""

    inference: str
    based_on_claim_ids: list[str] = Field(default_factory=list)
    confidence_note: str = ""

    @field_validator("inference")
    @classmethod
    def clean_inference(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("inference must not be empty.")
        return cleaned


class RawAnalysisReportPayload(BaseModel):
    """Schema for validating structured JSON returned by Gemini analysis."""

    company_overview: list[RawGroundedStatement] = Field(default_factory=list)
    executive_summary_statements: list[RawGroundedStatement] = Field(default_factory=list)
    company_identity_and_background: list[RawGroundedStatement] = Field(default_factory=list)
    products_and_services: list[RawGroundedStatement] = Field(default_factory=list)
    business_activities: list[RawGroundedStatement] = Field(default_factory=list)
    corporate_governance_and_audit: list[RawGroundedStatement] = Field(default_factory=list)
    verified_findings: list[RawGroundedStatement] = Field(default_factory=list)
    contradictions: list[RawGroundedStatement] = Field(default_factory=list)
    unverified_claims: list[RawGroundedStatement] = Field(default_factory=list)
    analytical_inferences: list[RawAnalyticalInference] = Field(default_factory=list)
    information_gaps: list[str] = Field(default_factory=list)
    overall_confidence_rationale: str = ""


@dataclass(slots=True)
class ValidatedReportData:
    """Fully grounded intelligence report payload ready for DB persistence."""

    executive_summary: str
    sections: dict[str, Any]
    verified_claim_ids: list[str]
    analytical_inferences: list[dict[str, Any]]
    information_gaps: list[str]
    overall_confidence: float
    confidence_label: str
    rejected_statements: int = 0
    rejected_claim_ids: int = 0
    rejected_inferences: int = 0


def _strip_code_fences(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_AUDIT_GOVERNANCE_RE = re.compile(
    r"\b(auditor|auditors|statutory audit|independent registered public accounting|"
    r"audit firm|audit committee|compliance officer|regulatory compliance|"
    r"board of directors|chartered accountants)\b",
    re.IGNORECASE,
)

_UNSUPPORTED_ACTIVITY_RE = re.compile(
    r"\b(corporate operations|business operations|core operations|"
    r"operating activities|commercial operations|revenue-generating)\b",
    re.IGNORECASE,
)


def _is_audit_or_governance_record(rec: EvidenceRecord) -> bool:
    return rec.category == "governance_audit" or bool(
        _AUDIT_GOVERNANCE_RE.search(f"{rec.claim} {rec.evidence_excerpt}")
    )


def _has_ungrounded_operational_extrapolation(
    stmt_text: str,
    cited_records: list[EvidenceRecord],
) -> bool:
    cited_corpus = " ".join(f"{r.claim} {r.evidence_excerpt}" for r in cited_records).lower()
    for match in _UNSUPPORTED_ACTIVITY_RE.finditer(stmt_text):
        if match.group(0).lower() not in cited_corpus:
            return True
    return False


def _is_valid_for_business_activities(
    stmt_text: str,
    cited_records: list[EvidenceRecord],
) -> bool:
    if _AUDIT_GOVERNANCE_RE.search(stmt_text) or any(
        _is_audit_or_governance_record(rec) for rec in cited_records
    ):
        return False
    if _has_ungrounded_operational_extrapolation(stmt_text, cited_records):
        return False
    return True


def _is_valid_for_products_services(
    stmt_text: str,
    cited_records: list[EvidenceRecord],
) -> bool:
    if _AUDIT_GOVERNANCE_RE.search(stmt_text) or any(
        _is_audit_or_governance_record(rec) for rec in cited_records
    ):
        return False
    return True


def _validate_statement_list(
    raw_items: list[RawGroundedStatement],
    claims_by_id: dict[str, EvidenceRecord],
    allowed_verdicts: set[str],
    counters: dict[str, int],
    *,
    filter_fn: Any = None,
) -> list[dict[str, Any]]:
    validated: list[dict[str, Any]] = []
    seen_statements: set[str] = set()

    for item in raw_items:
        valid_ids: list[str] = []
        for cid in item.claim_ids:
            cleaned_id = cid.strip()
            rec = claims_by_id.get(cleaned_id)
            if rec is None:
                counters["rejected_claim_ids"] += 1
                continue
            if rec.verdict not in allowed_verdicts:
                continue
            if cleaned_id not in valid_ids:
                valid_ids.append(cleaned_id)

        if not valid_ids:
            counters["rejected_statements"] += 1
            continue

        stmt_text = _normalize_ws(item.statement)
        cited_records = [claims_by_id[cid] for cid in valid_ids]
        if _has_ungrounded_operational_extrapolation(stmt_text, cited_records):
            counters["rejected_statements"] += 1
            continue
        if filter_fn is not None and not filter_fn(stmt_text, cited_records):
            counters["rejected_statements"] += 1
            continue

        stmt_key = stmt_text.lower()
        if stmt_key in seen_statements:
            continue
        seen_statements.add(stmt_key)

        validated.append({"statement": stmt_text, "claim_ids": valid_ids})

    return validated


def _compute_overall_confidence(
    claims: list[EvidenceRecord],
    rejected_statements: int,
    rejected_claim_ids: int,
) -> tuple[float, str]:
    if not claims:
        return 0.0, "low"

    supported = [c for c in claims if c.verdict == EvidenceVerdict.SUPPORTED.value]
    contradicted = [c for c in claims if c.verdict == EvidenceVerdict.CONTRADICTED.value]
    unverified = [c for c in claims if c.verdict == EvidenceVerdict.UNVERIFIED.value]

    if supported:
        avg_supported = sum(c.confidence_score for c in supported) / len(supported)
    else:
        avg_supported = 0.25

    support_ratio = len(supported) / len(claims)
    contradict_penalty = min(0.25, 0.08 * len(contradicted))
    unverified_penalty = 0.20 * (len(unverified) / len(claims))
    sanitization_penalty = min(0.15, 0.03 * (rejected_statements + rejected_claim_ids))

    score = avg_supported * (0.65 + 0.35 * support_ratio)
    score = score - contradict_penalty - unverified_penalty - sanitization_penalty
    score = round(max(0.0, min(1.0, score)), 3)

    if score >= 0.75:
        label = "high"
    elif score >= 0.45:
        label = "moderate"
    else:
        label = "low"
    return score, label


def validate_analysis_report_output(
    raw_json_text: str,
    claims: list[EvidenceRecord],
    sources: list[ResearchSource],
) -> ValidatedReportData:
    """Parse Gemini report JSON and verify every factual statement against DB records."""
    cleaned_text = _strip_code_fences(raw_json_text)
    try:
        parsed_obj = json.loads(cleaned_text)
    except json.JSONDecodeError as exc:
        raise ReportValidationError("Gemini returned invalid JSON for analysis report.") from exc

    if not isinstance(parsed_obj, dict):
        raise ReportValidationError("Gemini analysis output must be a JSON object.")

    try:
        raw_payload = RawAnalysisReportPayload.model_validate(parsed_obj)
    except ValidationError as exc:
        raise ReportValidationError(
            f"Gemini analysis JSON failed schema validation ({exc.error_count()} error(s))."
        ) from exc

    claims_by_id = {c.id: c for c in claims}
    counters = {
        "rejected_statements": 0,
        "rejected_claim_ids": 0,
        "rejected_inferences": 0,
    }

    supported_only = {EvidenceVerdict.SUPPORTED.value}
    contradicted_only = {EvidenceVerdict.CONTRADICTED.value}
    unverified_only = {EvidenceVerdict.UNVERIFIED.value}

    company_overview = _validate_statement_list(
        raw_payload.company_overview, claims_by_id, supported_only, counters
    )
    executive_summary_statements = _validate_statement_list(
        raw_payload.executive_summary_statements, claims_by_id, supported_only, counters
    )
    company_identity_raw = _validate_statement_list(
        raw_payload.company_identity_and_background, claims_by_id, supported_only, counters
    )
    products_services_raw = _validate_statement_list(
        raw_payload.products_and_services,
        claims_by_id,
        supported_only,
        counters,
        filter_fn=_is_valid_for_products_services,
    )
    business_activities_raw = _validate_statement_list(
        raw_payload.business_activities,
        claims_by_id,
        supported_only,
        counters,
        filter_fn=_is_valid_for_business_activities,
    )
    corporate_governance_raw = _validate_statement_list(
        raw_payload.corporate_governance_and_audit, claims_by_id, supported_only, counters
    )

    # Relocate audit/governance statements placed inside company_identity_and_background
    company_identity_clean: list[dict[str, Any]] = []
    covered_governance_ids = {
        cid for item in corporate_governance_raw for cid in item["claim_ids"]
    }
    for item in company_identity_raw:
        cited = [claims_by_id[cid] for cid in item["claim_ids"]]
        if all(_is_audit_or_governance_record(rec) for rec in cited):
            if not any(cid in covered_governance_ids for cid in item["claim_ids"]):
                corporate_governance_raw.append(item)
                covered_governance_ids.update(item["claim_ids"])
        else:
            company_identity_clean.append(item)

    # Ensure supported audit/governance claims are never lost if rejected from business_activities
    for rec in claims:
        if (
            rec.verdict == EvidenceVerdict.SUPPORTED.value
            and _is_audit_or_governance_record(rec)
            and rec.id not in covered_governance_ids
        ):
            corporate_governance_raw.append(
                {"statement": _normalize_ws(rec.claim), "claim_ids": [rec.id]}
            )
            covered_governance_ids.add(rec.id)

    # Deduplicate claims across unrelated thematic body sections in specificity priority order
    seen_thematic_claim_sets: set[tuple[str, ...]] = set()
    seen_thematic_statements: set[str] = set()

    def _dedup_thematic(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in items:
            claim_sig = tuple(sorted(item["claim_ids"]))
            stmt_sig = item["statement"].lower()
            if claim_sig in seen_thematic_claim_sets or stmt_sig in seen_thematic_statements:
                continue
            seen_thematic_claim_sets.add(claim_sig)
            seen_thematic_statements.add(stmt_sig)
            result.append(item)
        return result

    corporate_governance = _dedup_thematic(corporate_governance_raw)
    products_services = _dedup_thematic(products_services_raw)
    business_activities = _dedup_thematic(business_activities_raw)
    company_identity = _dedup_thematic(company_identity_clean)

    verified_findings = _validate_statement_list(
        raw_payload.verified_findings, claims_by_id, supported_only, counters
    )
    contradictions = _validate_statement_list(
        raw_payload.contradictions, claims_by_id, contradicted_only, counters
    )
    unverified_claims = _validate_statement_list(
        raw_payload.unverified_claims, claims_by_id, unverified_only, counters
    )

    # Validate analytical inferences separately and require valid claim references
    validated_inferences: list[dict[str, Any]] = []
    seen_inferences: set[str] = set()
    for inf in raw_payload.analytical_inferences:
        valid_ids = [
            cid.strip()
            for cid in inf.based_on_claim_ids
            if cid.strip() in claims_by_id
        ]
        counters["rejected_claim_ids"] += len(inf.based_on_claim_ids) - len(valid_ids)
        # Deduplicate IDs while preserving order
        valid_ids = list(dict.fromkeys(valid_ids))
        if not valid_ids:
            counters["rejected_inferences"] += 1
            continue
        inf_text = _normalize_ws(inf.inference)
        if inf_text.lower() in seen_inferences:
            continue
        seen_inferences.add(inf_text.lower())
        validated_inferences.append(
            {
                "inference": inf_text,
                "based_on_claim_ids": valid_ids,
                "confidence_note": _normalize_ws(inf.confidence_note),
                "is_inference": True,
            }
        )

    # Guard: if DB has Supported claims and Gemini returned no valid grounded statements at all, fail
    has_supported_in_db = any(
        c.verdict == EvidenceVerdict.SUPPORTED.value for c in claims
    )
    any_grounded_fact = bool(
        company_overview
        or executive_summary_statements
        or company_identity
        or products_services
        or business_activities
        or corporate_governance
        or verified_findings
    )
    if has_supported_in_db and not any_grounded_fact:
        raise ReportValidationError(
            "Analysis output contained no validly grounded statements referencing verified Supported claims."
        )

    # Ensure persisted Contradicted and Unverified records are never silently dropped
    covered_contradicted = {
        cid for item in contradictions for cid in item["claim_ids"]
    }
    for c in claims:
        if c.verdict == EvidenceVerdict.CONTRADICTED.value and c.id not in covered_contradicted:
            contradictions.append({"statement": c.claim, "claim_ids": [c.id]})

    covered_unverified = {
        cid for item in unverified_claims for cid in item["claim_ids"]
    }
    for c in claims:
        if c.verdict == EvidenceVerdict.UNVERIFIED.value and c.id not in covered_unverified:
            unverified_claims.append({"statement": c.claim, "claim_ids": [c.id]})

    # Build executive summary strictly from validated executive summary statements
    if executive_summary_statements:
        executive_summary = " ".join(
            item["statement"] for item in executive_summary_statements
        )
    elif verified_findings:
        executive_summary = " ".join(item["statement"] for item in verified_findings[:3])
    else:
        sup_count = sum(1 for c in claims if c.verdict == EvidenceVerdict.SUPPORTED.value)
        con_count = sum(1 for c in claims if c.verdict == EvidenceVerdict.CONTRADICTED.value)
        unv_count = sum(1 for c in claims if c.verdict == EvidenceVerdict.UNVERIFIED.value)
        executive_summary = (
            f"Verification produced {sup_count} supported, {con_count} contradicted, "
            f"and {unv_count} unverified claim(s) across {len(sources)} retrieved source(s)."
        )

    # Collect all verified claim IDs referenced in the report
    referenced_claim_ids: list[str] = []
    for section_list in (
        company_overview,
        executive_summary_statements,
        company_identity,
        products_services,
        business_activities,
        corporate_governance,
        verified_findings,
        contradictions,
        unverified_claims,
    ):
        for item in section_list:
            for cid in item["claim_ids"]:
                if cid not in referenced_claim_ids:
                    referenced_claim_ids.append(cid)
    for inf in validated_inferences:
        for cid in inf["based_on_claim_ids"]:
            if cid not in referenced_claim_ids:
                referenced_claim_ids.append(cid)

    # Build information gaps deterministically + Gemini-identified gaps
    gaps: list[str] = []
    seen_gaps: set[str] = set()
    for raw_gap in raw_payload.information_gaps:
        cleaned_gap = _normalize_ws(raw_gap)
        if cleaned_gap and cleaned_gap.lower() not in seen_gaps:
            seen_gaps.add(cleaned_gap.lower())
            gaps.append(cleaned_gap)

    present_categories = {
        c.category for c in claims if c.verdict == EvidenceVerdict.SUPPORTED.value
    }
    missing_core = [
        label
        for key, label in (
            ("leadership", "leadership"),
            ("locations", "geographic locations"),
            ("milestones", "company milestones"),
            ("technology", "technology capabilities"),
        )
        if key not in present_categories
    ]
    if missing_core:
        coverage_note = (
            "No verified supporting claims were found in retrieved public sources for: "
            + ", ".join(missing_core)
            + "."
        )
        if coverage_note.lower() not in seen_gaps:
            gaps.append(coverage_note)
            seen_gaps.add(coverage_note.lower())

    if contradictions:
        conflict_note = (
            f"Conflicting evidence was preserved for {len(contradictions)} contradicted claim(s)."
        )
        if conflict_note.lower() not in seen_gaps:
            gaps.append(conflict_note)
            seen_gaps.add(conflict_note.lower())

    if unverified_claims:
        unv_note = (
            f"{len(unverified_claims)} claim(s) lacked sufficient verifiable evidence and remain Unverified."
        )
        if unv_note.lower() not in seen_gaps:
            gaps.append(unv_note)
            seen_gaps.add(unv_note.lower())

    for src in sources:
        if src.is_truncated or src.retrieval_status == "truncated":
            trunc_note = (
                f"Source '{src.source_url}' was truncated at the response-size limit; "
                "only the retrieved prefix was reviewed."
            )
            if trunc_note.lower() not in seen_gaps:
                gaps.append(trunc_note)
                seen_gaps.add(trunc_note.lower())

    # Deterministic source references from persisted ResearchSource records
    source_refs = [
        {
            "source_id": src.id,
            "source_url": src.source_url,
            "page_title": src.page_title or src.source_url,
            "retrieval_status": src.retrieval_status,
            "is_truncated": bool(src.is_truncated or src.retrieval_status == "truncated"),
            "retrieved_at": src.retrieved_at.isoformat() if src.retrieved_at else None,
        }
        for src in sources
    ]

    overall_confidence, confidence_label = _compute_overall_confidence(
        claims,
        counters["rejected_statements"],
        counters["rejected_claim_ids"],
    )

    sup_count = sum(1 for c in claims if c.verdict == EvidenceVerdict.SUPPORTED.value)
    con_count = sum(1 for c in claims if c.verdict == EvidenceVerdict.CONTRADICTED.value)
    unv_count = sum(1 for c in claims if c.verdict == EvidenceVerdict.UNVERIFIED.value)

    rationale = _normalize_ws(raw_payload.overall_confidence_rationale)
    if not rationale:
        rationale = (
            f"Confidence score {overall_confidence:.2f} ({confidence_label}) reflects "
            f"{sup_count} supported, {con_count} contradicted, and {unv_count} unverified claim(s)."
        )

    overall_confidence_assessment = {
        "overall_confidence": overall_confidence,
        "confidence_label": confidence_label,
        "rationale": rationale,
        "supported_claims": sup_count,
        "contradicted_claims": con_count,
        "unverified_claims": unv_count,
    }

    sections = {
        "company_overview": company_overview,
        "executive_summary_statements": executive_summary_statements,
        "company_identity_and_background": company_identity,
        "products_and_services": products_services,
        "business_activities": business_activities,
        "corporate_governance_and_audit": corporate_governance,
        "verified_findings": verified_findings,
        "contradictions": contradictions,
        "unverified_claims": unverified_claims,
        "analytical_assessment": validated_inferences,
        "sources_and_evidence_references": source_refs,
        "overall_confidence_assessment": overall_confidence_assessment,
    }

    return ValidatedReportData(
        executive_summary=executive_summary,
        sections=sections,
        verified_claim_ids=referenced_claim_ids,
        analytical_inferences=validated_inferences,
        information_gaps=gaps,
        overall_confidence=overall_confidence,
        confidence_label=confidence_label,
        rejected_statements=counters["rejected_statements"],
        rejected_claim_ids=counters["rejected_claim_ids"],
        rejected_inferences=counters["rejected_inferences"],
    )
