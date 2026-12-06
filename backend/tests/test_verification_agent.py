"""Mocked unit and integration tests for VerificationAgent and semantic EvidenceValidator."""

import json
import socket
from unittest.mock import patch
from fastapi.testclient import TestClient
import httpx
import pytest

from app.agents.orchestrator import InvestigationOrchestrator
from app.api.routes.investigations import get_orchestrator
from app.core.config import Settings
from app.models.investigation import EvidenceVerdict, ResearchSource
from app.schemas.ai import AIConnectivityStatus
from app.services.evidence_validator import (
    EvidenceValidationError,
    validate_gemini_claims_output,
)
from app.services.gemini_service import GeminiServiceError


def _public_dns_addrinfo(host: str, port: int, **_: object):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        gemini_api_key="mocked-test-key",
        gemini_model="gemini-3.5-flash-lite",
        verification_timeout_seconds=15.0,
        research_max_pages=5,
        research_timeout_seconds=5.0,
    )


def _create_and_run_research(client: TestClient) -> tuple[str, list[dict]]:
    homepage_html = """
    <html>
      <head><title>Helios Robotics — Overview</title></head>
      <body>
        <nav><a href="/about">About</a></nav>
        <main>
          <h1>Helios Robotics</h1>
          <p>Helios Robotics builds autonomous warehouse inspection drones in Austin, Texas.</p>
          <p>Founded in 2020, Helios Robotics is led by CEO Maya Lin.</p>
        </main>
      </body>
    </html>
    """
    about_html = """
    <html>
      <head><title>About Helios Robotics</title></head>
      <body>
        <main>
          <h1>Company Background</h1>
          <p>Helios Robotics operates engineering hubs in Austin, Texas and Zurich.</p>
          <p>Founded in 2018 according to legacy corporate filings, Helios Robotics deploys AI vision systems.</p>
        </main>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path or "/"
        if path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        if path == "/":
            return httpx.Response(200, text=homepage_html, headers={"content-type": "text/html"})
        if path == "/about":
            return httpx.Response(200, text=about_html, headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not Found")

    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "Helios Robotics", "website_url": "https://helios.example.com"},
    ).json()["id"]

    cfg = _make_settings()
    client.app.dependency_overrides[get_orchestrator] = lambda: InvestigationOrchestrator(
        settings=cfg,
        transport=httpx.MockTransport(handler),
    )

    with patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo):
        run_resp = client.post(f"/api/investigations/{inv_id}/run")

    assert run_resp.status_code == 200
    assert run_resp.json()["status"] == "research_completed"

    sources = client.get(f"/api/investigations/{inv_id}/evidence").json()["sources"]
    assert len(sources) == 2
    return inv_id, sources


def _make_sample_sources() -> list[ResearchSource]:
    return [
        ResearchSource(
            id="src-1",
            investigation_id="inv-1",
            source_url="https://helios.example.com",
            canonical_url="https://helios.example.com",
            page_title="Helios Robotics — Overview",
            meta_description="Warehouse drone software.",
            headings_json='["Helios Robotics"]',
            extracted_text=(
                "Helios Robotics builds autonomous warehouse inspection drones in Austin, Texas. "
                "Founded in 2020, Helios Robotics is led by CEO Maya Lin."
            ),
            extracted_facts_json="[]",
            content_hash="hash-1",
            http_status=200,
            retrieval_status="retrieved",
        ),
        ResearchSource(
            id="src-2",
            investigation_id="inv-1",
            source_url="https://helios.example.com/about",
            canonical_url="https://helios.example.com/about",
            page_title="About Helios Robotics",
            meta_description=None,
            headings_json='["Company Background"]',
            extracted_text=(
                "Helios Robotics operates engineering hubs in Austin, Texas and Zurich. "
                "Founded in 2018 according to legacy corporate filings, Helios Robotics deploys AI vision systems."
            ),
            extracted_facts_json="[]",
            content_hash="hash-2",
            http_status=200,
            retrieval_status="retrieved",
        ),
    ]


def test_validator_supported_contradicted_unverified_and_conflicting_sources() -> None:
    sources = _make_sample_sources()
    payload = {
        "claims": [
            {
                "claim_text": "Helios Robotics operates in Austin, Texas.",
                "category": "locations",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-1",
                        "excerpt": "Helios Robotics builds autonomous warehouse inspection drones in Austin, Texas.",
                    },
                    {
                        "source_id": "src-2",
                        "excerpt": "Helios Robotics operates engineering hubs in Austin, Texas and Zurich.",
                    },
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.92,
            },
            {
                "claim_text": "Helios Robotics was founded in 2020.",
                "category": "milestones",
                "verdict": "CONTRADICTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-1",
                        "excerpt": "Founded in 2020, Helios Robotics is led by CEO Maya Lin.",
                    }
                ],
                "contradicting_evidence": [
                    {
                        "source_id": "src-2",
                        "excerpt": "Founded in 2018 according to legacy corporate filings, Helios Robotics deploys AI vision systems.",
                    }
                ],
                "confidence_score": 0.85,
            },
            {
                "claim_text": "Helios Robotics raised $50M in Series B funding.",
                "category": "milestones",
                "verdict": "SUPPORTED",
                "supporting_evidence": [],
                "contradicting_evidence": [],
                "confidence_score": 0.95,
            },
        ]
    }

    report = validate_gemini_claims_output(json.dumps(payload), sources)
    assert len(report.claims) == 3

    supported_claim = report.claims[0]
    assert supported_claim.verdict == EvidenceVerdict.SUPPORTED
    assert len(supported_claim.supporting_evidence) == 2
    assert supported_claim.confidence_score == 0.92

    conflicting_claim = report.claims[1]
    assert conflicting_claim.verdict == EvidenceVerdict.CONTRADICTED
    assert len(conflicting_claim.supporting_evidence) == 1
    assert len(conflicting_claim.contradicting_evidence) == 1
    assert conflicting_claim.confidence_score <= 0.70

    missing_ev_claim = report.claims[2]
    assert missing_ev_claim.verdict == EvidenceVerdict.UNVERIFIED
    assert missing_ev_claim.confidence_score <= 0.20


def test_validator_rejects_nonexistent_source_ids_and_fabricated_excerpts() -> None:
    sources = _make_sample_sources()
    payload = {
        "claims": [
            {
                "claim_text": "Helios Robotics is led by CEO Maya Lin.",
                "category": "leadership",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "nonexistent-source-999",
                        "excerpt": "Founded in 2020, Helios Robotics is led by CEO Maya Lin.",
                    },
                    {
                        "source_id": "src-1",
                        "excerpt": "Completely fabricated quote that does not appear in source text.",
                    },
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.91,
            }
        ]
    }

    report = validate_gemini_claims_output(json.dumps(payload), sources)
    assert report.rejected_references == 2
    assert len(report.claims) == 1
    claim = report.claims[0]
    assert claim.verdict == EvidenceVerdict.UNVERIFIED
    assert claim.supporting_evidence == []
    assert claim.confidence_score <= 0.20


def test_validator_rejects_raw_xbrl_identifiers_and_isolated_fragments() -> None:
    sec_source = ResearchSource(
        id="src-sec",
        investigation_id="inv-sec",
        source_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
        canonical_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
        page_title="Infosys Limited — Form 20-F",
        meta_description=None,
        headings_json='["20-F"]',
        extracted_text=(
            "infy:EdgeVerveSystemsLimitedEdgeVerveMember "
            "infy:InfosysBPMLimitedMember "
            "EdgeVerve Systems Limited "
            "2026 "
            "EdgeVerveSystemsLimitedEdgeVerveMember"
        ),
        extracted_facts_json="[]",
        content_hash="hash-sec",
        http_status=200,
        retrieval_status="retrieved",
    )

    payload = {
        "claims": [
            {
                "claim_text": "Infosys operates with segments and entities such as EdgeVerve Systems Limited and Infosys BPM Limited.",
                "category": "business_activities",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-sec",
                        "excerpt": "infy:EdgeVerveSystemsLimitedEdgeVerveMember",
                    },
                    {
                        "source_id": "src-sec",
                        "excerpt": "infy:InfosysBPMLimitedMember",
                    },
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.85,
            },
            {
                "claim_text": "EdgeVerve Systems Limited is a wholly owned subsidiary of Infosys Limited.",
                "category": "company_identity",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-sec",
                        "excerpt": "EdgeVerve Systems Limited",
                    },
                    {
                        "source_id": "src-sec",
                        "excerpt": "EdgeVerveSystemsLimitedEdgeVerveMember",
                    },
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.85,
            },
        ]
    }

    report = validate_gemini_claims_output(json.dumps(payload), [sec_source])
    assert report.rejected_references == 4
    assert len(report.claims) == 2
    for claim in report.claims:
        assert claim.verdict == EvidenceVerdict.UNVERIFIED
        assert claim.supporting_evidence == []
        assert claim.confidence_score <= 0.20
    assert any("xbrl" in note.lower() for note in report.notes)


def test_validator_accepts_subsidiary_ownership_table_and_segment_reporting() -> None:
    sec_source = ResearchSource(
        id="src-sec-clean",
        investigation_id="inv-sec-clean",
        source_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
        canonical_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
        page_title="Infosys Limited — Form 20-F",
        meta_description=None,
        headings_json='["Subsidiaries of Infosys Limited", "Section 2.21 Segment Reporting"]',
        extracted_text=(
            "Subsidiaries of Infosys Limited\n"
            "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%\n"
            "Name of the subsidiary: Infosys BPM Limited | Country of incorporation: India | Ownership: 100%\n"
            "Section 2.21 Segment Reporting\n"
            "The Company has seven reportable business segments: Financial Services, Retail, Communication, "
            "Energy, Utilities, Resources and Services, Manufacturing, Hi-Tech, and Life Sciences."
        ),
        extracted_facts_json="[]",
        content_hash="hash-sec-clean",
        http_status=200,
        retrieval_status="retrieved",
    )

    payload = {
        "claims": [
            {
                "claim_text": "EdgeVerve Systems Limited is a wholly owned subsidiary of Infosys Limited.",
                "category": "company_identity",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-sec-clean",
                        "excerpt": "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%",
                    }
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.92,
            },
            {
                "claim_text": "Infosys reports operating business segments including Financial Services and Retail.",
                "category": "business_activities",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-sec-clean",
                        "excerpt": (
                            "The Company has seven reportable business segments: Financial Services, Retail, "
                            "Communication, Energy, Utilities, Resources and Services, Manufacturing, Hi-Tech, and Life Sciences."
                        ),
                    }
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.90,
            },
        ]
    }

    report = validate_gemini_claims_output(json.dumps(payload), [sec_source])
    assert report.rejected_references == 0
    assert report.downgraded_claims == 0
    assert len(report.claims) == 2
    assert report.claims[0].verdict == EvidenceVerdict.SUPPORTED
    assert report.claims[0].confidence_score == 0.85  # single-source cap preserved
    assert report.claims[1].verdict == EvidenceVerdict.SUPPORTED
    assert report.claims[1].confidence_score == 0.85


def test_validator_downgrades_partially_supported_compound_claims() -> None:
    sources = _make_sample_sources()
    sec_source = ResearchSource(
        id="src-sub-only",
        investigation_id="inv-1",
        source_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
        canonical_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
        page_title="Infosys Limited — Form 20-F",
        meta_description=None,
        headings_json='["Subsidiaries"]',
        extracted_text=(
            "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%\n"
            "Name of the subsidiary: Infosys BPM Limited | Country of incorporation: India | Ownership: 100%"
        ),
        extracted_facts_json="[]",
        content_hash="hash-sub-only",
        http_status=200,
        retrieval_status="retrieved",
    )

    payload = {
        "claims": [
            {
                "claim_text": "Infosys operates with segments and entities such as EdgeVerve Systems Limited and Infosys BPM Limited.",
                "category": "business_activities",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-sub-only",
                        "excerpt": "Name of the subsidiary: EdgeVerve Systems Limited | Country of incorporation: India | Ownership: 100%",
                    }
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.85,
            },
            {
                "claim_text": "Helios Robotics operates engineering hubs in Austin and Zurich.",
                "category": "locations",
                "verdict": "SUPPORTED",
                "supporting_evidence": [
                    {
                        "source_id": "src-1",
                        "excerpt": "Helios Robotics builds autonomous warehouse inspection drones in Austin, Texas.",
                    }
                ],
                "contradicting_evidence": [],
                "confidence_score": 0.88,
            },
        ]
    }

    report = validate_gemini_claims_output(json.dumps(payload), [*sources, sec_source])
    assert report.downgraded_claims == 2
    assert len(report.claims) == 2

    compound_infosys = report.claims[0]
    assert compound_infosys.verdict == EvidenceVerdict.UNVERIFIED
    assert compound_infosys.confidence_score <= 0.35

    compound_helios = report.claims[1]
    assert compound_helios.verdict == EvidenceVerdict.UNVERIFIED
    assert compound_helios.confidence_score <= 0.35


def test_validator_handles_invalid_json_and_confidence_bounds() -> None:
    sources = _make_sample_sources()

    with pytest.raises(EvidenceValidationError):
        validate_gemini_claims_output("not valid json {{{", sources)

    with pytest.raises(EvidenceValidationError):
        validate_gemini_claims_output('{"wrong_key": []}', sources)

    bad_confidence_payload = {
        "claims": [
            {
                "claim_text": "Out of bounds confidence claim.",
                "category": "company_identity",
                "verdict": "SUPPORTED",
                "supporting_evidence": [],
                "contradicting_evidence": [],
                "confidence_score": 1.75,
            },
            {
                "claim_text": "Negative confidence claim.",
                "category": "company_identity",
                "verdict": "UNVERIFIED",
                "supporting_evidence": [],
                "contradicting_evidence": [],
                "confidence_score": -0.3,
            },
        ]
    }
    with pytest.raises(EvidenceValidationError):
        validate_gemini_claims_output(json.dumps(bad_confidence_payload), sources)


def test_end_to_end_verification_persistence_and_state_transitions(
    client: TestClient,
) -> None:
    inv_id, sources = _create_and_run_research(client)
    src_home = sources[0]["id"]
    src_about = sources[1]["id"]

    mocked_gemini_json = json.dumps(
        {
            "claims": [
                {
                    "claim_text": "Helios Robotics builds autonomous warehouse inspection drones.",
                    "category": "products_services",
                    "verdict": "SUPPORTED",
                    "supporting_evidence": [
                        {
                            "source_id": src_home,
                            "excerpt": "Helios Robotics builds autonomous warehouse inspection drones in Austin, Texas.",
                        }
                    ],
                    "contradicting_evidence": [],
                    "confidence_score": 0.96,
                },
                {
                    "claim_text": "Helios Robotics was founded in 2020.",
                    "category": "milestones",
                    "verdict": "CONTRADICTED",
                    "supporting_evidence": [
                        {
                            "source_id": src_home,
                            "excerpt": "Founded in 2020, Helios Robotics is led by CEO Maya Lin.",
                        }
                    ],
                    "contradicting_evidence": [
                        {
                            "source_id": src_about,
                            "excerpt": "Founded in 2018 according to legacy corporate filings, Helios Robotics deploys AI vision systems.",
                        }
                    ],
                    "confidence_score": 0.80,
                },
                {
                    "claim_text": "Helios Robotics has 400 employees.",
                    "category": "company_identity",
                    "verdict": "SUPPORTED",
                    "supporting_evidence": [
                        {
                            "source_id": "fake-id",
                            "excerpt": "400 employees worldwide.",
                        }
                    ],
                    "contradicting_evidence": [],
                    "confidence_score": 0.88,
                },
            ]
        }
    )

    with patch(
        "app.agents.verification_agent.GeminiService.extract_structured_claims",
        return_value=mocked_gemini_json,
    ):
        verify_resp = client.post(f"/api/investigations/{inv_id}/verify")

    assert verify_resp.status_code == 200
    v_data = verify_resp.json()
    assert v_data["status"] == "verified"
    assert v_data["claims_verified"] == 3
    assert v_data["supported_count"] == 1
    assert v_data["contradicted_count"] == 1
    assert v_data["unverified_count"] == 1
    assert v_data["error_message"] is None

    ev_resp = client.get(f"/api/investigations/{inv_id}/evidence")
    assert ev_resp.status_code == 200
    ev_data = ev_resp.json()
    assert ev_data["status"] == "verified"
    assert ev_data["total_evidence_records"] == 3
    records = ev_data["evidence_records"]

    supported = next(r for r in records if r["verdict"] == "Supported")
    assert supported["category"] == "products_services"
    assert supported["source_url"] == "https://helios.example.com"
    assert supported["confidence_score"] <= 0.85
    assert len(supported["supporting_evidence"]) == 1
    assert supported["verified_at"] is not None

    contradicted = next(r for r in records if r["verdict"] == "Contradicted")
    assert len(contradicted["supporting_evidence"]) == 1
    assert len(contradicted["contradicting_evidence"]) == 1

    unverified = next(r for r in records if r["verdict"] == "Unverified")
    assert unverified["supporting_evidence"] == []
    assert unverified["confidence_score"] <= 0.20

    detail_resp = client.get(f"/api/investigations/{inv_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["status"] == "verified"
    assert len(detail_resp.json()["evidence_records"]) == 3

    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    event_types = [e["event_type"] for e in events]
    assert "status_changed" in event_types
    assert "verification_started" in event_types
    assert "evidence_sanitized" in event_types
    assert "claims_verified" in event_types
    assert "verification_completed" in event_types


def test_verification_failure_transitions_to_failed_and_never_marks_verified(
    client: TestClient,
) -> None:
    inv_id, _ = _create_and_run_research(client)

    with patch(
        "app.agents.verification_agent.GeminiService.extract_structured_claims",
        return_value="invalid-non-json-response",
    ):
        resp_bad_json = client.post(f"/api/investigations/{inv_id}/verify")

    assert resp_bad_json.status_code == 200
    assert resp_bad_json.json()["status"] == "failed"
    assert resp_bad_json.json()["claims_verified"] == 0
    assert "invalid json" in resp_bad_json.json()["error_message"].lower()

    with patch(
        "app.agents.verification_agent.GeminiService.extract_structured_claims",
        side_effect=GeminiServiceError(
            AIConnectivityStatus.QUOTA_EXHAUSTED,
            "Gemini API quota or rate limit exceeded.",
        ),
    ):
        resp_quota = client.post(f"/api/investigations/{inv_id}/verify")

    assert resp_quota.status_code == 200
    assert resp_quota.json()["status"] == "failed"
    assert "quota" in resp_quota.json()["error_message"].lower()

    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    assert any(e["event_type"] == "verification_failed" for e in events)
    assert not any(e["event_type"] == "verification_completed" for e in events)


def test_verify_before_research_returns_400(client: TestClient) -> None:
    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "Pending Co", "website_url": "https://pending.example.com"},
    ).json()["id"]

    resp = client.post(f"/api/investigations/{inv_id}/verify")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "RESEARCH_REQUIRED"
