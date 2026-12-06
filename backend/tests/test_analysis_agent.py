"""Mocked unit and integration tests for Phase 2D AnalysisAgent, ReportValidator, and /execute."""

import json
import socket
from unittest.mock import patch
from fastapi.testclient import TestClient
import httpx
import pytest

from app.agents.orchestrator import InvestigationOrchestrator
from app.api.routes.investigations import get_orchestrator
from app.core.config import Settings
from app.models.investigation import EvidenceRecord, EvidenceVerdict, ResearchSource
from app.schemas.ai import AIConnectivityStatus
from app.services.gemini_service import GeminiServiceError
from app.services.report_validator import (
    ReportValidationError,
    validate_analysis_report_output,
)


def _public_dns_addrinfo(host: str, port: int, **_: object):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        gemini_api_key="mocked-test-key",
        gemini_model="gemini-3.5-flash-lite",
        verification_timeout_seconds=15.0,
        analysis_timeout_seconds=15.0,
        research_max_pages=5,
        research_timeout_seconds=5.0,
    )


def _sample_sources_and_claims() -> tuple[list[ResearchSource], list[EvidenceRecord]]:
    sources = [
        ResearchSource(
            id="src-1",
            investigation_id="inv-1",
            source_url="https://atlas.example.com",
            canonical_url="https://atlas.example.com",
            page_title="Atlas Bio — Home",
            meta_description="Biotech platform.",
            headings_json='["Atlas Bio"]',
            extracted_text="Atlas Bio develops protein folding analytics software in Boston.",
            extracted_facts_json="[]",
            content_hash="h1",
            http_status=200,
            retrieval_status="retrieved",
        ),
        ResearchSource(
            id="src-2",
            investigation_id="inv-1",
            source_url="https://atlas.example.com/about",
            canonical_url="https://atlas.example.com/about",
            page_title="About Atlas Bio",
            meta_description=None,
            headings_json='["About"]',
            extracted_text="Atlas Bio launched in 2021. Legacy brochures cite founding in 2019.",
            extracted_facts_json="[]",
            content_hash="h2",
            http_status=200,
            retrieval_status="retrieved",
        ),
    ]
    claims = [
        EvidenceRecord(
            id="claim-sup-1",
            investigation_id="inv-1",
            claim="Atlas Bio develops protein folding analytics software in Boston.",
            category="products_services",
            source_name="Atlas Bio — Home",
            source_url="https://atlas.example.com",
            evidence_excerpt="Atlas Bio develops protein folding analytics software in Boston.",
            verdict=EvidenceVerdict.SUPPORTED.value,
            confidence_score=0.85,
        ),
        EvidenceRecord(
            id="claim-con-1",
            investigation_id="inv-1",
            claim="Atlas Bio was founded in 2021.",
            category="milestones",
            source_name="About Atlas Bio",
            source_url="https://atlas.example.com/about",
            evidence_excerpt="Atlas Bio launched in 2021.",
            verdict=EvidenceVerdict.CONTRADICTED.value,
            confidence_score=0.65,
        ),
        EvidenceRecord(
            id="claim-unv-1",
            investigation_id="inv-1",
            claim="Atlas Bio has 200 enterprise customers.",
            category="business_activities",
            source_name="",
            source_url="",
            evidence_excerpt="",
            verdict=EvidenceVerdict.UNVERIFIED.value,
            confidence_score=0.15,
        ),
    ]
    return sources, claims


def test_report_validator_filters_unsupported_and_invalid_refs_and_separates_inferences() -> None:
    sources, claims = _sample_sources_and_claims()

    payload = {
        "company_overview": [
            {
                "statement": "Atlas Bio builds protein folding analytics software in Boston.",
                "claim_ids": ["claim-sup-1"],
            },
            {
                "statement": "Unsupported hallucinated claim about $100M revenue.",
                "claim_ids": [],
            },
            {
                "statement": "Hallucinated claim referencing nonexistent ID.",
                "claim_ids": ["nonexistent-claim-id"],
            },
            {
                "statement": "Unverified claim mistakenly placed into overview.",
                "claim_ids": ["claim-unv-1"],
            },
        ],
        "executive_summary_statements": [
            {
                "statement": "Atlas Bio develops protein folding analytics software.",
                "claim_ids": ["claim-sup-1", "fake-id"],
            }
        ],
        "company_identity_and_background": [],
        "products_and_services": [
            {
                "statement": "Protein folding analytics software.",
                "claim_ids": ["claim-sup-1"],
            }
        ],
        "business_activities": [],
        "verified_findings": [
            {
                "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                "claim_ids": ["claim-sup-1"],
            }
        ],
        "contradictions": [],  # Intentionally omitted to test deterministic preservation
        "unverified_claims": [],
        "analytical_inferences": [
            {
                "inference": "Operating in Boston places the company near major biotech talent pools.",
                "based_on_claim_ids": ["claim-sup-1"],
                "confidence_note": "Geographic inference only; hiring volume is unverified.",
            },
            {
                "inference": "Ungrounded inference citing only fake ID.",
                "based_on_claim_ids": ["missing-id"],
                "confidence_note": "Should be discarded.",
            },
        ],
        "information_gaps": ["No leadership details were disclosed in retrieved pages."],
        "overall_confidence_rationale": "Moderate confidence due to conflicting founding year.",
    }

    validated = validate_analysis_report_output(json.dumps(payload), claims, sources)

    assert len(validated.sections["company_overview"]) == 1
    assert "protein folding analytics" in validated.sections["company_overview"][0]["statement"].lower()
    assert validated.rejected_statements == 3
    assert validated.rejected_claim_ids == 3
    assert validated.rejected_inferences == 1

    # Persisted contradicted & unverified claims preserved deterministically
    assert len(validated.sections["contradictions"]) == 1
    assert validated.sections["contradictions"][0]["claim_ids"] == ["claim-con-1"]
    assert len(validated.sections["unverified_claims"]) == 1
    assert validated.sections["unverified_claims"][0]["claim_ids"] == ["claim-unv-1"]

    # Inferences explicitly labeled separately from facts
    assert len(validated.analytical_inferences) == 1
    assert validated.analytical_inferences[0]["is_inference"] is True
    assert validated.analytical_inferences[0]["based_on_claim_ids"] == ["claim-sup-1"]

    # Deterministic sources and confidence
    assert len(validated.sections["sources_and_evidence_references"]) == 2
    assert 0.0 <= validated.overall_confidence <= 1.0
    assert any("leadership" in gap.lower() for gap in validated.information_gaps)


def test_report_validator_rejects_invalid_json_and_all_ungrounded_output() -> None:
    sources, claims = _sample_sources_and_claims()

    with pytest.raises(ReportValidationError):
        validate_analysis_report_output("not json {{{", claims, sources)

    all_ungrounded = {
        "company_overview": [{"statement": "Invented fact.", "claim_ids": ["fake-1"]}],
        "executive_summary_statements": [{"statement": "Invented summary.", "claim_ids": []}],
        "company_identity_and_background": [],
        "products_and_services": [],
        "business_activities": [],
        "verified_findings": [{"statement": "Fake finding.", "claim_ids": ["claim-unv-1"]}],
        "contradictions": [],
        "unverified_claims": [],
        "analytical_inferences": [],
        "information_gaps": [],
        "overall_confidence_rationale": "Invalid",
    }
    with pytest.raises(ReportValidationError):
        validate_analysis_report_output(json.dumps(all_ungrounded), claims, sources)


def test_full_end_to_end_execute_pipeline_report_persistence_and_markdown_export(
    client: TestClient,
) -> None:
    homepage_html = """
    <html>
      <head><title>Atlas Bio — Home</title></head>
      <body>
        <nav><a href="/about">About</a></nav>
        <main>
          <h1>Atlas Bio</h1>
          <p>Atlas Bio develops protein folding analytics software in Boston.</p>
        </main>
      </body>
    </html>
    """
    about_html = """
    <html>
      <head><title>About Atlas Bio</title></head>
      <body>
        <main>
          <h1>About</h1>
          <p>Atlas Bio launched in 2021. Legacy brochures cite founding in 2019.</p>
        </main>
      </body>
    </html>
    """

    def http_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404, text="Not Found")
        if request.url.path == "/about":
            return httpx.Response(200, text=about_html, headers={"content-type": "text/html"})
        return httpx.Response(200, text=homepage_html, headers={"content-type": "text/html"})

    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "Atlas Bio", "website_url": "https://atlas.example.com"},
    ).json()["id"]

    cfg = _make_settings()
    client.app.dependency_overrides[get_orchestrator] = lambda: InvestigationOrchestrator(
        settings=cfg,
        transport=httpx.MockTransport(http_handler),
    )

    def fake_extract_claims(*_args, **kwargs) -> str:
        sources_in = kwargs["sources"]
        home_id = sources_in[0]["source_id"]
        about_id = sources_in[1]["source_id"]
        return json.dumps(
            {
                "claims": [
                    {
                        "claim_text": "Atlas Bio develops protein folding analytics software in Boston.",
                        "category": "products_services",
                        "verdict": "SUPPORTED",
                        "supporting_evidence": [
                            {
                                "source_id": home_id,
                                "excerpt": "Atlas Bio develops protein folding analytics software in Boston.",
                            }
                        ],
                        "contradicting_evidence": [],
                        "confidence_score": 0.90,
                    },
                    {
                        "claim_text": "Atlas Bio launched in 2021.",
                        "category": "milestones",
                        "verdict": "CONTRADICTED",
                        "supporting_evidence": [
                            {"source_id": about_id, "excerpt": "Atlas Bio launched in 2021."}
                        ],
                        "contradicting_evidence": [
                            {
                                "source_id": about_id,
                                "excerpt": "Legacy brochures cite founding in 2019.",
                            }
                        ],
                        "confidence_score": 0.70,
                    },
                    {
                        "claim_text": "Atlas Bio serves global pharma firms.",
                        "category": "business_activities",
                        "verdict": "UNVERIFIED",
                        "supporting_evidence": [],
                        "contradicting_evidence": [],
                        "confidence_score": 0.20,
                    },
                ]
            }
        )

    def fake_generate_report(*_args, **kwargs) -> str:
        claims_in = kwargs["verified_claims"]
        sup_id = next(c["claim_id"] for c in claims_in if c["verdict"] == "Supported")
        con_id = next(c["claim_id"] for c in claims_in if c["verdict"] == "Contradicted")
        unv_id = next(c["claim_id"] for c in claims_in if c["verdict"] == "Unverified")
        return json.dumps(
            {
                "company_overview": [
                    {
                        "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                        "claim_ids": [sup_id],
                    }
                ],
                "executive_summary_statements": [
                    {
                        "statement": "Atlas Bio builds protein folding analytics software in Boston.",
                        "claim_ids": [sup_id],
                    }
                ],
                "company_identity_and_background": [],
                "products_and_services": [
                    {
                        "statement": "Protein folding analytics software.",
                        "claim_ids": [sup_id],
                    }
                ],
                "business_activities": [],
                "verified_findings": [
                    {
                        "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                        "claim_ids": [sup_id],
                    }
                ],
                "contradictions": [
                    {
                        "statement": "Conflicting founding timeline: 2021 launch vs. 2019 brochure reference.",
                        "claim_ids": [con_id],
                    }
                ],
                "unverified_claims": [
                    {
                        "statement": "Customer scope across global pharma firms is unverified.",
                        "claim_ids": [unv_id],
                    }
                ],
                "analytical_inferences": [
                    {
                        "inference": "Operating in Boston suggests proximity to life-science research institutions.",
                        "based_on_claim_ids": [sup_id],
                        "confidence_note": "Inference only; institutional partnerships are not verified.",
                    }
                ],
                "information_gaps": ["Executive leadership and revenue figures were not available."],
                "overall_confidence_rationale": "Limited by single-site coverage and founding date conflict.",
            }
        )

    with (
        patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo),
        patch(
            "app.agents.verification_agent.GeminiService.extract_structured_claims",
            side_effect=fake_extract_claims,
        ),
        patch(
            "app.agents.analysis_agent.GeminiService.generate_intelligence_report",
            side_effect=fake_generate_report,
        ),
    ):
        exec_resp = client.post(f"/api/investigations/{inv_id}/execute")

    assert exec_resp.status_code == 200
    exec_data = exec_resp.json()
    assert exec_data["status"] == "completed"
    assert exec_data["sources_retrieved"] == 2
    assert exec_data["claims_verified"] == 3
    assert exec_data["report_id"] is not None
    assert exec_data["overall_confidence"] is not None
    assert exec_data["error_message"] is None

    # Verify full state transition history in events
    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    status_messages = [
        e["message"] for e in events if e["event_type"] == "status_changed"
    ]
    assert any("to 'researching'" in m for m in status_messages)
    assert any("to 'verifying'" in m for m in status_messages)
    assert any("to 'analyzing'" in m for m in status_messages)
    event_types = [e["event_type"] for e in events]
    assert "research_completed" in event_types
    assert "verification_completed" in event_types
    assert "analysis_completed" in event_types

    # Verify GET /api/investigations/{id}/report
    report_resp = client.get(f"/api/investigations/{inv_id}/report")
    assert report_resp.status_code == 200
    report_data = report_resp.json()
    assert report_data["investigation_id"] == inv_id
    assert report_data["report_status"] == "generated"
    assert len(report_data["verified_findings"]) == 1
    assert len(report_data["contradictions"]) == 1
    assert len(report_data["unverified_claims"]) == 1
    assert len(report_data["analytical_assessment"]) == 1
    assert report_data["analytical_assessment"][0]["is_inference"] is True
    assert len(report_data["sources_and_evidence_references"]) == 2
    # Unsupported sections omitted (empty lists)
    assert report_data["company_identity_and_background"] == []
    assert report_data["business_activities"] == []

    # Verify detail endpoint also exposes report summary
    detail_resp = client.get(f"/api/investigations/{inv_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["status"] == "completed"
    assert detail_resp.json()["report"]["executive_summary"] is not None

    # Verify Markdown export endpoint
    export_resp = client.get(f"/api/investigations/{inv_id}/report/export")
    assert export_resp.status_code == 200
    assert export_resp.headers["content-type"].startswith("text/markdown")
    assert f"sentinel-report-{inv_id}.md" in export_resp.headers["content-disposition"]
    md = export_resp.text
    assert "# SENTINEL Intelligence Report: Atlas Bio" in md
    assert "## 2. Executive Summary" in md
    assert "## 7. Contradictions and Conflicting Information" in md
    assert "## 9. Analytical Assessment (Inferences)" in md
    assert "## 10. Information Gaps and Limitations" in md
    assert "## 11. Sources and Evidence References" in md
    assert "## 12. Overall Confidence Assessment" in md
    assert "https://atlas.example.com" in md
    # Empty sections omitted from Markdown export
    assert "## 3. Company Identity and Background" not in md
    assert "## 5. Business Activities" not in md


def test_analysis_failure_transitions_to_failed_and_never_marks_completed(
    client: TestClient,
) -> None:
    def http_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text="<html><head><title>FailCo</title></head><body><main><p>FailCo makes widgets.</p></main></body></html>",
            headers={"content-type": "text/html"},
        )

    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "FailCo", "website_url": "https://failco.example.com"},
    ).json()["id"]

    cfg = _make_settings()
    client.app.dependency_overrides[get_orchestrator] = lambda: InvestigationOrchestrator(
        settings=cfg,
        transport=httpx.MockTransport(http_handler),
    )

    def fake_extract(*_args, **kwargs) -> str:
        sid = kwargs["sources"][0]["source_id"]
        return json.dumps(
            {
                "claims": [
                    {
                        "claim_text": "FailCo makes widgets.",
                        "category": "products_services",
                        "verdict": "SUPPORTED",
                        "supporting_evidence": [
                            {"source_id": sid, "excerpt": "FailCo makes widgets."}
                        ],
                        "contradicting_evidence": [],
                        "confidence_score": 0.8,
                    }
                ]
            }
        )

    with (
        patch("app.core.url_security.socket.getaddrinfo", side_effect=_public_dns_addrinfo),
        patch(
            "app.agents.verification_agent.GeminiService.extract_structured_claims",
            side_effect=fake_extract,
        ),
        patch(
            "app.agents.analysis_agent.GeminiService.generate_intelligence_report",
            side_effect=GeminiServiceError(
                AIConnectivityStatus.PROVIDER_ERROR,
                "Gemini analysis request timed out.",
            ),
        ),
    ):
        exec_resp = client.post(f"/api/investigations/{inv_id}/execute")

    assert exec_resp.status_code == 200
    assert exec_resp.json()["status"] == "failed"
    assert exec_resp.json()["report_id"] is None
    assert "timed out" in exec_resp.json()["error_message"].lower()

    # Report endpoint must return 404 REPORT_NOT_FOUND
    report_resp = client.get(f"/api/investigations/{inv_id}/report")
    assert report_resp.status_code == 404
    assert report_resp.json()["error"]["code"] == "REPORT_NOT_FOUND"

    events = client.get(f"/api/investigations/{inv_id}/events").json()["events"]
    assert any(e["event_type"] == "analysis_failed" for e in events)
    assert not any(e["event_type"] == "analysis_completed" for e in events)


def test_analyze_before_verification_returns_400(client: TestClient) -> None:
    inv_id = client.post(
        "/api/investigations",
        json={"company_name": "NotVerified Co", "website_url": "https://nv.example.com"},
    ).json()["id"]

    resp = client.post(f"/api/investigations/{inv_id}/analyze")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "VERIFICATION_REQUIRED"


def test_report_validator_routes_auditor_to_governance_and_blocks_unsupported_business_activities() -> None:
    sources = [
        ResearchSource(
            id="src-20f",
            investigation_id="inv-infy",
            source_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
            canonical_url="https://www.sec.gov/Archives/edgar/data/1067491/000119312526270520/infy-20260331.htm",
            page_title="20-F",
            meta_description=None,
            headings_json='["20-F"]',
            extracted_text=(
                "Auditor ID: 0 1180 | Auditor Name: Deloitte Haskins & Sells LLP | "
                "Auditor Location: Bengaluru, Karnataka, India\n"
                "Infosys is a registered trademark of Infosys Limited in countries including "
                "United States, India, United Kingdom and Australia."
            ),
            extracted_facts_json="[]",
            content_hash="h-20f",
            http_status=200,
            retrieval_status="retrieved",
        )
    ]
    claims = [
        EvidenceRecord(
            id="claim-auditor",
            investigation_id="inv-infy",
            claim="Deloitte Haskins & Sells LLP is located in Bengaluru, Karnataka, India and acts as an auditor.",
            category="company_identity",
            source_name="20-F",
            source_url=sources[0].source_url,
            evidence_excerpt="Auditor ID: 0 1180 | Auditor Name: Deloitte Haskins & Sells LLP | Auditor Location: Bengaluru, Karnataka, India",
            verdict=EvidenceVerdict.SUPPORTED.value,
            confidence_score=0.85,
        ),
        EvidenceRecord(
            id="claim-trademark",
            investigation_id="inv-infy",
            claim="Infosys is a registered trademark of Infosys Limited in United States, India, United Kingdom and Australia.",
            category="company_identity",
            source_name="20-F",
            source_url=sources[0].source_url,
            evidence_excerpt="Infosys is a registered trademark of Infosys Limited in countries including United States, India, United Kingdom and Australia.",
            verdict=EvidenceVerdict.SUPPORTED.value,
            confidence_score=0.85,
        ),
        EvidenceRecord(
            id="claim-biz",
            investigation_id="inv-infy",
            claim="Infosys provides technology consulting and digital transformation services.",
            category="business_activities",
            source_name="20-F",
            source_url=sources[0].source_url,
            evidence_excerpt="Infosys provides technology consulting and digital transformation services.",
            verdict=EvidenceVerdict.SUPPORTED.value,
            confidence_score=0.85,
        ),
    ]

    misclassified_payload = {
        "company_overview": [
            {
                "statement": "Infosys Limited holds registered trademarks across major markets.",
                "claim_ids": ["claim-trademark"],
            }
        ],
        "executive_summary_statements": [],
        "company_identity_and_background": [
            {
                "statement": "Infosys is a registered trademark of Infosys Limited in United States, India, United Kingdom and Australia.",
                "claim_ids": ["claim-trademark"],
            },
            {
                "statement": "Deloitte Haskins & Sells LLP, located in Bengaluru, Karnataka, India, acts as an auditor.",
                "claim_ids": ["claim-auditor"],
            },
        ],
        "products_and_services": [
            {
                "statement": "Deloitte Haskins & Sells LLP provides statutory audit services.",
                "claim_ids": ["claim-auditor"],
            }
        ],
        "business_activities": [
            {
                "statement": "Deloitte Haskins & Sells LLP acts as an auditor for corporate operations based in Bengaluru.",
                "claim_ids": ["claim-auditor"],
            },
            {
                "statement": "Infosys conducts corporate operations globally under its registered trademark.",
                "claim_ids": ["claim-trademark"],
            },
            {
                "statement": "Infosys provides technology consulting and digital transformation services.",
                "claim_ids": ["claim-biz"],
            },
            # Duplicate of the valid business activity claim inside company_identity below shouldn't duplicate
        ],
        "corporate_governance_and_audit": [],
        "verified_findings": [
            {
                "statement": "Deloitte Haskins & Sells LLP acts as an auditor for Infosys Limited.",
                "claim_ids": ["claim-auditor"],
            }
        ],
        "contradictions": [],
        "unverified_claims": [],
        "analytical_inferences": [],
        "information_gaps": [],
        "overall_confidence_rationale": "Grounded SEC filing claims.",
    }

    validated = validate_analysis_report_output(
        json.dumps(misclassified_payload), claims, sources
    )

    # Auditor finding must be routed to corporate_governance_and_audit, not business_activities/products/identity
    assert len(validated.sections["corporate_governance_and_audit"]) == 1
    gov_item = validated.sections["corporate_governance_and_audit"][0]
    assert gov_item["claim_ids"] == ["claim-auditor"]
    assert "Deloitte Haskins & Sells LLP" in gov_item["statement"]
    assert "corporate operations" not in gov_item["statement"].lower()

    assert validated.sections["products_and_services"] == []
    assert len(validated.sections["business_activities"]) == 1
    assert validated.sections["business_activities"][0]["claim_ids"] == ["claim-biz"]

    # No duplicate auditor finding remaining in company_identity_and_background
    assert len(validated.sections["company_identity_and_background"]) == 1
    assert validated.sections["company_identity_and_background"][0]["claim_ids"] == ["claim-trademark"]

    # Auditor + unsupported "corporate operations" statements in business_activities and products_and_services rejected
    assert validated.rejected_statements >= 3
    assert "claim-auditor" in validated.verified_claim_ids
    assert len(validated.sections["sources_and_evidence_references"]) == 1


def test_report_validator_preserves_and_deduplicates_across_thematic_sections() -> None:
    sources, claims = _sample_sources_and_claims()
    payload = {
        "company_overview": [],
        "executive_summary_statements": [],
        "company_identity_and_background": [
            {
                "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                "claim_ids": ["claim-sup-1"],
            }
        ],
        "products_and_services": [
            {
                "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                "claim_ids": ["claim-sup-1"],
            }
        ],
        "business_activities": [
            {
                "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                "claim_ids": ["claim-sup-1"],
            }
        ],
        "corporate_governance_and_audit": [],
        "verified_findings": [
            {
                "statement": "Atlas Bio develops protein folding analytics software in Boston.",
                "claim_ids": ["claim-sup-1"],
            }
        ],
        "contradictions": [],
        "unverified_claims": [],
        "analytical_inferences": [],
        "information_gaps": [],
        "overall_confidence_rationale": "Single supported claim.",
    }

    validated = validate_analysis_report_output(json.dumps(payload), claims, sources)
    # Appears in highest-priority thematic section (products_and_services), omitted from duplicates
    assert len(validated.sections["products_and_services"]) == 1
    assert validated.sections["business_activities"] == []
    assert validated.sections["company_identity_and_background"] == []

