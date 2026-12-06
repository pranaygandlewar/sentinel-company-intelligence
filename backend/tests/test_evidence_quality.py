"""Phase 2G regression tests for Inline XBRL stripping, table extraction, and semantic verification."""

import json
import socket
from unittest.mock import patch
from fastapi.testclient import TestClient
import httpx

from app.agents.orchestrator import InvestigationOrchestrator
from app.api.routes.investigations import get_orchestrator
from app.core.config import Settings
from app.services.html_extractor import extract_html_content


def _public_dns_addrinfo(host: str, port: int, **_: object):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def test_html_extractor_strips_hidden_ixbrl_metadata_and_preserves_tables() -> None:
    sec_html = """
    <html xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" xmlns:xbrli="http://www.xbrl.org/2003/instance">
      <head><title>Infosys Limited — Form 20-F</title></head>
      <body>
        <div style="display: none;">
          <ix:header>
            <ix:hidden>
              <ix:nonNumeric name="infy:Subsidiaries">infy:EdgeVerveSystemsLimitedEdgeVerveMember</ix:nonNumeric>
              <ix:nonNumeric name="infy:Subsidiaries">infy:InfosysBPMLimitedMember</ix:nonNumeric>
            </ix:hidden>
            <ix:resources>
              <xbrli:context id="c_2026"><xbrli:entity>0001067491</xbrli:entity></xbrli:context>
            </ix:resources>
          </ix:header>
        </div>
        <main>
          <p>ifrs-full:CustomerrelatedIntangibleAssetsMember, infy:GratuityMember</p>
          <h1>Subsidiaries of Infosys Limited</h1>
          <table>
            <thead>
              <tr>
                <th>Name of the subsidiary</th>
                <th>Country of incorporation</th>
                <th>Ownership</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>EdgeVerve Systems Limited</td>
                <td>India</td>
                <td>100%</td>
              </tr>
              <tr>
                <td>Infosys BPM Limited</td>
                <td>India</td>
                <td>100%</td>
              </tr>
            </tbody>
          </table>
          <h2>Section 2.21 Segment Reporting</h2>
          <p>The Company manages operations across business segments including Financial Services, Retail, Communication, Energy, Manufacturing, Hi-Tech, and Life Sciences.</p>
        </main>
      </body>
    </html>
    """

    extracted = extract_html_content(
        sec_html,
        "https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
    )

    assert "infy:EdgeVerveSystemsLimitedEdgeVerveMember" not in extracted.extracted_text
    assert "infy:InfosysBPMLimitedMember" not in extracted.extracted_text
    assert "ifrs-full:CustomerrelatedIntangibleAssetsMember" not in extracted.extracted_text
    assert "0001067491" not in extracted.extracted_text

    assert (
        "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%"
        in extracted.extracted_text
    )
    assert (
        "Name of the subsidiary: Infosys BPM Limited | Country of incorporation: India | Ownership: 100%"
        in extracted.extracted_text
    )
    assert "Financial Services, Retail, Communication" in extracted.extracted_text


def test_html_extractor_formats_key_value_and_styled_header_tables() -> None:
    html = """
    <html>
      <head><title>Corporate Profile</title></head>
      <body>
        <main>
          <h1>Corporate Summary</h1>
          <table>
            <tr><th>Headquarters</th><td>Bengaluru, India</td></tr>
            <tr><th>Stock Exchange</th><td>NYSE and NSE</td></tr>
          </table>
          <table>
            <tr>
              <td>Segment Name</td>
              <td>Focus Area</td>
            </tr>
            <tr>
              <td>Financial Services</td>
              <td>Banking and capital markets</td>
            </tr>
          </table>
        </main>
      </body>
    </html>
    """

    extracted = extract_html_content(html, "https://example.com/profile")
    assert "Headquarters: Bengaluru, India" in extracted.extracted_text
    assert "Stock Exchange: NYSE and NSE" in extracted.extracted_text
    assert "Segment Name: Financial Services | Focus Area: Banking and capital markets" in extracted.extracted_text


def test_end_to_end_sec_filing_research_to_verification_enforces_semantic_quality(
    client: TestClient,
) -> None:
    filing_url = "https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm"
    sec_html = """
    <html>
      <head><title>Infosys Limited 20-F</title></head>
      <body>
        <div style="display:none">
          <ix:header><ix:hidden>infy:EdgeVerveSystemsLimitedEdgeVerveMember</ix:hidden></ix:header>
        </div>
        <main>
          <h1>Subsidiaries of Infosys Limited</h1>
          <table>
            <thead>
              <tr>
                <th>Name of the subsidiary</th>
                <th>Country of incorporation</th>
                <th>Ownership</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>EdgeVerve Systems Limited</td>
                <td>India</td>
                <td>100%</td>
              </tr>
              <tr>
                <td>Infosys BPM Limited</td>
                <td>India</td>
                <td>100%</td>
              </tr>
            </tbody>
          </table>
          <h2>Section 2.21 Segment Reporting</h2>
          <p>Infosys provides segment disclosures covering Financial Services, Retail, Communication, Manufacturing, and Life Sciences.</p>
        </main>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        if str(request.url) == filing_url:
            return httpx.Response(200, text=sec_html, headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not Found")

    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "Infosys Limited", "website_url": filing_url},
    ).json()["id"]

    cfg = Settings(
        _env_file=None,
        gemini_api_key="mocked-test-key",
        gemini_model="gemini-3.5-flash-lite",
        research_max_pages=2,
        research_timeout_seconds=5.0,
        verification_timeout_seconds=15.0,
    )
    client.app.dependency_overrides[get_orchestrator] = lambda: InvestigationOrchestrator(
        settings=cfg,
        transport=httpx.MockTransport(handler),
    )

    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_resp = client.post(f"/api/investigations/{inv_id}/run")

    assert run_resp.status_code == 200
    assert run_resp.json()["status"] == "research_completed"

    ev_before_verify = client.get(f"/api/investigations/{inv_id}/evidence").json()
    src_id = ev_before_verify["sources"][0]["id"]
    assert "infy:EdgeVerveSystemsLimitedEdgeVerveMember" not in ev_before_verify["sources"][0]["extracted_text"]

    captured_source_texts: list[str] = []

    def mocked_extract(settings: Settings, *, company_name: str, website_url: str | None, sources: list[dict]) -> str:
        captured_source_texts.append(sources[0]["extracted_text"])
        return json.dumps(
            {
                "claims": [
                    {
                        "claim_text": "EdgeVerve Systems Limited is a wholly owned subsidiary of Infosys Limited.",
                        "category": "company_identity",
                        "verdict": "SUPPORTED",
                        "supporting_evidence": [
                            {
                                "source_id": src_id,
                                "excerpt": "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%",
                            }
                        ],
                        "contradicting_evidence": [],
                        "confidence_score": 0.90,
                    },
                    {
                        "claim_text": "Infosys provides segment disclosures covering Financial Services and Retail.",
                        "category": "business_activities",
                        "verdict": "SUPPORTED",
                        "supporting_evidence": [
                            {
                                "source_id": src_id,
                                "excerpt": "Infosys provides segment disclosures covering Financial Services, Retail, Communication, Manufacturing, and Life Sciences.",
                            }
                        ],
                        "contradicting_evidence": [],
                        "confidence_score": 0.88,
                    },
                    {
                        "claim_text": "Infosys operates with segments and entities such as EdgeVerve Systems Limited and Infosys BPM Limited.",
                        "category": "business_activities",
                        "verdict": "SUPPORTED",
                        "supporting_evidence": [
                            {
                                "source_id": src_id,
                                "excerpt": "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%",
                            }
                        ],
                        "contradicting_evidence": [],
                        "confidence_score": 0.85,
                    },
                ]
            }
        )

    with patch(
        "app.agents.verification_agent.GeminiService.extract_structured_claims",
        side_effect=mocked_extract,
    ):
        verify_resp = client.post(f"/api/investigations/{inv_id}/verify")

    assert verify_resp.status_code == 200
    v_data = verify_resp.json()
    assert v_data["status"] == "verified"
    assert v_data["supported_count"] == 2
    assert v_data["unverified_count"] == 1
    assert captured_source_texts

    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    assert any(e["event_type"] == "evidence_sanitized" for e in events)
