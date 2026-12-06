"""Real autonomous Research Agent for public company intelligence retrieval."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
import httpx

from app.agents.base import AgentStage, BaseAgent
from app.core.config import Settings, get_settings
from app.core.url_security import URLSecurityError, validate_url_with_dns
from app.services.html_extractor import extract_html_content
from app.services.web_fetcher import SafeWebFetcher, WebFetchError


class ResearchAgentError(Exception):
    """Raised when the Research Agent cannot complete minimum source retrieval."""

    def __init__(
        self,
        message: str,
        events: Optional[list["ResearchEventData"]] = None,
    ) -> None:
        super().__init__(message)
        self.events = events or []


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


@dataclass(slots=True)
class ResearchEventData:
    """Audit event emitted during a Research Agent run."""

    stage: str
    event_type: str
    message: str
    source_url: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _robots_check_url(url: str) -> str:
    parsed = urlparse(url)
    return url if parsed.path else f"{url}/"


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
            max_redirects=self.settings.research_max_redirects,
            user_agent=self.settings.research_user_agent,
            transport=transport,
        )

    async def _load_robots_parser(
        self,
        root_url: str,
        events: list[ResearchEventData],
    ) -> Optional[RobotFileParser]:
        parsed = urlparse(root_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        parser = RobotFileParser()

        try:
            page = await self.fetcher.fetch(
                robots_url,
                allowed_content_types=("text/plain", "text/html"),
            )
        except WebFetchError as exc:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="robots_checked",
                    message=f"Could not retrieve robots.txt ({exc}); proceeding cautiously.",
                    source_url=robots_url,
                )
            )
            return None

        if page.status_code in (401, 403):
            parser.parse(["User-agent: *", "Disallow: /"])
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="robots_checked",
                    message=f"robots.txt returned HTTP {page.status_code}; crawling disallowed.",
                    source_url=robots_url,
                )
            )
            return parser

        if page.status_code >= 400:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="robots_checked",
                    message=f"No robots.txt directives found (HTTP {page.status_code}).",
                    source_url=robots_url,
                )
            )
            return None

        parser.parse(page.body.splitlines())
        events.append(
            ResearchEventData(
                stage=self.stage.value,
                event_type="robots_checked",
                message="Loaded and parsed target robots.txt directives.",
                source_url=page.final_url,
            )
        )
        return parser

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

    async def run(self, investigation_id: str, context: dict[str, Any]) -> dict[str, Any]:
        """Retrieve homepage and prioritized company pages for an investigation."""
        company_name = str(context.get("company_name") or "").strip()
        raw_website_url = context.get("website_url")
        if not raw_website_url or not str(raw_website_url).strip():
            raise ResearchAgentError(
                "Investigation has no website_url configured for Research Agent retrieval."
            )

        events: list[ResearchEventData] = []
        sources: list[RetrievedSourceData] = []

        try:
            normalized_root = validate_url_with_dns(str(raw_website_url))
        except URLSecurityError as exc:
            raise ResearchAgentError(f"Invalid or blocked website URL: {exc}") from exc

        events.append(
            ResearchEventData(
                stage=self.stage.value,
                event_type="research_started",
                message=f"Starting public web research for '{company_name or normalized_root}'.",
                source_url=normalized_root,
            )
        )

        robots_parser = await self._load_robots_parser(normalized_root, events)

        if not self._is_allowed_by_robots(robots_parser, normalized_root):
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_skipped",
                    message="Homepage crawl disallowed by target robots.txt.",
                    source_url=normalized_root,
                )
            )
            raise ResearchAgentError(
                "Target website disallows crawling via robots.txt.",
                events=events,
            )

        try:
            homepage = await self.fetcher.fetch(normalized_root)
        except WebFetchError as exc:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=f"Homepage retrieval failed: {exc}",
                    source_url=normalized_root,
                )
            )
            raise ResearchAgentError(
                f"Unable to retrieve homepage: {exc}",
                events=events,
            ) from exc

        if homepage.status_code >= 400:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message=f"Homepage returned HTTP {homepage.status_code}.",
                    source_url=homepage.final_url,
                )
            )
            raise ResearchAgentError(
                f"Homepage returned inaccessible HTTP status {homepage.status_code}.",
                events=events,
            )

        homepage_extracted = extract_html_content(
            homepage.body,
            homepage.final_url,
            max_extracted_chars=self.settings.research_max_extracted_chars,
        )
        if not homepage_extracted.extracted_text and not homepage_extracted.page_title:
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_failed",
                    message="Homepage returned no extractable text or title content.",
                    source_url=homepage.final_url,
                )
            )
            raise ResearchAgentError(
                "Homepage returned empty or non-extractable content.",
                events=events,
            )

        visited_urls: set[str] = {normalized_root, homepage.final_url}
        seen_hashes: set[str] = {homepage_extracted.content_hash}

        sources.append(
            RetrievedSourceData(
                source_url=homepage.final_url,
                canonical_url=homepage.final_url,
                page_title=homepage_extracted.page_title,
                meta_description=homepage_extracted.meta_description,
                headings=homepage_extracted.headings,
                extracted_text=homepage_extracted.extracted_text,
                extracted_facts=homepage_extracted.extracted_facts,
                content_hash=homepage_extracted.content_hash,
                http_status=homepage.status_code,
                retrieval_status="retrieved",
                retrieved_at=_utc_now(),
            )
        )
        events.append(
            ResearchEventData(
                stage=self.stage.value,
                event_type="page_retrieved",
                message=f"Retrieved homepage ({len(homepage_extracted.extracted_text)} chars extracted).",
                source_url=homepage.final_url,
            )
        )

        # Crawl prioritized internal pages discovered on the homepage
        max_pages = max(1, self.settings.research_max_pages)
        for candidate in homepage_extracted.discovered_links:
            if len(sources) >= max_pages:
                break

            if candidate.url in visited_urls:
                continue
            visited_urls.add(candidate.url)

            if not self._is_allowed_by_robots(robots_parser, candidate.url):
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_skipped",
                        message="Skipped page disallowed by robots.txt.",
                        source_url=candidate.url,
                    )
                )
                continue

            try:
                subpage = await self.fetcher.fetch(candidate.url)
            except WebFetchError as exc:
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_failed",
                        message=f"Skipped inaccessible page: {exc}",
                        source_url=candidate.url,
                    )
                )
                continue

            if subpage.final_url in visited_urls and subpage.final_url != candidate.url:
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_skipped",
                        message="Skipped duplicate page (redirected to an already retrieved URL).",
                        source_url=candidate.url,
                    )
                )
                continue
            visited_urls.add(subpage.final_url)

            if subpage.status_code >= 400:
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_failed",
                        message=f"Page returned HTTP {subpage.status_code}.",
                        source_url=subpage.final_url,
                    )
                )
                continue

            extracted = extract_html_content(
                subpage.body,
                subpage.final_url,
                max_extracted_chars=self.settings.research_max_extracted_chars,
            )
            if not extracted.extracted_text:
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_skipped",
                        message="Skipped page with no extractable text content.",
                        source_url=subpage.final_url,
                    )
                )
                continue

            if extracted.content_hash in seen_hashes:
                events.append(
                    ResearchEventData(
                        stage=self.stage.value,
                        event_type="page_skipped",
                        message="Skipped duplicate page with identical extracted content.",
                        source_url=subpage.final_url,
                    )
                )
                continue

            seen_hashes.add(extracted.content_hash)
            sources.append(
                RetrievedSourceData(
                    source_url=subpage.final_url,
                    canonical_url=subpage.final_url,
                    page_title=extracted.page_title,
                    meta_description=extracted.meta_description,
                    headings=extracted.headings,
                    extracted_text=extracted.extracted_text,
                    extracted_facts=extracted.extracted_facts,
                    content_hash=extracted.content_hash,
                    http_status=subpage.status_code,
                    retrieval_status="retrieved",
                    retrieved_at=_utc_now(),
                )
            )
            events.append(
                ResearchEventData(
                    stage=self.stage.value,
                    event_type="page_retrieved",
                    message=f"Retrieved '{extracted.page_title or subpage.final_url}' ({len(extracted.extracted_text)} chars).",
                    source_url=subpage.final_url,
                )
            )

        return {
            "investigation_id": investigation_id,
            "sources": sources,
            "events": events,
        }
