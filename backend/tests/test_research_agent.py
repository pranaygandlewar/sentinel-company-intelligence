"""Comprehensive mocked tests for SENTINEL Phase 2B Research Agent, SSRF guards, and API."""

import socket
from unittest.mock import patch
from fastapi.testclient import TestClient
import httpx
import pytest

from app.agents.orchestrator import InvestigationOrchestrator
from app.api.routes.investigations import get_orchestrator
from app.core.config import Settings
from app.core.url_security import URLSecurityError, validate_and_normalize_url, validate_url_with_dns
from app.database import get_db
from app.services.html_extractor import extract_html_content
from app.services.web_fetcher import SafeWebFetcher, WebFetchError


def _public_dns_addrinfo(host: str, port: int, **_: object):
    """Mock DNS resolver returning a public IPv4 address for non-blocked domains."""
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _make_settings(**overrides: object) -> Settings:
    defaults = {
        "_env_file": None,
        "research_max_pages": 6,
        "research_timeout_seconds": 5.0,
        "research_max_response_bytes": 100_000,
        "research_max_redirects": 4,
        "research_max_extracted_chars": 15_000,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _wire_mock_orchestrator(
    client: TestClient,
    transport: httpx.AsyncBaseTransport,
    settings: Settings | None = None,
) -> None:
    cfg = settings or _make_settings()
    client.app.dependency_overrides[get_orchestrator] = lambda: InvestigationOrchestrator(
        settings=cfg,
        transport=transport,
    )


def test_url_validation_and_ssrf_blocking() -> None:
    # Valid public HTTP/HTTPS normalization
    assert (
        validate_and_normalize_url("HTTPS://Example.COM:443/about/#team")
        == "https://example.com/about"
    )
    assert validate_and_normalize_url("http://example.com:80/") == "http://example.com"

    invalid_urls = [
        "",
        "   ",
        "not-a-url",
        "ftp://example.com/file",
        "javascript:alert(1)",
        "http://user:pass@example.com",
        "http://localhost:8000",
        "http://sub.localhost/api",
        "http://127.0.0.1:8000/health",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://172.16.4.1/",
        "http://192.168.1.1/",
        "http://100.64.0.1/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://service.internal/admin",
    ]
    for bad in invalid_urls:
        with pytest.raises(URLSecurityError):
            validate_and_normalize_url(bad)


def test_dns_rebinding_ssrf_blocked() -> None:
    private_dns = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
    ]
    with patch("app.core.url_security.socket.getaddrinfo", return_value=private_dns):
        with pytest.raises(URLSecurityError, match="blocked internal/reserved range"):
            validate_url_with_dns("https://rebind.example.com")

    metadata_dns = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80)),
    ]
    with patch("app.core.url_security.socket.getaddrinfo", return_value=metadata_dns):
        with pytest.raises(URLSecurityError, match="blocked internal/reserved range"):
            validate_url_with_dns("http://evil-metadata.example.com")


def test_html_extraction_removes_noise_and_prioritizes_links() -> None:
    malformed_html = """
    <html>
      <head>
        <title>  Acme Robotics — Autonomous Systems </title>
        <meta name="description" content="Acme Robotics builds industrial automation software." />
        <script>window.__secret = 'ignore me';</script>
        <style>.hidden { display: none; }</style>
      </head>
      <body>
        <!-- Internal developer comment -->
        <nav>
          <a href="/privacy">Privacy Policy</a>
          <a href="/about">About Us</a>
          <a href="/products">Products</a>
          <a href="/team">Leadership Team</a>
          <a href="/contact">Contact</a>
          <a href="https://external.example.org/other">External</a>
          <a href="mailto:hello@acme.example.com">Email</a>
        </nav>
        <main>
          <h1>Autonomous Warehouse Intelligence
          <p>Acme Robotics deploys computer vision and fleet orchestration for logistics hubs.</p>
          <h2>Core Platform</h2>
          <p>Founded in Austin, our platform coordinates over 500 warehouse deployments globally.
        </main>
        <footer>Copyright 2026 Acme Robotics</footer>
      </body>
    </html>
    """
    extracted = extract_html_content(malformed_html, "https://acme.example.com")

    assert extracted.page_title == "Acme Robotics — Autonomous Systems"
    assert extracted.meta_description == "Acme Robotics builds industrial automation software."
    assert "Autonomous Warehouse Intelligence" in extracted.headings
    assert "Core Platform" in extracted.headings
    assert "ignore me" not in extracted.extracted_text
    assert "Internal developer comment" not in extracted.extracted_text
    assert "Copyright 2026" not in extracted.extracted_text
    assert "fleet orchestration for logistics hubs" in extracted.extracted_text
    assert len(extracted.extracted_facts) >= 2

    discovered_urls = [link.url for link in extracted.discovered_links]
    assert "https://acme.example.com/about" in discovered_urls
    assert "https://acme.example.com/products" in discovered_urls
    assert "https://acme.example.com/team" in discovered_urls
    assert "https://acme.example.com/contact" in discovered_urls
    assert "https://external.example.org/other" not in discovered_urls
    assert "https://acme.example.com/privacy" not in discovered_urls
    # /about should rank ahead of /contact
    assert discovered_urls.index("https://acme.example.com/about") < discovered_urls.index(
        "https://acme.example.com/contact"
    )


def test_run_investigation_retrieves_pages_deduplicates_and_persists_evidence(
    client: TestClient,
) -> None:
    homepage_html = """
    <html>
      <head><title>NovaCloud | Enterprise Cloud Infrastructure</title></head>
      <body>
        <nav>
          <a href="/about">About</a>
          <a href="/about/">About Trailing</a>
          <a href="/products">Products</a>
          <a href="/about-mirror">About Mirror</a>
          <a href="/private/admin">Admin</a>
          <a href="/broken-page">Careers</a>
        </nav>
        <main>
          <h1>NovaCloud Platform</h1>
          <p>NovaCloud provides managed Kubernetes and observability tools for engineering teams.</p>
        </main>
      </body>
    </html>
    """
    about_html = """
    <html>
      <head><title>About NovaCloud</title></head>
      <body>
        <main>
          <h1>About Our Company</h1>
          <p>Founded in 2021, NovaCloud operates cloud regions across North America and Europe.</p>
        </main>
      </body>
    </html>
    """
    products_html = """
    <html>
      <head><title>NovaCloud Products</title></head>
      <body>
        <main>
          <h1>Products &amp; Solutions</h1>
          <p>Our flagship NovaMesh engine automates zero-trust service networking at scale.</p>
        </main>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path or "/"
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
        if path == "/":
            return httpx.Response(200, text=homepage_html, headers={"content-type": "text/html"})
        if path in {"/about", "/about-mirror"}:
            return httpx.Response(200, text=about_html, headers={"content-type": "text/html"})
        if path == "/products":
            return httpx.Response(200, text=products_html, headers={"content-type": "text/html"})
        if path == "/broken-page":
            return httpx.Response(404, text="Not Found", headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not Found", headers={"content-type": "text/html"})

    create_resp = client.post(
        "/api/investigations",
        json={"company_name": "NovaCloud", "website_url": "https://novacloud.example.com"},
    )
    assert create_resp.status_code == 201
    inv_id = create_resp.json()["id"]
    assert create_resp.json()["status"] == "pending"

    _wire_mock_orchestrator(client, httpx.MockTransport(handler))

    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_resp = client.post(f"/api/investigations/{inv_id}/run")

    assert run_resp.status_code == 200
    run_data = run_resp.json()
    # Must transition PENDING -> RESEARCHING -> RESEARCH_COMPLETED (NOT completed)
    assert run_data["status"] == "research_completed"
    # Homepage + /about + /products = 3 (duplicate-about skipped by content hash; /private skipped by robots.txt; /broken-page 404 skipped)
    assert run_data["sources_retrieved"] == 3
    assert run_data["error_message"] is None

    # Verify detail endpoint reflects research_completed and keeps Phase 1 compatibility
    detail_resp = client.get(f"/api/investigations/{inv_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["status"] == "research_completed"
    assert detail_resp.json()["evidence_records"] == []
    assert detail_resp.json()["report"] is None

    # Verify /evidence returns all persisted sources with required metadata
    ev_resp = client.get(f"/api/investigations/{inv_id}/evidence")
    assert ev_resp.status_code == 200
    ev_data = ev_resp.json()
    assert ev_data["status"] == "research_completed"
    assert ev_data["total_sources"] == 3
    source_urls = [s["source_url"] for s in ev_data["sources"]]
    assert source_urls == [
        "https://novacloud.example.com",
        "https://novacloud.example.com/about",
        "https://novacloud.example.com/products",
    ]
    for src in ev_data["sources"]:
        assert src["page_title"]
        assert src["extracted_text"]
        assert src["retrieved_at"]
        assert src["retrieval_status"] == "retrieved"

    # Verify /events recorded lifecycle & research audit trail
    events_resp = client.get(f"/api/investigations/{inv_id}/events")
    assert events_resp.status_code == 200
    events_data = events_resp.json()
    event_types = [e["event_type"] for e in events_data["events"]]
    assert "investigation_created" in event_types
    assert "status_changed" in event_types
    assert "robots_checked" in event_types
    assert "page_retrieved" in event_types
    assert "page_skipped" in event_types
    assert "page_failed" in event_types
    assert "research_completed" in event_types


def test_redirect_to_ssrf_target_is_blocked_and_transitions_to_failed(
    client: TestClient,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        return httpx.Response(
            302,
            headers={"Location": "http://169.254.169.254/latest/meta-data/"},
        )

    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "RedirectCo", "website_url": "https://redirect.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(handler))

    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_resp = client.post(f"/api/investigations/{inv_id}/run")

    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["status"] == "failed"
    assert run_data["sources_retrieved"] == 0
    assert run_data["error_message"] is not None
    assert "blocked" in run_data["error_message"].lower()

    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    assert any(e["event_type"] == "research_failed" for e in events)


def test_timeout_and_inaccessible_website_fail_cleanly(client: TestClient) -> None:
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        raise httpx.ReadTimeout("Simulated timeout", request=request)

    inv_timeout = client.post(
        "/api/investigations",
        json={"company_name": "SlowCo", "website_url": "https://slow.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(timeout_handler))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        resp_timeout = client.post(f"/api/investigations/{inv_timeout}/run")

    assert resp_timeout.status_code == 200
    assert resp_timeout.json()["status"] == "failed"
    assert "timed out" in resp_timeout.json()["error_message"].lower()

    # Inaccessible 503 homepage
    def unavailable_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        return httpx.Response(503, text="Service Unavailable", headers={"content-type": "text/html"})

    inv_503 = client.post(
        "/api/investigations",
        json={"company_name": "DownCo", "website_url": "https://down.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(unavailable_handler))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        resp_503 = client.post(f"/api/investigations/{inv_503}/run")

    assert resp_503.status_code == 200
    assert resp_503.json()["status"] == "failed"
    assert "503" in resp_503.json()["error_message"]


@pytest.mark.anyio
async def test_fetcher_enforces_response_size_and_redirect_limit() -> None:
    large_body = "x" * 2048

    def size_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=large_body, headers={"content-type": "text/html"})

    fetcher = SafeWebFetcher(
        max_response_bytes=512,
        transport=httpx.MockTransport(size_handler),
    )
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        with pytest.raises(WebFetchError, match="maximum allowed"):
            await fetcher.fetch("https://large.example.com")

    def loop_handler(request: httpx.Request) -> httpx.Response:
        next_step = "/step2" if request.url.path == "/" else "/"
        return httpx.Response(302, headers={"Location": next_step})

    loop_fetcher = SafeWebFetcher(
        max_redirects=3,
        transport=httpx.MockTransport(loop_handler),
    )
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        with pytest.raises(WebFetchError, match="Redirect loop"):
            await loop_fetcher.fetch("https://loop.example.com")


def test_run_without_website_url_returns_400_and_nonexistent_returns_404(
    client: TestClient,
) -> None:
    inv_no_url = client.post(
        "/api/investigations",
        json={"company_name": "NoWebsite Inc"},
    ).json()["id"]

    run_resp = client.post(f"/api/investigations/{inv_no_url}/run")
    assert run_resp.status_code == 400
    assert run_resp.json()["error"]["code"] == "MISSING_WEBSITE_URL"

    missing_run = client.post("/api/investigations/does-not-exist/run")
    assert missing_run.status_code == 404
    assert missing_run.json()["error"]["code"] == "INVESTIGATION_NOT_FOUND"

    missing_events = client.get("/api/investigations/does-not-exist/events")
    assert missing_events.status_code == 404

    missing_evidence = client.get("/api/investigations/does-not-exist/evidence")
    assert missing_evidence.status_code == 404
