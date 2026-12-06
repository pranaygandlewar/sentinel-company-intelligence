"""Deterministic source grounding and semantic evidence validation for AI-extracted claims."""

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

_NON_XBRL_SCHEMES = frozenset({"http", "https", "ftp", "mailto", "tel"})
_XBRL_QNAME_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9._-]{1,24}):([A-Za-z][A-Za-z0-9._-]{2,})\b")
_XBRL_CAMEL_SUFFIX_RE = re.compile(
    r"\b[A-Za-z0-9]{4,}(?:Member|Axis|Domain|LineItems|Table|Abstract)\b"
)

_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "all",
        "also",
        "among",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "both",
        "by",
        "company",
        "each",
        "for",
        "from",
        "had",
        "has",
        "have",
        "in",
        "including",
        "into",
        "is",
        "its",
        "many",
        "more",
        "most",
        "of",
        "on",
        "only",
        "or",
        "other",
        "our",
        "over",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "these",
        "this",
        "those",
        "through",
        "to",
        "under",
        "various",
        "was",
        "well",
        "were",
        "which",
        "while",
        "with",
    }
)

_GENERIC_CAPITALIZED_WORDS = frozenset(
    {
        "According",
        "Company",
        "During",
        "Entities",
        "Entity",
        "Fiscal",
        "Founded",
        "Incorporated",
        "Item",
        "Overview",
        "Products",
        "Report",
        "Section",
        "Services",
        "Subsidiaries",
        "Subsidiary",
        "The",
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
    downgraded_claims: int = 0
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


def _stem_token(token: str) -> str:
    word = token.lower().strip()
    if len(word) <= 3 or word.isdigit() or word.endswith("%"):
        return word
    if word.endswith("ies") and len(word) > 5:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) > 5:
        return word[:-3]
    if word.endswith("ates") and len(word) > 6:
        return word[:-1]
    if word.endswith("ating") and len(word) > 7:
        return word[:-3]
    if word.endswith("ation") and len(word) > 7:
        return word[:-5]
    if word.endswith("ations") and len(word) > 8:
        return word[:-6]
    if word.endswith("ly") and len(word) > 5:
        return word[:-2]
    if word.endswith("ed") and len(word) > 4:
        return word[:-2]
    if word.endswith("es") and len(word) > 4 and not word.endswith(("ses", "xes", "zes")):
        return word[:-1] if word.endswith("tes") else word[:-2]
    if word.endswith("s") and len(word) > 3 and not word.endswith("ss"):
        return word[:-1]
    return word


def _content_tokens(text: str, *, stem: bool = True) -> set[str]:
    """Extract normalized meaningful words, years, and percentage tokens."""
    tokens: set[str] = set()
    for pct in re.findall(r"\b\d+(?:\.\d+)?%", text):
        tokens.add(pct.lower())

    for raw_tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", text):
        lower = raw_tok.lower().strip("'-")
        if not lower or lower in _STOPWORDS:
            continue
        if lower.isdigit():
            if len(lower) >= 2:
                tokens.add(lower)
            continue
        if len(lower) < 2:
            continue
        tokens.add(_stem_token(lower) if stem else lower)

    return tokens


def _expand_ownership_aliases(text: str, base_tokens: set[str]) -> set[str]:
    """Add deterministic semantic equivalences for corporate ownership disclosures."""
    expanded = set(base_tokens)
    lower = text.lower()
    ownership_markers = ("subsidiar", "ownership", "holding", "interest", "owned", "share")
    has_ownership_context = any(marker in lower for marker in ownership_markers)

    if has_ownership_context and ("100%" in lower or "100 percent" in lower):
        expanded.update({"whol", "wholly", "own", "owned", "100%"})
    if "wholly owned" in lower or "wholly-owned" in lower:
        expanded.update({"100%", "own", "owned", "whol", "wholly"})
    return expanded


def _is_raw_xbrl_identifier_excerpt(excerpt: str) -> bool:
    """Detect raw XBRL taxonomy QNames or CamelCase member identifiers lacking real prose."""
    qname_matches = [
        m
        for m in _XBRL_QNAME_RE.finditer(excerpt)
        if m.group(1).lower() not in _NON_XBRL_SCHEMES
    ]
    camel_matches = [
        m for m in _XBRL_CAMEL_SUFFIX_RE.finditer(excerpt) if len(m.group(0)) >= 15
    ]

    if not qname_matches and not camel_matches:
        return False

    stripped = excerpt
    for m in sorted(qname_matches + camel_matches, key=lambda item: item.start(), reverse=True):
        stripped = stripped[: m.start()] + " " + stripped[m.end() :]

    remaining_words = re.findall(r"[A-Za-z]{2,}", stripped)
    return len(remaining_words) < 4


def _is_low_context_fragment(excerpt: str) -> bool:
    """Reject isolated entity labels, bare numbers/dates, or fragments lacking assertion context."""
    alpha_words = re.findall(r"[A-Za-z]{2,}", excerpt)

    # Structured table row context (e.g., "Subsidiary: EdgeVerve Systems Limited | Ownership: 100%")
    if ":" in excerpt and "|" in excerpt:
        segments = [seg.strip() for seg in excerpt.split("|") if ":" in seg]
        valid_kv = 0
        for seg in segments:
            key_part, _, val_part = seg.partition(":")
            if re.search(r"[A-Za-z]{2,}", key_part) and re.search(r"[A-Za-z0-9]{2,}", val_part):
                valid_kv += 1
        if valid_kv >= 2 and len(alpha_words) >= 3 and len(excerpt) >= 18:
            return False

    if ":" in excerpt:
        key_part, _, val_part = excerpt.partition(":")
        if (
            re.search(r"[A-Za-z]{2,}", key_part)
            and re.search(r"[A-Za-z0-9]{2,}", val_part)
            and len(alpha_words) >= 4
            and len(excerpt) >= 18
        ):
            return False

    # Reject bare numbers, dates, or short isolated entity names (< 5 alphabetic words)
    if len(alpha_words) < 5:
        return True

    # Reject pure Title-Case / ALL-CAPS headings or entity lists with no lowercase prose predicate words
    has_lowercase_word = any(word.islower() for word in alpha_words)
    if not has_lowercase_word:
        return True

    return False


def _assess_excerpt_quality(excerpt: str) -> str | None:
    """Return a rejection reason if an excerpt cannot serve as valid semantic evidence."""
    if _is_raw_xbrl_identifier_excerpt(excerpt):
        return "non-semantic raw XBRL identifier"
    if _is_low_context_fragment(excerpt):
        return "low-context fragment or isolated entity/value label"
    return None


def _extract_numeric_tokens(text: str) -> set[str]:
    """Extract specific years, percentages, and significant numeric figures from claim text."""
    nums: set[str] = set()
    for pct in re.findall(r"\b\d+(?:\.\d+)?%", text):
        nums.add(pct.lower())
    for num in re.findall(r"\b\d{1,3}(?:,\d{3})+\b|\b(?:19|20)\d{2}\b|\b\d{2,}\b", text):
        cleaned = num.replace(",", "")
        nums.add(cleaned)
    return nums


def _extract_named_entity_spans(claim_text: str) -> list[str]:
    """Extract distinct proper-noun entity spans from a claim for completeness checks."""
    pattern = re.compile(
        r"\b([A-Z][A-Za-z0-9&.-]*(?:\s+(?:[A-Z][A-Za-z0-9&.-]*|of|for)){0,5})\b"
    )
    entities: list[str] = []
    seen: set[str] = set()
    for match in pattern.finditer(claim_text):
        span = match.group(1).strip()
        words = span.split()
        # Trim trailing/leading generic connector words
        while words and words[0] in _GENERIC_CAPITALIZED_WORDS:
            words.pop(0)
        while words and words[-1].lower() in {"of", "for"}:
            words.pop()
        if not words:
            continue
        cleaned = " ".join(words)
        if len(words) == 1 and cleaned in _GENERIC_CAPITALIZED_WORDS:
            continue
        if len(cleaned) < 3:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            entities.append(cleaned)
    return entities


def _split_compound_clauses(claim_text: str) -> list[str]:
    """Split claims on conjunctions/enumerations to ensure every asserted sub-part is backed."""
    raw_parts = re.split(
        r"\s+(?:and|as well as)\s+|\s*;\s*|\s*,\s*|\s+(?:such as|including)\s+",
        claim_text,
        flags=re.IGNORECASE,
    )
    return [part.strip(" .") for part in raw_parts if part.strip(" .")]


def _evaluate_semantic_support(
    claim_text: str,
    valid_support: list[ValidatedEvidenceRef],
    sources_by_id: dict[str, ResearchSource],
) -> tuple[bool, str]:
    """Verify that grounded supporting excerpts semantically substantiate the complete claim."""
    combined_support = " ".join(ref.excerpt for ref in valid_support)
    support_tokens = _expand_ownership_aliases(
        combined_support, _content_tokens(combined_support, stem=True)
    )

    # Allow structured table-row claims to resolve the document's primary parent subject
    # (e.g. parent company name in page title/headings) without relaxing predicate/object checks.
    has_table_context = any(":" in ref.excerpt for ref in valid_support)
    parent_header_tokens: set[str] = set()
    if has_table_context:
        for ref in valid_support:
            src = sources_by_id.get(ref.source_id)
            if src is not None:
                header_text = " ".join([src.page_title or "", *src.headings[:5]])
                parent_header_tokens.update(_content_tokens(header_text, stem=True))

    # 1. Numeric/year/percentage grounding check
    claim_numbers = _extract_numeric_tokens(claim_text)
    normalized_support_no_commas = combined_support.replace(",", "").lower()
    for num_tok in claim_numbers:
        if num_tok not in normalized_support_no_commas:
            if num_tok == "100%" and ("wholly owned" in normalized_support_no_commas):
                continue
            return False, f"numeric/date figure '{num_tok}' not grounded in supporting excerpts"

    # 2. Named-entity completeness check (every named entity asserted in claim must be grounded)
    entities = _extract_named_entity_spans(claim_text)
    for idx, entity in enumerate(entities):
        entity_tokens = _content_tokens(entity, stem=True)
        if not entity_tokens:
            continue
        # Only permit parent_header_tokens on the first/parent entity if table row explicitly
        # supports the subsidiary/child relationship via other tokens
        candidate_pool = (
            (support_tokens | parent_header_tokens)
            if (has_table_context and idx == len(entities) - 1 and len(entities) >= 2)
            or (has_table_context and idx == 0 and len(entities) >= 2)
            else support_tokens
        )
        matched = entity_tokens & candidate_pool
        if len(matched) < max(1, math.ceil(len(entity_tokens) * 0.65)):
            return False, f"entity '{entity}' is not substantiated by cited excerpts"

    # 3. Compound-claim branch completeness check
    clauses = _split_compound_clauses(claim_text)
    if len(clauses) >= 2:
        for clause in clauses:
            clause_tokens = _content_tokens(clause, stem=True)
            if not clause_tokens:
                continue
            # Ignore filler glue clauses like "entities" when followed by concrete entity clauses
            non_glue = clause_tokens - {"entit", "entiti", "detail", "example", "item"}
            if not non_glue:
                continue
            pool = support_tokens | parent_header_tokens if has_table_context else support_tokens
            if not (non_glue & pool):
                return False, f"compound claim clause '{clause}' lacks supporting evidence"

    # 4. Overall claim coverage & non-entity predicate check
    claim_tokens = _content_tokens(claim_text, stem=True)
    if not claim_tokens:
        return False, "claim has no verifiable content tokens"

    effective_support = support_tokens | (parent_header_tokens if has_table_context else set())
    matched_tokens = claim_tokens & effective_support
    coverage = len(matched_tokens) / len(claim_tokens)
    if coverage < 0.50 or len(matched_tokens) < 2:
        return (
            False,
            f"insufficient semantic overlap ({len(matched_tokens)}/{len(claim_tokens)} key terms)",
        )

    return True, ""


def _is_topically_relevant_conflict(claim_text: str, conflict_excerpt: str) -> bool:
    """Verify a contradicting excerpt shares enough subject/topic terms with the claim."""
    claim_tokens = _content_tokens(claim_text, stem=True)
    conflict_tokens = _content_tokens(conflict_excerpt, stem=True)
    return len(claim_tokens & conflict_tokens) >= 2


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

        quality_failure = _assess_excerpt_quality(normalized_excerpt)
        if quality_failure is not None:
            rejected += 1
            notes.append(
                f"Rejected excerpt from source '{source.id}' on claim '{claim_preview}': {quality_failure}."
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
            report.notes.append(
                f"Rejected malformed claim at index {idx}: {exc.error_count()} validation error(s)."
            )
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
        valid_conflict_candidates, rej_conflict = _validate_ref_list(
            raw_claim.contradicting_evidence,
            sources_by_id,
            corpora_by_id,
            report.notes,
            preview,
        )

        # Ensure contradicting excerpts are topically relevant to the claim
        valid_conflict: list[ValidatedEvidenceRef] = []
        extra_conflict_rej = 0
        for ref in valid_conflict_candidates:
            if _is_topically_relevant_conflict(raw_claim.claim_text, ref.excerpt):
                valid_conflict.append(ref)
            else:
                extra_conflict_rej += 1
                report.notes.append(
                    f"Rejected topically unrelated contradicting excerpt from source '{ref.source_id}' on claim '{preview}'."
                )

        claim_rejected_refs = rej_support + rej_conflict + extra_conflict_rej
        report.rejected_references += claim_rejected_refs

        has_support = len(valid_support) > 0
        has_conflict = len(valid_conflict) > 0

        # Deterministic verdict and semantic verification rules
        semantic_downgraded = False
        if has_conflict:
            verdict = EvidenceVerdict.CONTRADICTED
        elif has_support and raw_claim.verdict == "SUPPORTED":
            semantically_supported, reason = _evaluate_semantic_support(
                raw_claim.claim_text,
                valid_support,
                sources_by_id,
            )
            if semantically_supported:
                verdict = EvidenceVerdict.SUPPORTED
            else:
                verdict = EvidenceVerdict.UNVERIFIED
                semantic_downgraded = True
                report.downgraded_claims += 1
                report.notes.append(
                    f"Downgraded claim '{preview}' from SUPPORTED to UNVERIFIED: {reason}."
                )
        else:
            verdict = EvidenceVerdict.UNVERIFIED

        # Deterministic confidence rules
        penalty = min(0.30, 0.15 * claim_rejected_refs)
        adjusted = max(0.0, raw_claim.confidence_score - penalty)

        if verdict == EvidenceVerdict.UNVERIFIED:
            cap = 0.35 if (has_support and not semantic_downgraded) or (has_support and semantic_downgraded) else 0.20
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

        # Build concise verbatim excerpt summary for EvidenceRecord.evidence_excerpt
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
