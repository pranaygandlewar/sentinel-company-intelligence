"""Real autonomous Research Agent for public company intelligence retrieval."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
import httpx

from app.agents.base import AgentStage, BaseAgent
from app.core.config import Settings, get_settings
from app.core.url_security import (
    DNSResolutionError,
    URLSecurityError,
    validate_url_with_dns,
)
from app.services.html_extractor import extract_html_content
from app.services.web_fetcher import (
    FetchErrorCategory,
    SafeWebFetcher,
    WebFetchError,
    classify_http_status,
)


class ResearchAgentError(Exception):
    """Raised when the Research Agent cannot retrieve any usable public sources."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = FetchErrorCategory.HTTP_ERROR.value,
        events: Optional[list["ResearchEventData"]] = None,
        partial_sources: Optional[list["RetrievedSourceData"]] = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.events = events or []
        self.partial_sources = partial_sources or []


@dataclass(slots=True)
class RetrievedSourceData:
    """Extracted and normalized representation of a single retrieved public page."""

    source_url: str
    canonical_url: str
    page_title: str
    meta_description: Optional[str]
    headings: list[str]
    extracted_text: str
    extracted_facts: list[str]
    content_hash: str
    http_status: int
    retrieval_status: str
    retrieved_at: datetime
    is_truncated: bool = False
    bytes_retrieved: Optional[int] = None


@dataclass(slots=True)
class ResearchEventData:
    """Audit event emitted during a Research Agent run."""

    stage: str
    event_type: str
    message: str
    source_url: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _robots_check_url(url: str) -> str:
    parsed = urlparse(url)
    return url if parsed.path else f"{url}/"


def _origin_key(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


class ResearchAgent(BaseAgent):
    """Collects verifiable public company pages, facts, and metadata safely."""

    stage = AgentStage.RESEARCH

    def __init__(
        self,
        settings: Optional[Settings] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.fetcher = SafeWebFetcher(
            timeout_seconds=self.settings.research_timeout_seconds,
            max_response_bytes=self.settings.research_max_response_bytes,
            truncate_oversized_html=self.settings.research_truncate_oversized_html,
            max_redirects=self.settings.research_max_redirects,
            user_agent=self.settings.research_user_agent,
            transport=transport,
        )

    async def _load_robots_parser(
        self,
        origin_url: str,
        events: list[ResearchEventData],
        robots_cache: dict[str, tuple[Optional[RobotFileParser], str]],
    ) -> tuple[Optional[RobotFileParser], str]:
        if origin_url in robots_cache:
            return robots_cache[origin_url]

        robots_url = f"{origin_url}/robots.txt"
        parser = RobotFileParser()

        try:
            page = await self.fetcher.fetch(
                robots_url,
                allowed_content_types=("text/plain", "text/html"),
                allow_truncation=False,
            )
        except WebFetchError as exc:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="robots_checked",
                    message=(
                        f"Could not retrieve robots.txt [{exc.category.value}] ({exc}); "
                        "proceeding cautiously."
                    ),
                    source_url=robots_url,
                    details={
                        "url": robots_url,
                        "robots_txt": "unavailable",
                        "error_code": exc.category.value,
                    },
                )
            )
            robots_cache[origin_url] = (None, "unavailable")
            return None, "unavailable"

        if page.status_code in (401, 403):
            parser.parse(["User-agent: *", "Disallow: /"])
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="robots_checked",
                    message=(
                        f"robots.txt returned HTTP {page.status_code}; "
                        "respecting access restriction and disallowing crawl."
                    ),
                    source_url=robots_url,
                    details={
                        "url": robots_url,
                        "robots_txt": "disallowed",
                        "http_status": page.status_code,
                    },
                )
            )
            robots_cache[origin_url] = (parser, "disallowed")
            return parser, "disallowed"

        if page.status_code >= 400:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="robots_checked",
                    message=f"No robots.txt directives found (HTTP {page.status_code}).",
                    source_url=robots_url,
                    details={
                        "url": robots_url,
                        "robots_txt": "unavailable",
                        "http_status": page.status_code,
                    },
                )
            )
            robots_cache[origin_url] = (None, "unavailable")
            return None, "unavailable"

        parser.parse(page.body.splitlines())
        events.append(
            ResearchEventData(
                stage=self.stage.value,
                event_type="robots_checked",
                message="Loaded and parsed target robots.txt directives.",
                source_url=page.final_url,
                details={
                    "url": page.final_url,
                    "robots_txt": "loaded",
                    "http_status": page.status_code,
                },
            )
        )
        robots_cache[origin_url] = (parser, "loaded")
        return parser, "loaded"

    def _is_allowed_by_robots(
        self,
        parser: Optional[RobotFileParser],
        target_url: str,
    ) -> bool:
        if parser is None:
            return True
        return parser.can_fetch(
            self.settings.research_user_agent,
            _robots_check_url(target_url),
        )

    async def _attempt_retrieve_url(
        self,
        target_url: str,
        *,
        label: str,
        role: str,
        events: list[ResearchEventData],
        robots_cache: dict[str, tuple[Optional[RobotFileParser], str]],
        visited_urls: set[str],
        seen_hashes: set[str],
    ) -> tuple[Optional[RetrievedSourceData], list[str], Optional[tuple[FetchErrorCategory, str]]]:
        """Validate, fetch, extract, and deduplicate a single target URL with structured diagnostics."""
        try:
            normalized_url = validate_url_with_dns(target_url)
        except DNSResolutionError as exc:
            msg = f"{label} DNS resolution failed: {exc}"
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=f"[{FetchErrorCategory.DNS_FAILURE.value}] {msg}",
                    source_url=target_url,
                    details={
                        "url": target_url,
                        "role": role,
                        "validation": "failed",
                        "robots_txt": "not_checked",
                        "fetch_attempted": False,
                        "http_status": None,
                        "exception": type(exc).__name__,
                        "error_code": FetchErrorCategory.DNS_FAILURE.value,
                    },
                )
            )
            return None, [], (FetchErrorCategory.DNS_FAILURE, msg)
        except URLSecurityError as exc:
            msg = f"{label} blocked by URL security policy: {exc}"
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=f"[{FetchErrorCategory.SSRF_BLOCKED.value}] {msg}",
                    source_url=target_url,
                    details={
                        "url": target_url,
                        "role": role,
                        "validation": "failed",
                        "robots_txt": "not_checked",
                        "fetch_attempted": False,
                        "http_status": None,
                        "exception": type(exc).__name__,
                        "error_code": FetchErrorCategory.SSRF_BLOCKED.value,
                    },
                )
            )
            return None, [], (FetchErrorCategory.SSRF_BLOCKED, msg)

        if normalized_url in visited_urls:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_skipped",
                    message="Skipped duplicate URL already queued or retrieved.",
                    source_url=normalized_url,
                    details={
                        "url": normalized_url,
                        "role": role,
                        "validation": "passed",
                        "robots_txt": "not_checked",
                        "fetch_attempted": False,
                        "http_status": None,
                        "exception": None,
                        "error_code": None,
                    },
                )
            )
            return None, [], None
        visited_urls.add(normalized_url)

        robots_parser, robots_load_state = await self._load_robots_parser(
            _origin_key(normalized_url), events, robots_cache
        )
        if not self._is_allowed_by_robots(robots_parser, normalized_url):
            msg = f"{label} crawl disallowed by target robots.txt."
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_skipped",
                    message=f"[{FetchErrorCategory.ROBOTS_DISALLOWED.value}] {msg}",
                    source_url=normalized_url,
                    details={
                        "url": normalized_url,
                        "role": role,
                        "validation": "passed",
                        "robots_txt": "disallowed",
                        "fetch_attempted": False,
                        "http_status": None,
                        "exception": None,
                        "error_code": FetchErrorCategory.ROBOTS_DISALLOWED.value,
                    },
                )
            )
            return None, [], (FetchErrorCategory.ROBOTS_DISALLOWED, msg)

        robots_result = "allowed" if robots_load_state == "loaded" else robots_load_state

        try:
            page = await self.fetcher.fetch(normalized_url)
        except WebFetchError as exc:
            msg = f"{label} retrieval failed: {exc}"
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=f"[{exc.category.value}] {msg}",
                    source_url=normalized_url,
                    details={
                        "url": normalized_url,
                        "role": role,
                        "validation": "passed",
                        "robots_txt": robots_result,
                        "fetch_attempted": True,
                        "http_status": exc.status_code,
                        "exception": exc.exception_name,
                        "error_code": exc.category.value,
                    },
                )
            )
            return None, [], (exc.category, msg)

        if page.final_url != normalized_url:
            if page.final_url in visited_urls:
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_skipped",
                        message="Skipped duplicate page (redirected to an already visited URL).",
                        source_url=normalized_url,
                        details={
                            "url": normalized_url,
                            "final_url": page.final_url,
                            "role": role,
                            "validation": "passed",
                            "robots_txt": robots_result,
                            "fetch_attempted": True,
                            "http_status": page.status_code,
                            "exception": None,
                            "error_code": None,
                        },
                    )
                )
                return None, [], None
            visited_urls.add(page.final_url)

        if page.status_code >= 400:
            category, description = classify_http_status(page.status_code)
            msg = f"{label} inaccessible ({description})"
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=f"[{category.value}] {msg}",
                    source_url=page.final_url,
                    details={
                        "url": page.final_url,
                        "role": role,
                        "validation": "passed",
                        "robots_txt": robots_result,
                        "fetch_attempted": True,
                        "http_status": page.status_code,
                        "exception": None,
                        "error_code": category.value,
                    },
                )
            )
            return None, [], (category, msg)

        extracted = extract_html_content(
            page.body,
            page.final_url,
            max_extracted_chars=self.settings.research_max_extracted_chars,
        )
        if not extracted.extracted_text and not extracted.page_title:
            msg = f"{label} returned no extractable text or title content."
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=msg,
                    source_url=page.final_url,
                    details={
                        "url": page.final_url,
                        "role": role,
                        "validation": "passed",
                        "robots_txt": robots_result,
                        "fetch_attempted": True,
                        "http_status": page.status_code,
                        "exception": None,
                        "error_code": FetchErrorCategory.HTTP_ERROR.value,
                    },
                )
            )
            return None, [], (FetchErrorCategory.HTTP_ERROR, msg)

        if extracted.content_hash in seen_hashes:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_skipped",
                    message="Skipped duplicate page with identical extracted content.",
                    source_url=page.final_url,
                    details={
                        "url": page.final_url,
                        "role": role,
                        "validation": "passed",
                        "robots_txt": robots_result,
                        "fetch_attempted": True,
                        "http_status": page.status_code,
                        "exception": None,
                        "error_code": None,
                    },
                )
            )
            return None, [], None

        seen_hashes.add(extracted.content_hash)
        retrieval_status = "truncated" if page.is_truncated else "retrieved"
        source_data = RetrievedSourceData(
            source_url=page.final_url,
            canonical_url=page.final_url,
            page_title=extracted.page_title,
            meta_description=extracted.meta_description,
            headings=extracted.headings,
            extracted_text=extracted.extracted_text,
            extracted_facts=extracted.extracted_facts,
            content_hash=extracted.content_hash,
            http_status=page.status_code,
            retrieval_status=retrieval_status,
            retrieved_at=_utc_now(),
            is_truncated=page.is_truncated,
            bytes_retrieved=page.bytes_retrieved,
        )

        msg = (
            f"Retrieved truncated HTML prefix for '{extracted.page_title or page.final_url}' "
            f"({page.bytes_retrieved} bytes, capped at {self.settings.research_max_response_bytes} bytes; "
            "only retrieved prefix reviewed)."
            if page.is_truncated
            else f"Retrieved '{extracted.page_title or page.final_url}' ({len(extracted.extracted_text)} chars)."
        )
        events.append(
            ResearchEventData(
                stage=self.stage.value,
                event_type="page_retrieved",
                message=msg,
                source_url=page.final_url,
                details={
                    "url": page.final_url,
                    "role": role,
                    "validation": "passed",
                    "robots_txt": robots_result,
                    "fetch_attempted": True,
                    "http_status": page.status_code,
                    "exception": None,
                    "error_code": None,
                    "is_truncated": page.is_truncated,
                    "bytes_retrieved": page.bytes_retrieved,
                },
            )
        )
        discovered_urls = [link.url for link in extracted.discovered_links]
        return source_data, discovered_urls, None

    async def run(self, investigation_id: str, context: dict[str, Any]) -> dict[str, Any]:
        """Retrieve homepage, additional explicit URLs, and prioritized company pages."""
        company_name = str(context.get("company_name") or "").strip()
        raw_website_url = context.get("website_url")
        raw_additional_urls = [
            str(u).strip()
            for u in (context.get("additional_urls") or [])
            if str(u).strip()
        ]

        if (not raw_website_url or not str(raw_website_url).strip()) and not raw_additional_urls:
            raise ResearchAgentError(
                "Investigation has no website_url or additional_urls configured for Research Agent retrieval.",
                error_code=FetchErrorCategory.HTTP_ERROR.value,
            )

        events: list[ResearchEventData] = [
            ResearchEventData(
                stage=self.stage.value,
                event_type="research_started",
                message=(
                    f"Starting public web research for '{company_name or raw_website_url}' "
                    f"({len(raw_additional_urls)} additional URL(s) queued)."
                ),
                source_url=str(raw_website_url) if raw_website_url else raw_additional_urls[0],
                details={
                    "website_url": str(raw_website_url) if raw_website_url else None,
                    "additional_urls_count": len(raw_additional_urls),
                },
            )
        ]

        sources: list[RetrievedSourceData] = []
        visited_urls: set[str] = set()
        seen_hashes: set[str] = set()
        robots_cache: dict[str, tuple[Optional[RobotFileParser], str]] = {}
        discovered_candidates: list[str] = []
        primary_failure: Optional[tuple[FetchErrorCategory, str]] = None
        homepage_warning: Optional[tuple[FetchErrorCategory, str]] = None

        max_pages = max(1, self.settings.research_max_pages)

        # 1. Retrieve primary website homepage if provided
        if raw_website_url and str(raw_website_url).strip():
            home_src, home_links, home_err = await self._attempt_retrieve_url(
                str(raw_website_url),
                label="Homepage",
                role="homepage",
                events=events,
                robots_cache=robots_cache,
                visited_urls=visited_urls,
                seen_hashes=seen_hashes,
            )
            if home_err is not None:
                if home_err[0] == FetchErrorCategory.SSRF_BLOCKED:
                    raise ResearchAgentError(
                        home_err[1],
                        error_code=home_err[0].value,
                        events=events,
                        partial_sources=sources,
                    )
                primary_failure = home_err
                homepage_warning = home_err
            elif home_src is not None:
                sources.append(home_src)
                discovered_candidates.extend(home_links)

        # 2. Attempt every additional explicitly supplied public company URL independently
        for extra_url in raw_additional_urls:
            if len(sources) >= max_pages:
                break
            extra_src, extra_links, extra_err = await self._attempt_retrieve_url(
                extra_url,
                label="Additional URL",
                role="additional_url",
                events=events,
                robots_cache=robots_cache,
                visited_urls=visited_urls,
                seen_hashes=seen_hashes,
            )
            if extra_src is not None:
                sources.append(extra_src)
                discovered_candidates.extend(extra_links)
            elif extra_err is not None and primary_failure is None:
                primary_failure = extra_err

        # 3. Crawl prioritized discovered internal pages up to max_pages
        for candidate_url in discovered_candidates:
            if len(sources) >= max_pages:
                break
            if candidate_url in visited_urls:
                continue
            sub_src, _, _ = await self._attempt_retrieve_url(
                candidate_url,
                label="Page",
                role="discovered_page",
                events=events,
                robots_cache=robots_cache,
                visited_urls=visited_urls,
                seen_hashes=seen_hashes,
            )
            if sub_src is not None:
                sources.append(sub_src)

        if not sources:
            if primary_failure is not None:
                err_cat, err_msg = primary_failure
            else:
                err_cat = FetchErrorCategory.HTTP_ERROR
                err_msg = "No accessible public pages could be retrieved from the target URL(s)."
            raise ResearchAgentError(
                err_msg,
                error_code=err_cat.value,
                events=events,
                partial_sources=[],
            )

        return {
            "investigation_id": investigation_id,
            "sources": sources,
            "events": events,
            "homepage_warning": homepage_warning[1] if homepage_warning else None,
            "homepage_error_code": homepage_warning[0].value if homepage_warning else None,
        }
