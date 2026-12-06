"""SSRF-safe HTTP fetching utilities with redirect, size, and timeout enforcement."""

from dataclasses import dataclass
from enum import Enum
from typing import Optional
from urllib.parse import urljoin
import httpx

from app.core.url_security import (
    DNSResolutionError,
    URLSecurityError,
    validate_url_with_dns,
)


class FetchErrorCategory(str, Enum):
    """Structured error categories for public web retrieval failures."""

    HTTP_403_FORBIDDEN = "http_403_forbidden"
    HTTP_401_UNAUTHORIZED = "http_401_unauthorized"
    HTTP_404_NOT_FOUND = "http_404_not_found"
    HTTP_429_RATE_LIMITED = "http_429_rate_limited"
    RESPONSE_TOO_LARGE = "response_too_large"
    CONNECTION_TIMEOUT = "connection_timeout"
    DNS_FAILURE = "dns_failure"
    ROBOTS_DISALLOWED = "robots_disallowed"
    SSRF_BLOCKED = "ssrf_blocked"
    HTTP_ERROR = "http_error"


def classify_http_status(status_code: int) -> tuple[FetchErrorCategory, str]:
    """Map an HTTP error status code (>= 400) to a structured category and clear message."""
    if status_code == 403:
        return (
            FetchErrorCategory.HTTP_403_FORBIDDEN,
            "HTTP 403 Forbidden: Target website denied automated access.",
        )
    if status_code == 401:
        return (
            FetchErrorCategory.HTTP_401_UNAUTHORIZED,
            "HTTP 401 Unauthorized: Target resource requires authentication.",
        )
    if status_code == 404:
        return (
            FetchErrorCategory.HTTP_404_NOT_FOUND,
            "HTTP 404 Not Found: Requested page could not be found.",
        )
    if status_code == 429:
        return (
            FetchErrorCategory.HTTP_429_RATE_LIMITED,
            "HTTP 429 Rate Limited: Target website is throttling automated requests.",
        )
    return (
        FetchErrorCategory.HTTP_ERROR,
        f"HTTP {status_code}: Target website returned an inaccessible status.",
    )


class WebFetchError(Exception):
    """Raised when a remote web resource cannot be safely or cleanly fetched."""

    def __init__(
        self,
        message: str,
        *,
        category: FetchErrorCategory = FetchErrorCategory.HTTP_ERROR,
        status_code: Optional[int] = None,
        exception_name: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.status_code = status_code
        self.exception_name = exception_name or type(self).__name__


@dataclass(slots=True)
class FetchedPage:
    """Represents a retrieved HTTP response body and metadata."""

    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    body: str
    is_truncated: bool = False
    bytes_retrieved: int = 0


_ALLOWED_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
)

_HTML_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
)


class SafeWebFetcher:
    """Async HTTP fetcher enforcing SSRF, redirect, response-size, and timeout limits."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        max_response_bytes: int = 8_388_608,
        truncate_oversized_html: bool = False,
        max_redirects: int = 5,
        user_agent: str = "SENTINEL-ResearchAgent/0.2",
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_response_bytes = max_response_bytes
        self.truncate_oversized_html = truncate_oversized_html
        self.max_redirects = max_redirects
        self.user_agent = user_agent
        self.transport = transport

    def _create_client(self) -> httpx.AsyncClient:
        kwargs: dict = {
            "follow_redirects": False,
            "timeout": httpx.Timeout(self.timeout_seconds),
            "headers": {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.1",
            },
        }
        if self.transport is not None:
            kwargs["transport"] = self.transport
        return httpx.AsyncClient(**kwargs)

    async def fetch(
        self,
        url: str,
        *,
        allowed_content_types: tuple[str, ...] = _ALLOWED_CONTENT_TYPES,
        allow_truncation: Optional[bool] = None,
    ) -> FetchedPage:
        """Fetch a URL safely, validating DNS and every redirect hop against SSRF rules."""
        visited_hops: set[str] = set()
        current_url = url
        should_truncate = (
            self.truncate_oversized_html
            if allow_truncation is None
            else allow_truncation
        )

        async with self._create_client() as client:
            for _ in range(self.max_redirects + 1):
                try:
                    canonical_url = validate_url_with_dns(current_url)
                except DNSResolutionError as exc:
                    raise WebFetchError(
                        str(exc),
                        category=FetchErrorCategory.DNS_FAILURE,
                        exception_name=type(exc).__name__,
                    ) from exc
                except URLSecurityError as exc:
                    raise WebFetchError(
                        str(exc),
                        category=FetchErrorCategory.SSRF_BLOCKED,
                        exception_name=type(exc).__name__,
                    ) from exc

                if canonical_url in visited_hops:
                    raise WebFetchError(
                        "Redirect loop detected while fetching URL.",
                        category=FetchErrorCategory.HTTP_ERROR,
                    )
                visited_hops.add(canonical_url)

                try:
                    async with client.stream("GET", canonical_url) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if not location:
                                raise WebFetchError(
                                    f"Redirect status {response.status_code} missing Location header.",
                                    category=FetchErrorCategory.HTTP_ERROR,
                                    status_code=response.status_code,
                                )
                            current_url = urljoin(canonical_url, location.strip())
                            continue

                        raw_content_type = (
                            response.headers.get("content-type", "")
                            .split(";", 1)[0]
                            .strip()
                            .lower()
                        )
                        effective_content_type = raw_content_type or "text/html"
                        can_truncate_response = (
                            should_truncate
                            and response.status_code < 400
                            and effective_content_type in _HTML_CONTENT_TYPES
                        )

                        content_length_raw = response.headers.get("content-length")
                        if content_length_raw is not None and not can_truncate_response:
                            try:
                                if int(content_length_raw) > self.max_response_bytes:
                                    raise WebFetchError(
                                        f"Response Content-Length exceeded maximum allowed limit ({self.max_response_bytes} bytes).",
                                        category=FetchErrorCategory.RESPONSE_TOO_LARGE,
                                        status_code=response.status_code,
                                    )
                            except ValueError:
                                pass

                        if (
                            response.status_code < 400
                            and raw_content_type
                            and raw_content_type not in allowed_content_types
                        ):
                            raise WebFetchError(
                                f"Unsupported content type '{raw_content_type}'.",
                                category=FetchErrorCategory.HTTP_ERROR,
                                status_code=response.status_code,
                            )

                        chunks: list[bytes] = []
                        total_bytes = 0
                        is_truncated = False

                        async for chunk in response.aiter_bytes():
                            remaining = self.max_response_bytes - total_bytes
                            if len(chunk) > remaining:
                                if can_truncate_response:
                                    if remaining > 0:
                                        chunks.append(chunk[:remaining])
                                        total_bytes += remaining
                                    is_truncated = True
                                    break
                                raise WebFetchError(
                                    f"Response body exceeded maximum allowed byte limit ({self.max_response_bytes} bytes).",
                                    category=FetchErrorCategory.RESPONSE_TOO_LARGE,
                                    status_code=response.status_code,
                                )
                            chunks.append(chunk)
                            total_bytes += len(chunk)

                        encoding = response.encoding or "utf-8"
                        body = b"".join(chunks).decode(encoding, errors="replace")

                        return FetchedPage(
                            requested_url=url,
                            final_url=canonical_url,
                            status_code=response.status_code,
                            content_type=effective_content_type,
                            body=body,
                            is_truncated=is_truncated,
                            bytes_retrieved=total_bytes,
                        )
                except WebFetchError:
                    raise
                except httpx.TimeoutException as exc:
                    raise WebFetchError(
                        f"Connection timed out while requesting '{canonical_url}'.",
                        category=FetchErrorCategory.CONNECTION_TIMEOUT,
                        exception_name=type(exc).__name__,
                    ) from exc
                except httpx.HTTPError as exc:
                    raise WebFetchError(
                        f"Network error while requesting '{canonical_url}': {type(exc).__name__}.",
                        category=FetchErrorCategory.HTTP_ERROR,
                        exception_name=type(exc).__name__,
                    ) from exc

        raise WebFetchError(
            f"Exceeded maximum redirect limit ({self.max_redirects}).",
            category=FetchErrorCategory.HTTP_ERROR,
        )
