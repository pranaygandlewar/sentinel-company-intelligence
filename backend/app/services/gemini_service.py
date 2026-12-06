"""Backend-only Gemini connectivity and structured extraction service."""

from datetime import datetime, timezone
import json
import time
from typing import Any, Optional
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import httpx
import httpx2

from app.core.config import Settings
from app.schemas.ai import AIConnectivityStatus, AIHealthResponse


class GeminiServiceError(Exception):
    """Sanitized exception raised when a Gemini API call fails."""

    def __init__(self, status_code_type: AIConnectivityStatus, message: str) -> None:
        super().__init__(message)
        self.status_code_type = status_code_type


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _elapsed_ms(start_time: float) -> int:
    return max(0, int((time.perf_counter() - start_time) * 1000))


def _classify_api_error(exc: genai_errors.APIError) -> tuple[AIConnectivityStatus, str]:
    """Map Google GenAI APIError into sanitized connectivity statuses."""
    code = getattr(exc, "code", None)
    status_text = (getattr(exc, "status", None) or "").upper()
    message_text = getattr(exc, "message", None) or ""
    details_text = str(getattr(exc, "details", "") or "")
    combined_lower = f"{message_text} {details_text}".lower()

    if (
        code in (401, 403)
        or status_text in {"UNAUTHENTICATED", "PERMISSION_DENIED"}
        or (
            code == 400
            and any(
                marker in combined_lower
                for marker in ("api_key_invalid", "api key not valid", "invalid api key")
            )
        )
    ):
        return (
            AIConnectivityStatus.AUTHENTICATION_ERROR,
            "Gemini API authentication failed. Verify GEMINI_API_KEY.",
        )

    if (
        code == 429
        or status_text == "RESOURCE_EXHAUSTED"
        or "quota" in combined_lower
        or "rate limit" in combined_lower
    ):
        return (
            AIConnectivityStatus.QUOTA_EXHAUSTED,
            "Gemini API quota or rate limit exceeded.",
        )

    return (
        AIConnectivityStatus.PROVIDER_ERROR,
        "Gemini API returned a provider error.",
    )


_CLAIM_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim_text": {"type": "string"},
                    "category": {
                        "type": "string",
                        "enum": [
                            "company_identity",
                            "products_services",
                            "business_activities",
                            "governance_audit",
                            "leadership",
                            "locations",
                            "technology",
                            "milestones",
                        ],
                    },
                    "verdict": {
                        "type": "string",
                        "enum": ["SUPPORTED", "CONTRADICTED", "UNVERIFIED"],
                    },
                    "supporting_evidence": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "source_id": {"type": "string"},
                                "excerpt": {"type": "string"},
                            },
                            "required": ["source_id", "excerpt"],
                        },
                    },
                    "contradicting_evidence": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "source_id": {"type": "string"},
                                "excerpt": {"type": "string"},
                            },
                            "required": ["source_id", "excerpt"],
                        },
                    },
                    "confidence_score": {"type": "number"},
                },
                "required": [
                    "claim_text",
                    "category",
                    "verdict",
                    "supporting_evidence",
                    "contradicting_evidence",
                    "confidence_score",
                ],
            },
        }
    },
    "required": ["claims"],
}


_GROUNDED_STATEMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "statement": {"type": "string"},
        "claim_ids": {
            "type": "array",
            "items": {"type": "string"},
        },
    },
    "required": ["statement", "claim_ids"],
}

_ANALYTICAL_INFERENCE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "inference": {"type": "string"},
        "based_on_claim_ids": {
            "type": "array",
            "items": {"type": "string"},
        },
        "confidence_note": {"type": "string"},
    },
    "required": ["inference", "based_on_claim_ids", "confidence_note"],
}

_ANALYSIS_REPORT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "company_overview": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "executive_summary_statements": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "company_identity_and_background": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "products_and_services": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "business_activities": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "corporate_governance_and_audit": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "verified_findings": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "contradictions": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "unverified_claims": {
            "type": "array",
            "items": _GROUNDED_STATEMENT_SCHEMA,
        },
        "analytical_inferences": {
            "type": "array",
            "items": _ANALYTICAL_INFERENCE_SCHEMA,
        },
        "information_gaps": {
            "type": "array",
            "items": {"type": "string"},
        },
        "overall_confidence_rationale": {"type": "string"},
    },
    "required": [
        "company_overview",
        "executive_summary_statements",
        "company_identity_and_background",
        "products_and_services",
        "business_activities",
        "corporate_governance_and_audit",
        "verified_findings",
        "contradictions",
        "unverified_claims",
        "analytical_inferences",
        "information_gaps",
        "overall_confidence_rationale",
    ],
}


def _build_analysis_report_prompt(
    company_name: str,
    website_url: Optional[str],
    verified_claims: list[dict[str, Any]],
) -> str:
    serialized_claims = json.dumps(verified_claims, ensure_ascii=False, indent=2)
    return (
        "You are SENTINEL's Intelligence Analysis Agent.\n"
        f"Synthesize a structured intelligence report for '{company_name}' (website: {website_url or 'N/A'}) "
        "STRICTLY from the verified claims below.\n\n"
        "CRITICAL ANTI-FABRICATION & EVIDENCE RULES:\n"
        "1. NEVER introduce any company fact, URL, date, statistic, financial figure, or leadership name "
        "that is not directly contained in the provided verified claims.\n"
        "2. EVERY factual statement in company_overview, executive_summary_statements, "
        "company_identity_and_background, products_and_services, business_activities, "
        "corporate_governance_and_audit, verified_findings, contradictions, and unverified_claims "
        "MUST reference one or more exact 'claim_id' values from the input.\n"
        "3. Do NOT place Unverified or Contradicted claims into company_overview, executive_summary_statements, "
        "company_identity_and_background, products_and_services, business_activities, "
        "corporate_governance_and_audit, or verified_findings as established facts.\n"
        "4. STRICT SECTION ACCURACY & NO EXTRAPOLATION:\n"
        "   - Place statutory auditors, external audit firms, audit committee, board governance, or regulatory/compliance findings ONLY in 'corporate_governance_and_audit'.\n"
        "   - NEVER place external auditors, audit firm locations, trademark registrations, or office addresses into 'business_activities' or 'products_and_services'.\n"
        "   - NEVER infer or add operational phrasing (such as 'for corporate operations' or 'manages business operations') from an auditor's identity or location.\n"
        "   - Do NOT duplicate the same claim across unrelated thematic body sections (company_identity_and_background, products_and_services, business_activities, corporate_governance_and_audit); place each claim in its single most accurate section.\n"
        "5. Place Contradicted claims in 'contradictions' and Unverified claims in 'unverified_claims'.\n"
        "6. Clearly separate analytical inferences from facts: place any non-explicit interpretation ONLY in "
        "'analytical_inferences', citing the exact 'based_on_claim_ids' it derives from and explaining uncertainty.\n"
        "7. Leave a section's list EMPTY if no verified claims support that section.\n"
        "8. Document missing topics, single-source limitations, or unverified areas in 'information_gaps'.\n"
        "9. Return strictly valid JSON matching the required schema.\n\n"
        f"VERIFIED CLAIMS INPUT:\n{serialized_claims}"
    )


def _build_claim_extraction_prompt(
    company_name: str,
    website_url: Optional[str],
    sources: list[dict[str, Any]],
) -> str:
    serialized_sources = json.dumps(sources, ensure_ascii=False, indent=2)
    return (
        "You are SENTINEL's Evidence Verification Agent.\n"
        "Analyze ONLY the persisted research sources below and extract atomic, verifiable factual claims "
        f"about the target company '{company_name}' (website: {website_url or 'N/A'}).\n\n"
        "Allowed claim categories:\n"
        "- company_identity: Company identity, corporate structure/subsidiaries, founding background, mission\n"
        "- products_services: Specific products, platforms, and services offered\n"
        "- business_activities: Business segments, core operations, and target industries/customers\n"
        "- governance_audit: Statutory auditors, external audit firms, governance, or compliance disclosures\n"
        "- leadership: Executives, founders, or leadership ONLY when explicitly named in sources\n"
        "- locations: Headquarters, offices, jurisdictions, or geographic presence explicitly stated\n"
        "- technology: Technical capabilities, architecture, or integrations stated in sources\n"
        "- milestones: Publicly stated company milestones, launches, or audited metrics\n\n"
        "CLAIM ATOMICITY & GRANULARITY RULES:\n"
        "1. Extract ATOMIC, single-subject claims whenever possible. NEVER bundle distinct facts together "
        "(for example, separate corporate subsidiaries, reportable business segments, products, and headquarters "
        "into individual focused claims rather than one combined statement).\n"
        "2. Do NOT claim that an entity is a 'segment' unless the source explicitly describes it as a segment; "
        "do NOT merge subsidiaries and business segments into a single claim unless the exact excerpt proves both.\n\n"
        "STRICT EVIDENCE & EXCERPT QUALITY RULES:\n"
        "3. NEVER invent URLs, source IDs, excerpts, dates, leadership names, or external facts.\n"
        "4. Every item in supporting_evidence and contradicting_evidence MUST reference an exact 'source_id' "
        "from the provided sources and include an EXACT verbatim substring 'excerpt' copied from that source.\n"
        "5. NEVER cite raw XBRL taxonomy identifiers/QNames (such as 'infy:...Member' or 'ifrs-full:...'), "
        "isolated entity names, bare numbers, or contextless fragments as evidence excerpts.\n"
        "6. Every excerpt MUST be a complete natural-language sentence, self-contained clause, or full "
        "header-paired table row (for example 'Subsidiary: EdgeVerve Systems Limited | Ownership: 100%') "
        "containing enough surrounding context to independently verify the entire claim.\n"
        "7. For compound claims asserting multiple entities or assertions, mark verdict as SUPPORTED ONLY if "
        "the cited verbatim excerpts directly prove EVERY part of the claim; otherwise mark UNVERIFIED.\n"
        "8. If two sources conflict on a claim, include BOTH supporting_evidence and contradicting_evidence and set verdict to CONTRADICTED.\n"
        "9. If a claim lacks sufficient direct, context-complete evidence in the sources, leave evidence arrays empty and set verdict to UNVERIFIED.\n"
        "10. Set confidence_score between 0.0 and 1.0 reflecting evidence quality and consistency.\n"
        "11. Return strictly valid JSON matching the required schema.\n\n"
        f"PERSISTED RESEARCH SOURCES:\n{serialized_sources}"
    )


class GeminiService:
    """Encapsulates backend-only interactions with the Google GenAI SDK."""

    @staticmethod
    def check_health(settings: Settings) -> AIHealthResponse:
        """Execute a minimal Gemini request to verify live API connectivity."""
        api_key = (settings.gemini_api_key or "").strip()
        model = settings.gemini_model

        if not api_key:
            return AIHealthResponse(
                status=AIConnectivityStatus.MISSING_API_KEY,
                model=model,
                message="GEMINI_API_KEY is not configured.",
                latency_ms=None,
                timestamp=_utc_now(),
            )

        timeout_ms = max(1000, int(settings.gemini_timeout_seconds * 1000))
        start_time = time.perf_counter()

        try:
            with genai.Client(
                api_key=api_key,
                http_options=genai_types.HttpOptions(timeout=timeout_ms),
            ) as client:
                response = client.models.generate_content(
                    model=model,
                    contents="Reply with OK.",
                    config=genai_types.GenerateContentConfig(
                        max_output_tokens=64,
                        temperature=0.0,
                    ),
                )
        except genai_errors.APIError as exc:
            status, message = _classify_api_error(exc)
            return AIHealthResponse(
                status=status,
                model=model,
                message=message,
                latency_ms=_elapsed_ms(start_time),
                timestamp=_utc_now(),
            )
        except (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException):
            return AIHealthResponse(
                status=AIConnectivityStatus.PROVIDER_ERROR,
                model=model,
                message="Gemini API request timed out.",
                latency_ms=_elapsed_ms(start_time),
                timestamp=_utc_now(),
            )
        except Exception as exc:
            return AIHealthResponse(
                status=AIConnectivityStatus.PROVIDER_ERROR,
                model=model,
                message=f"Gemini API request failed ({type(exc).__name__}).",
                latency_ms=_elapsed_ms(start_time),
                timestamp=_utc_now(),
            )

        latency_ms = _elapsed_ms(start_time)
        text = getattr(response, "text", None)
        if not text or not str(text).strip():
            return AIHealthResponse(
                status=AIConnectivityStatus.PROVIDER_ERROR,
                model=model,
                message="Gemini API returned an empty health check response.",
                latency_ms=latency_ms,
                timestamp=_utc_now(),
            )

        return AIHealthResponse(
            status=AIConnectivityStatus.CONNECTED,
            model=model,
            message="Successfully connected to Gemini API.",
            latency_ms=latency_ms,
            timestamp=_utc_now(),
        )

    @staticmethod
    def extract_structured_claims(
        settings: Settings,
        *,
        company_name: str,
        website_url: Optional[str],
        sources: list[dict[str, Any]],
    ) -> str:
        """Request structured JSON claim extraction grounded in persisted ResearchSource records."""
        api_key = (settings.gemini_api_key or "").strip()
        if not api_key:
            raise GeminiServiceError(
                AIConnectivityStatus.MISSING_API_KEY,
                "GEMINI_API_KEY is not configured for evidence verification.",
            )

        timeout_ms = max(1000, int(settings.verification_timeout_seconds * 1000))
        prompt = _build_claim_extraction_prompt(company_name, website_url, sources)

        try:
            with genai.Client(
                api_key=api_key,
                http_options=genai_types.HttpOptions(timeout=timeout_ms),
            ) as client:
                response = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                        response_schema=_CLAIM_EXTRACTION_SCHEMA,
                    ),
                )
        except genai_errors.APIError as exc:
            status_type, message = _classify_api_error(exc)
            raise GeminiServiceError(status_type, message) from exc
        except (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException) as exc:
            raise GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                "Gemini verification request timed out.",
            ) from exc
        except Exception as exc:
            raise GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                f"Gemini verification request failed ({type(exc).__name__}).",
            ) from exc

        raw_text = getattr(response, "text", None)
        if not raw_text or not str(raw_text).strip():
            raise GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                "Gemini verification request returned an empty response.",
            )

        return str(raw_text).strip()

    @staticmethod
    def generate_intelligence_report(
        settings: Settings,
        *,
        company_name: str,
        website_url: Optional[str],
        verified_claims: list[dict[str, Any]],
    ) -> str:
        """Synthesize a structured intelligence report strictly from verified claims."""
        api_key = (settings.gemini_api_key or "").strip()
        if not api_key:
            raise GeminiServiceError(
                AIConnectivityStatus.MISSING_API_KEY,
                "GEMINI_API_KEY is not configured for intelligence analysis.",
            )

        timeout_ms = max(1000, int(settings.analysis_timeout_seconds * 1000))
        prompt = _build_analysis_report_prompt(company_name, website_url, verified_claims)

        try:
            with genai.Client(
                api_key=api_key,
                http_options=genai_types.HttpOptions(timeout=timeout_ms),
            ) as client:
                response = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                        response_schema=_ANALYSIS_REPORT_SCHEMA,
                    ),
                )
        except genai_errors.APIError as exc:
            status_type, message = _classify_api_error(exc)
            raise GeminiServiceError(status_type, message) from exc
        except (TimeoutError, httpx.TimeoutException, httpx2.TimeoutException) as exc:
            raise GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                "Gemini analysis request timed out.",
            ) from exc
        except Exception as exc:
            raise GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                f"Gemini analysis request failed ({type(exc).__name__}).",
            ) from exc

        raw_text = getattr(response, "text", None)
        if not raw_text or not str(raw_text).strip():
            raise GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                "Gemini analysis request returned an empty response.",
            )

        return str(raw_text).strip()
