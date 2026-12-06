# SENTINEL Architecture

## 1. Architectural Philosophy

SENTINEL is built as a **modular monolithic backend** paired with a **decoupled React + TypeScript intelligence dashboard**. Every architectural decision serves one core principle: **evidence traceability**.

- **Zero Fabrication Policy:** SENTINEL never invents sources, company facts, excerpts, or verification outcomes. If a claim cannot be grounded in a retrieved public source, it is marked `Unverified` or omitted.
- **Modular Separation:** API transport, Pydantic validation, domain services, SQLAlchemy persistence, and multi-agent orchestration live in distinct modules so the Phase 2/3 autonomous pipeline can plug in without rewriting the API or UI.

---

## 2. System Topology

```
+---------------------------------------------------------------+
|                Frontend (React + Vite + Tailwind)             |
|  Dashboard · New Investigation · History · Evidence Ledger    |
+-------------------------------+-------------------------------+
                                | REST / JSON (CORS enabled)
                                v
+---------------------------------------------------------------+
|                   FastAPI Modular Monolith                    |
|                                                               |
|  app/api/routes/          -> Health, AI health, Investigations |
|  app/schemas/             -> Pydantic request/response checks |
|  app/services/            -> Investigation, Gemini, Validators, ReportExporter, SafeWebFetcher, HTML Extractor |
|  app/agents/              -> ResearchAgent, VerificationAgent, AnalysisAgent & Orchestrator |
|  app/core/url_security.py -> SSRF validation & DNS checks    |
|  app/models/ + database.py -> SQLAlchemy ORM + SQLite         |
+-------------------------------+-------------------------------+
                                |
                                v
+---------------------------------------------------------------+
|                 SQLite Persistence (sentinel.db)              |
|  investigations · research_sources · investigation_events ·   |
|  evidence_records · investigation_reports                     |
+---------------------------------------------------------------+
```

---

## 3. Three-Agent Investigation Pipeline

`InvestigationOrchestrator` coordinates three sequential, strictly scoped stages:

```
[Investigation Created: pending]
               |
               v
  1. Research Agent (status: researching -> research_completed)  [Phase 2B / 2F / 2G]
     - Validates & normalizes target URL and additional_urls with SSRF/DNS/redirect guards
     - Checks robots.txt directives
     - Retrieves homepage, explicitly supplied additional URLs, & prioritized public company pages
     - Strips boilerplate/hidden Inline XBRL headers, pairs table headers with row values, and persists research_sources (up to 8 MiB fetch / 20,000 extracted chars by default)
     - Logs granular audit events into investigation_events
               |
               v
  2. Verification Agent (status: verifying -> verified)           [Phase 2C / 2G]
     - Uses GeminiService structured JSON output to extract atomic categorized claims from research_sources
     - Runs deterministic EvidenceValidator: verifies source IDs & verbatim excerpts, rejects raw XBRL QNames & low-context fragments, validates semantic completeness for compound claims, preserves conflicting evidence
     - Assigns verdict: Supported | Contradicted | Unverified and adjusts confidence deterministically
     - Writes traceable rows into the Evidence Ledger (evidence_records)
               |
               v
  3. Analysis Agent (status: analyzing -> completed)              [Phase 2D / 2H]
     - Uses GeminiService structured JSON output to synthesize verified claims
     - Runs deterministic ReportValidator: requires existing claim IDs per factual statement, routes auditor/compliance claims to corporate_governance_and_audit, blocks ungrounded operational extrapolations in business_activities, prevents duplicate claims across thematic sections, separates inferences from facts, and preserves contradictions & unverified claims
     - Persists structured InvestigationReport (and Markdown export) before transitioning to completed
```

If any stage encounters an unrecoverable error, the investigation transitions to `failed` with explicit `error_message` context rather than partial synthetic output. Investigations completing Research Agent execution transition to `research_completed` (never `completed`) until verification and analysis run.

---

## 4. The SENTINEL Evidence Ledger

The **Evidence Ledger** (`evidence_records` table) is the audit backbone of SENTINEL. Every non-trivial finding in a report must map back to at least one Evidence Ledger entry containing:

| Field | Type | Purpose |
| :--- | :--- | :--- |
| `id` | `UUID string` | Unique ledger record identifier |
| `investigation_id` | `UUID string (FK)` | Links record to parent `investigations` row |
| `claim` | `text` | Atomic factual claim or finding under review |
| `category` | `string` | Claim category (`company_identity`, `products_services`, `business_activities`, `governance_audit`, `leadership`, `locations`, `technology`, `milestones`) |
| `source_name` | `string` | Primary human-readable publisher or document title |
| `source_url` | `string` | Primary exact public URL where evidence was observed |
| `evidence_excerpt` | `text` | Primary verbatim supporting or contradicting excerpt |
| `supporting_evidence_json` | `text (JSON)` | Array of verified `{source_id, source_url, source_name, excerpt}` objects |
| `contradicting_evidence_json` | `text (JSON)` | Array of verified contradicting `{source_id, source_url, source_name, excerpt}` objects |
| `verdict` | `enum` | `Supported`, `Contradicted`, or `Unverified` |
| `confidence_score` | `float (0.0 - 1.0)` | Deterministically bounded verification confidence score |
| `verified_at` | `datetime (UTC)` | Timestamp when verification completed |
| `created_at` | `datetime (UTC)` | Timestamp when the record was logged |

---

## 5. Security & Grounding Controls (Phases 2B–2D)

- **SSRF Protection (`app/core/url_security.py` & `app/services/web_fetcher.py`):**
  - Restricts schemes to `http` and `https` without embedded credentials.
  - Blocks `localhost`, `.local`, `.internal`, private, loopback, link-local (`169.254.0.0/16`), CGNAT (`100.64.0.0/10`), multicast, and reserved IP ranges.
  - Resolves DNS before connecting and re-validates every redirect destination up to `RESEARCH_MAX_REDIRECTS`.
  - Streams responses with strict byte-size (`RESEARCH_MAX_RESPONSE_BYTES`) and timeout (`RESEARCH_TIMEOUT_SECONDS`) caps.
- **Evidence & Report Grounding (`app/services/evidence_validator.py` & `app/services/report_validator.py`):**
  - Verification checks every `source_id` and verbatim excerpt against persisted `research_sources`.
  - Analysis requires every factual report statement to reference persisted `evidence_records` claim IDs, strictly isolates `analytical_inferences`, preserves contradicted and unverified claims, builds source references and overall confidence deterministically, and persists `investigation_reports` before marking `completed`.
- **Persistence:**
  - `research_sources`, `investigation_events`, `evidence_records`, and `investigation_reports` maintain full auditability from raw web source to exported Markdown report.
