"""Autonomous Evidence Verification Agent grounded in persisted ResearchSource rows."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from app.agents.base import AgentStage, BaseAgent
from app.core.config import Settings, get_settings
from app.models.investigation import ResearchSource
from app.services.evidence_validator import (
    EvidenceValidationError,
    ValidatedClaim,
    validate_gemini_claims_output,
)
from app.services.gemini_service import GeminiService, GeminiServiceError


@dataclass(slots=True)
class VerificationEventData:
    """Audit event emitted during a Verification Agent run."""

    stage: str
    event_type: str
    message: str
    source_url: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class VerificationAgentError(Exception):
    """Raised when VerificationAgent fails before producing valid verified records."""

    def __init__(
        self,
        message: str,
        events: Optional[list[VerificationEventData]] = None,
    ) -> None:
        super().__init__(message)
        self.events = events or []


_MAX_CHARS_PER_SOURCE_IN_PROMPT = 20_000


class VerificationAgent(BaseAgent):
    """Extracts and deterministically verifies company claims against ResearchSource rows."""

    stage = AgentStage.VERIFICATION

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def _build_source_payloads(sources: list[ResearchSource]) -> list[dict[str, Any]]:
        payloads: list[dict[str, Any]] = []
        for src in sources:
            payloads.append(
                {
                    "source_id": src.id,
                    "source_url": src.source_url,
                    "page_title": src.page_title,
                    "meta_description": src.meta_description,
                    "headings": src.headings,
                    "extracted_text": (src.extracted_text or "")[:_MAX_CHARS_PER_SOURCE_IN_PROMPT],
                }
            )
        return payloads

    async def run(self, investigation_id: str, context: dict[str, Any]) -> dict[str, Any]:
        """Extract claims from persisted sources using Gemini and validate deterministically."""
        company_name = str(context.get("company_name") or "").strip()
        website_url = context.get("website_url")
        sources: list[ResearchSource] = list(context.get("sources") or [])

        if not sources:
            raise VerificationAgentError(
                "Cannot verify investigation without persisted ResearchSource records."
            )

        events: list[VerificationEventData] = [
            VerificationEventData(
                stage=self.stage.value,
                event_type="verification_started",
                message=f"Starting evidence verification across {len(sources)} persisted source(s).",
                source_url=website_url,
            )
        ]

        source_payloads = self._build_source_payloads(sources)

        try:
            raw_json = await asyncio.to_thread(
                GeminiService.extract_structured_claims,
                self.settings,
                company_name=company_name,
                website_url=website_url,
                sources=source_payloads,
            )
        except GeminiServiceError as exc:
            events.append(
                VerificationEventData(
                    stage=self.stage.value,
                    event_type="verification_error",
                    message=str(exc),
                    source_url=website_url,
                )
            )
            raise VerificationAgentError(str(exc), events=events) from exc

        try:
            validation_report = validate_gemini_claims_output(raw_json, sources)
        except EvidenceValidationError as exc:
            events.append(
                VerificationEventData(
                    stage=self.stage.value,
                    event_type="verification_error",
                    message=str(exc),
                    source_url=website_url,
                )
            )
            raise VerificationAgentError(str(exc), events=events) from exc

        if (
            validation_report.rejected_references > 0
            or validation_report.rejected_claims > 0
            or validation_report.downgraded_claims > 0
        ):
            events.append(
                VerificationEventData(
                    stage=self.stage.value,
                    event_type="evidence_sanitized",
                    message=(
                        f"Deterministic validator discarded {validation_report.rejected_references} "
                        f"ungrounded/non-semantic source reference(s), {validation_report.rejected_claims} "
                        f"malformed claim(s), and downgraded {validation_report.downgraded_claims} "
                        "semantically unsupported claim(s)."
                    ),
                    source_url=website_url,
                )
            )

        verified_claims: list[ValidatedClaim] = validation_report.claims
        events.append(
            VerificationEventData(
                stage=self.stage.value,
                event_type="claims_verified",
                message=f"Validated {len(verified_claims)} claim(s) against persisted sources.",
                source_url=website_url,
            )
        )

        return {
            "investigation_id": investigation_id,
            "claims": verified_claims,
            "events": events,
            "rejected_references": validation_report.rejected_references,
            "rejected_claims": validation_report.rejected_claims,
            "downgraded_claims": validation_report.downgraded_claims,
        }
