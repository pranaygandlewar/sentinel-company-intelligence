"""SSRF-safe HTTP fetching utilities with redirect, size, and timeout enforcement."""

from dataclasses import dataclass
from typing import Optional
from urllib.parse import urljoin
import httpx

from app.core.url_security import URLSecurityError, validate_url_with_dns


class WebFetchError(Exception):
    """Raised when a remote web resource cannot be safely or cleanly fetched."""


@dataclass(slots=True)
class FetchedPage:
    """Represents a retrieved HTTP response body and metadata."""

    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    body: str


_ALLOWED_CONTENT_TYPES = (
    "text/html",
    "application/xhtml+xml",
    "text/plain",
)


class SafeWebFetcher:
    """Async HTTP fetcher enforcing SSRF, redirect, response-size, and timeout limits."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 10.0,
        max_response_bytes: int = 2_097_152,
        max_redirects: int = 5,
        user_agent: str = "SENTINEL-ResearchAgent/0.2",
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_response_bytes = max_response_bytes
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
    ) -> FetchedPage:
        """Fetch a URL safely, validating DNS and every redirect hop against SSRF rules."""
        visited_hops: set[str] = set()
        current_url = url

        async with self._create_client() as client:
            for _ in range(self.max_redirects + 1):
                try:
                    canonical_url = validate_url_with_dns(current_url)
                except URLSecurityError as exc:
                    raise WebFetchError(str(exc)) from exc

                if canonical_url in visited_hops:
                    raise WebFetchError("Redirect loop detected while fetching URL.")
                visited_hops.add(canonical_url)

                try:
                    async with client.stream("GET", canonical_url) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if not location:
                                raise WebFetchError(
                                    f"Redirect status {response.status_code} missing Location header."
                                )
                            current_url = urljoin(canonical_url, location.strip())
                            continue

                        content_length_raw = response.headers.get("content-length")
                        if content_length_raw is not None:
                            try:
                                if int(content_length_raw) > self.max_response_bytes:
                                    raise WebFetchError(
                                        "Response Content-Length exceeds maximum allowed size."
                                    )
                            except ValueError:
                                pass

                        raw_content_type = (
                            response.headers.get("content-type", "")
                            .split(";", 1)[0]
                            .strip()
                            .lower()
                        )
                        if (
                            response.status_code < 400
                            and raw_content_type
                            and raw_content_type not in allowed_content_types
                        ):
                            raise WebFetchError(
                                f"Unsupported content type '{raw_content_type}'."
                            )

                        chunks: list[bytes] = []
                        total_bytes = 0
                        async for chunk in response.aiter_bytes():
                            total_bytes += len(chunk)
                            if total_bytes > self.max_response_bytes:
                                raise WebFetchError(
                                    "Response body exceeded maximum allowed byte limit."
                                )
                            chunks.append(chunk)

                        encoding = response.encoding or "utf-8"
                        body = b"".join(chunks).decode(encoding, errors="replace")

                        return FetchedPage(
                            requested_url=url,
                            final_url=canonical_url,
                            status_code=response.status_code,
                            content_type=raw_content_type or "text/html",
                            body=body,
                        )
                except WebFetchError:
                    raise
                except httpx.TimeoutException as exc:
                    raise WebFetchError(f"Request timed out for '{canonical_url}'.") from exc
                except httpx.HTTPError as exc:
                    raise WebFetchError(
                        f"Network error while requesting '{canonical_url}': {type(exc).__name__}."
                    ) from exc

        raise WebFetchError(f"Exceeded maximum redirect limit ({self.max_redirects}).")
