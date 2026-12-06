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


def test_http_403_and_429_failures_report_structured_error_codes_and_generate_no_report(
    client: TestClient,
) -> None:
    def handler_403(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        return httpx.Response(403, text="Forbidden by WAF", headers={"content-type": "text/html"})

    inv_403 = client.post(
        "/api/investigations",
        json={"company_name": "WafProtected Corp", "website_url": "https://waf.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(handler_403))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        exec_403 = client.post(f"/api/investigations/{inv_403}/execute")

    assert exec_403.status_code == 200
    data_403 = exec_403.json()
    assert data_403["status"] == "failed"
    assert data_403["error_code"] == "http_403_forbidden"
    assert "403" in data_403["error_message"]
    assert data_403["sources_retrieved"] == 0
    assert data_403["claims_verified"] == 0
    assert data_403["report_id"] is None

    # No report or fabricated claims may exist
    assert client.get(f"/api/investigations/{inv_403}/report").status_code == 404
    ev_403 = client.get(f"/api/investigations/{inv_403}/evidence").json()
    assert ev_403["total_sources"] == 0
    assert ev_403["total_evidence_records"] == 0

    # HTTP 429 Rate Limited
    def handler_429(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        return httpx.Response(429, text="Too Many Requests", headers={"content-type": "text/html"})

    inv_429 = client.post(
        "/api/investigations",
        json={"company_name": "Throttled Corp", "website_url": "https://rate.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(handler_429))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_429 = client.post(f"/api/investigations/{inv_429}/run")

    assert run_429.status_code == 200
    assert run_429.json()["status"] == "failed"
    assert run_429.json()["error_code"] == "http_429_rate_limited"
    assert "429" in run_429.json()["error_message"]


def test_partial_research_success_when_homepage_403_but_additional_urls_accessible(
    client: TestClient,
) -> None:
    about_html = """
    <html>
      <head><title>About EnterpriseCo</title></head>
      <body>
        <main>
          <h1>About EnterpriseCo</h1>
          <p>EnterpriseCo provides global cloud consulting and software engineering services.</p>
        </main>
      </body>
    </html>
    """
    investors_html = """
    <html>
      <head><title>EnterpriseCo Investor Relations</title></head>
      <body>
        <main>
          <h1>Investor Overview</h1>
          <p>EnterpriseCo is publicly traded and serves clients in over 40 countries.</p>
        </main>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path or "/"
        if path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        if host == "www.enterprise.example.com" and path == "/":
            return httpx.Response(403, text="Access Denied", headers={"content-type": "text/html"})
        if host == "www.enterprise.example.com" and path == "/about":
            return httpx.Response(200, text=about_html, headers={"content-type": "text/html"})
        if host == "investors.enterprise.example.com":
            return httpx.Response(200, text=investors_html, headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not Found")

    create_resp = client.post(
        "/api/investigations",
        json={
            "company_name": "EnterpriseCo",
            "website_url": "https://www.enterprise.example.com",
            "additional_urls": [
                "https://www.enterprise.example.com/about",
                "https://investors.enterprise.example.com/overview",
            ],
        },
    )
    assert create_resp.status_code == 201
    inv_id = create_resp.json()["id"]
    assert len(create_resp.json()["additional_urls"]) == 2

    _wire_mock_orchestrator(client, httpx.MockTransport(handler))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_resp = client.post(f"/api/investigations/{inv_id}/run")

    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["status"] == "research_completed"
    assert run_data["sources_retrieved"] == 2
    assert run_data["error_code"] == "http_403_forbidden"
    assert "403" in run_data["error_message"]

    evidence = client.get(f"/api/investigations/{inv_id}/evidence").json()
    assert evidence["total_sources"] == 2
    urls = [s["source_url"] for s in evidence["sources"]]
    assert "https://www.enterprise.example.com/about" in urls
    assert "https://investors.enterprise.example.com/overview" in urls

    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    assert any(
        e["event_type"] == "page_failed" and "http_403_forbidden" in e["message"]
        for e in events
    )
    assert any(e["event_type"] == "research_completed" for e in events)


def test_complete_research_failure_and_partial_source_retention(
    client: TestClient,
) -> None:
    # Complete failure across homepage + all additional URLs
    def all_fail_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        if request.url.path == "/missing":
            return httpx.Response(404, text="Not Found", headers={"content-type": "text/html"})
        return httpx.Response(403, text="Forbidden", headers={"content-type": "text/html"})

    inv_fail = client.post(
        "/api/investigations",
        json={
            "company_name": "BlockedEverywhere",
            "website_url": "https://blocked.example.com",
            "additional_urls": ["https://blocked.example.com/missing"],
        },
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(all_fail_handler))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        fail_resp = client.post(f"/api/investigations/{inv_fail}/run")

    assert fail_resp.status_code == 200
    assert fail_resp.json()["status"] == "failed"
    assert fail_resp.json()["sources_retrieved"] == 0
    assert fail_resp.json()["error_code"] == "http_403_forbidden"

    # Partial source retention if ResearchAgentError carries partial_sources
    from datetime import datetime, timezone
    from app.agents.research_agent import ResearchAgentError, RetrievedSourceData

    inv_partial = client.post(
        "/api/investigations",
        json={"company_name": "PartialCo", "website_url": "https://partial.example.com"},
    ).json()["id"]

    partial_src = RetrievedSourceData(
        source_url="https://partial.example.com/about",
        canonical_url="https://partial.example.com/about",
        page_title="About PartialCo",
        meta_description=None,
        headings=["About"],
        extracted_text="PartialCo collected text before interruption.",
        extracted_facts=[],
        content_hash="partial-hash-1",
        http_status=200,
        retrieval_status="retrieved",
        retrieved_at=datetime.now(timezone.utc),
    )

    with patch(
        "app.agents.orchestrator.ResearchAgent.run",
        side_effect=ResearchAgentError(
            "Subsequent page failed with HTTP 429.",
            error_code="http_429_rate_limited",
            partial_sources=[partial_src],
        ),
    ):
        partial_resp = client.post(f"/api/investigations/{inv_partial}/run")

    assert partial_resp.status_code == 200
    assert partial_resp.json()["status"] == "failed"
    assert partial_resp.json()["error_code"] == "http_429_rate_limited"
    assert partial_resp.json()["sources_retrieved"] == 1
    retained = client.get(f"/api/investigations/{inv_partial}/evidence").json()
    assert retained["total_sources"] == 1
    assert retained["sources"][0]["source_url"] == "https://partial.example.com/about"


def test_structured_error_categories_for_dns_and_robots(client: TestClient) -> None:
    # 1. DNS failure classification
    inv_dns = client.post(
        "/api/investigations",
        json={"company_name": "MissingDnsCo", "website_url": "https://nonexistent.invalid.example"},
    ).json()["id"]

    with patch(
        "app.core.url_security.socket.getaddrinfo",
        side_effect=socket.gaierror("Name or service not known"),
    ):
        dns_resp = client.post(f"/api/investigations/{inv_dns}/run")

    assert dns_resp.status_code == 200
    assert dns_resp.json()["status"] == "failed"
    assert dns_resp.json()["error_code"] == "dns_failure"

    # 2. Robots.txt disallow classification
    def robots_disallow_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
        return httpx.Response(200, text="<html></html>")

    inv_robots = client.post(
        "/api/investigations",
        json={"company_name": "RobotsStrictCo", "website_url": "https://strict.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(client, httpx.MockTransport(robots_disallow_handler))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        robots_resp = client.post(f"/api/investigations/{inv_robots}/run")

    assert robots_resp.status_code == 200
    assert robots_resp.json()["status"] == "failed"
    assert robots_resp.json()["error_code"] == "robots_disallowed"

    # 3. SSRF in additional_urls rejected at creation time
    ssrf_create = client.post(
        "/api/investigations",
        json={
            "company_name": "SsrfExtraCo",
            "website_url": "https://valid.example.com",
            "additional_urls": ["http://169.254.169.254/latest/meta-data/"],
        },
    )
    assert ssrf_create.status_code == 422
    assert ssrf_create.json()["error"]["code"] == "VALIDATION_ERROR"


def test_additional_urls_persisted_and_one_failed_does_not_block_remaining(
    client: TestClient,
) -> None:
    sec_html = """
    <html>
      <head><title>Infosys Form 20-F Filing</title></head>
      <body>
        <main>
          <h1>Infosys Limited Form 20-F</h1>
          <p>Infosys Limited provides digital services and consulting worldwide.</p>
        </main>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        path = request.url.path or "/"
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if host == "www.infosys.example.com":
            return httpx.Response(403, text="Forbidden", headers={"content-type": "text/html"})
        if host == "www.sec.example.gov":
            return httpx.Response(200, text=sec_html, headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not Found")

    payload = {
        "company_name": "Infosys",
        "website_url": "https://www.infosys.example.com/",
        "additional_urls": [
            "https://www.infosys.example.com/investors/",
            "https://www.infosys.example.com/newsroom.html",
            "https://www.sec.example.gov/Archives/edgar/data/1067491/infy-20260331.htm",
        ],
    }
    create_resp = client.post("/api/investigations", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    inv_id = created["id"]
    assert len(created["additional_urls"]) == 3

    # Verify persisted via GET /api/investigations/{id}
    detail = client.get(f"/api/investigations/{inv_id}").json()
    assert detail["additional_urls"] == [
        "https://www.infosys.example.com/investors",
        "https://www.infosys.example.com/newsroom.html",
        "https://www.sec.example.gov/Archives/edgar/data/1067491/infy-20260331.htm",
    ]

    _wire_mock_orchestrator(client, httpx.MockTransport(handler))
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_resp = client.post(f"/api/investigations/{inv_id}/run")

    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["status"] == "research_completed"
    assert run_data["sources_retrieved"] == 1

    # Verify structured diagnostics emitted for homepage AND all 3 additional URLs
    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    attempt_events = [
        e for e in events if e["event_type"] in {"page_failed", "page_retrieved"}
    ]
    attempted_urls = [e["details"].get("url") for e in attempt_events]
    assert "https://www.infosys.example.com" in attempted_urls
    assert "https://www.infosys.example.com/investors" in attempted_urls
    assert "https://www.infosys.example.com/newsroom.html" in attempted_urls
    assert (
        "https://www.sec.example.gov/Archives/edgar/data/1067491/infy-20260331.htm"
        in attempted_urls
    )

    for ev in attempt_events:
        d = ev["details"]
        assert "validation" in d
        assert "robots_txt" in d
        assert "fetch_attempted" in d
        assert "http_status" in d
        assert "error_code" in d


def test_large_html_under_8mib_succeeds_and_oversized_html_truncates_or_rejects(
    client: TestClient,
) -> None:
    # 1. Default 8 MiB limit retrieves a 3 MiB HTML document cleanly without truncation
    default_settings = Settings(_env_file=None)
    assert default_settings.research_max_response_bytes == 8_388_608

    large_body = (
        "<html><head><title>Large Filing</title></head><body><main><p>"
        + ("Infosys consulting revenue grew steadily. " * 75_000)  # ~3.1 MB
        + "</p></main></body></html>"
    )
    assert len(large_body.encode("utf-8")) > 2_097_152

    inv_large = client.post(
        "/api/investigations",
        json={"company_name": "LargeHtmlCo", "website_url": "https://large.example.com"},
    ).json()["id"]

    def large_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, text=large_body, headers={"content-type": "text/html"})

    _wire_mock_orchestrator(
        client,
        httpx.MockTransport(large_handler),
        settings=_make_settings(
            research_max_response_bytes=8_388_608,
            research_truncate_oversized_html=True,
        ),
    )
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        resp_large = client.post(f"/api/investigations/{inv_large}/run")

    assert resp_large.status_code == 200
    assert resp_large.json()["status"] == "research_completed"
    ev_large = client.get(f"/api/investigations/{inv_large}/evidence").json()
    assert ev_large["sources"][0]["is_truncated"] is False
    assert ev_large["sources"][0]["retrieval_status"] == "retrieved"

    # 2. Exceeding max_response_bytes with truncation enabled stores bounded truncated prefix
    inv_trunc = client.post(
        "/api/investigations",
        json={"company_name": "TruncatedCo", "website_url": "https://trunc.example.com"},
    ).json()["id"]

    oversized_html = (
        "<html><head><title>SEC 20-F Filing</title></head><body><main><p>"
        + ("Annual report financial statement section. " * 200)
        + "</p></main></body></html>"
    )

    def trunc_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        return httpx.Response(200, text=oversized_html, headers={"content-type": "text/html"})

    _wire_mock_orchestrator(
        client,
        httpx.MockTransport(trunc_handler),
        settings=_make_settings(
            research_max_response_bytes=1024,
            research_truncate_oversized_html=True,
        ),
    )
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        resp_trunc = client.post(f"/api/investigations/{inv_trunc}/run")

    assert resp_trunc.status_code == 200
    assert resp_trunc.json()["status"] == "research_completed"
    ev_trunc = client.get(f"/api/investigations/{inv_trunc}/evidence").json()
    src_trunc = ev_trunc["sources"][0]
    assert src_trunc["is_truncated"] is True
    assert src_trunc["retrieval_status"] == "truncated"
    assert src_trunc["bytes_retrieved"] <= 1024

    # 3. Exceeding max_response_bytes with truncation disabled fails with response_too_large
    inv_reject = client.post(
        "/api/investigations",
        json={"company_name": "RejectLargeCo", "website_url": "https://reject.example.com"},
    ).json()["id"]

    _wire_mock_orchestrator(
        client,
        httpx.MockTransport(trunc_handler),
        settings=_make_settings(
            research_max_response_bytes=1024,
            research_truncate_oversized_html=False,
        ),
    )
    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        resp_reject = client.post(f"/api/investigations/{inv_reject}/run")

    assert resp_reject.status_code == 200
    assert resp_reject.json()["status"] == "failed"
    assert resp_reject.json()["error_code"] == "response_too_large"
