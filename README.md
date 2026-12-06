# SENTINEL

**Autonomous Company Intelligence Investigation Platform**  
*Built for the Homingo Hackathon — Edition 01 (Agents Track · Bring Your Own)*

SENTINEL investigates companies using publicly available information and produces evidence-backed intelligence reports anchored by the **SENTINEL Evidence Ledger**.

---

## Problem Being Solved

Company research and due diligence workflows routinely suffer from two failure modes:

1. **Manual fragmentation:** Analysts spend hours cross-referencing company websites, press releases, registries, and disclosures across disconnected tabs.
2. **Unverified AI summaries:** Standard LLM outputs frequently hallucinate facts, conflate entities, or omit verifiable citations.

SENTINEL solves this by separating **collection**, **verification**, and **synthesis** into an auditable three-agent workflow where every important finding is traceable to a primary source, verbatim excerpt, verdict (`Supported` / `Contradicted` / `Unverified`), and confidence score.

---

## Current Capabilities

- **Modular FastAPI Backend** with SQLite + SQLAlchemy persistence, Pydantic validation, CORS, environment configuration, and structured error envelopes.
- **Gemini Provider Connectivity (`GET /api/ai/health`):** Backend-only Google GenAI SDK (`google-genai`) health check with sanitized connectivity reporting.
- **Real Research Agent (`POST /api/investigations/{id}/run`):**
  - Validates and normalizes target company URLs with strict SSRF protections (HTTP/HTTPS only, blocks localhost/private/loopback/link-local/reserved IPs, validates DNS resolution and redirect hops, enforces response-size and timeout limits, respects `robots.txt`).
  - Retrieves the homepage, explicitly supplied additional public URLs (one URL per line or pasted list), and prioritized public company pages (`About`, `Company`, `Products`, `Services`, `Solutions`, `Team`, `Contact`), handling bounded large HTML documents cleanly and stripping hidden Inline XBRL header metadata while preserving header-paired table rows.
  - Transitions investigations across `pending -> researching -> research_completed` (or `failed`) and persists `research_sources` and `investigation_events`.
- **Evidence Verification Agent (`POST /api/investigations/{id}/verify`):**
  - Uses `GeminiService` structured JSON output to extract atomic, categorized company claims strictly from persisted `ResearchSource` records.
  - Enforces deterministic validation (`evidence_validator.py`): checks source IDs and verbatim excerpts, rejects raw XBRL identifiers and low-context fragments, evaluates semantic completeness for compound claims, preserves conflicting sources, downgrades unsupported claims to `Unverified`, and computes bounded confidence scores.
  - Transitions investigations across `research_completed -> verifying -> verified` (or `failed`) and persists traceable `evidence_records`.
- **Intelligence Analysis Agent & Report Export (`POST /api/investigations/{id}/analyze`, `POST /api/investigations/{id}/execute`):**
  - Synthesizes verified claims into a structured report (`InvestigationReport`), separating company overview, executive summary, company identity & background, products & services, business activities, corporate governance/audit/compliance, verified findings, contradictions, unverified claims, explicitly labeled analytical inferences, information gaps, sources, and overall confidence.
  - Enforces deterministic claim-ID grounding and section accuracy (`report_validator.py`): prevents auditor/compliance claims or ungrounded operational phrasing from entering `business_activities`, prevents duplicate claims across thematic sections, and rejects invalid claim references.
  - Transitions investigations across `verified -> analyzing -> completed` (or `failed`) and exposes `GET /api/investigations/{id}/report` and `GET /api/investigations/{id}/report/export` (Markdown).
- **Dark Intelligence Operations Frontend** with Dashboard, New Investigation flow, Investigation History, Investigation Workspace, Evidence Ledger, Intelligence Report layout, and Settings.
- **Zero Fabrication Guarantee:** SENTINEL never invents company facts, sources, excerpts, verification verdicts, or unsupported report claims.

---

## Architecture Overview

SENTINEL uses a **modular monolithic backend** paired with a **separate React + TypeScript frontend** communicating over a REST JSON API.

Planned autonomous pipeline (see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for full details):

1. **Research Agent** — collects public company information and source excerpts.
2. **Verification Agent** — evaluates claims against retrieved evidence in the **Evidence Ledger**.
3. **Analysis Agent** — synthesizes verified findings, contradictions, unverified claims, sources, and limitations into the final report.

---

## Technology Stack

### Frontend
- React 18 + TypeScript
- Vite
- Tailwind CSS
- Lucide React

### Backend
- Python
- FastAPI + Uvicorn
- Pydantic & Pydantic Settings
- SQLAlchemy + SQLite
- HTTPX + BeautifulSoup4
- Google GenAI SDK (`google-genai`)
- Pytest

---

## Folder Structure

```text
SENTINEL/
├── backend/
│   ├── app/
│   │   ├── agents/           # ResearchAgent, VerificationAgent, AnalysisAgent & InvestigationOrchestrator
│   │   ├── api/
│   │   │   └── routes/       # Health, AI health & investigation REST endpoints
│   │   ├── core/             # Config, error handlers & SSRF URL security
│   │   ├── models/           # SQLAlchemy ORM models (Investigation, ResearchSource, InvestigationEvent, EvidenceRecord, InvestigationReport)
│   │   ├── schemas/          # Pydantic request/response schemas
│   │   ├── services/         # Investigation, Gemini, Validators, ReportExporter, SafeWebFetcher & HTML extractor services
│   │   ├── database.py       # SQLite engine & session lifecycle
│   │   └── main.py           # FastAPI app factory
│   ├── tests/                # Pytest API, Gemini & ResearchAgent tests
│   ├── .env.example
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/              # Typed REST client
│   │   ├── components/       # Sidebar, Dashboard, Workspace, Evidence Ledger, History, Settings
│   │   ├── types/            # Shared TypeScript interfaces
│   │   ├── utils/            # Formatting & URL normalization helpers
│   │   ├── App.tsx
│   │   ├── index.css
│   │   └── main.tsx
│   ├── .env.example
│   ├── index.html
│   ├── package.json
│   ├── tailwind.config.js
│   └── vite.config.ts
├── docs/
│   └── ARCHITECTURE.md
├── .env.example
├── .gitignore
├── LICENSE
└── README.md
```

---

## Setup Instructions

### 1. Backend Setup

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

*(On macOS/Linux: `source .venv/bin/activate` and `cp .env.example .env`)*

### 2. Frontend Setup

```powershell
cd frontend
npm install
copy .env.example .env
```

---

## Environment Variables

### Backend (`backend/.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_NAME` | `SENTINEL Intelligence API` | Service display name |
| `APP_VERSION` | `0.1.0` | API semantic version |
| `ENVIRONMENT` | `development` | Runtime environment |
| `DEBUG` | `true` | Debug mode flag |
| `API_HOST` | `127.0.0.1` | Uvicorn bind host |
| `API_PORT` | `8000` | Uvicorn bind port |
| `DATABASE_URL` | `sqlite:///./sentinel.db` | SQLAlchemy database connection URL |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174` | Allowed frontend origins (comma-separated) |
| `GEMINI_API_KEY` | `""` | Google Gemini API key (keep only in `backend/.env`) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model used for connectivity checks |
| `GEMINI_TIMEOUT_SECONDS` | `10.0` | Timeout for Gemini API health checks |
| `VERIFICATION_TIMEOUT_SECONDS` | `30.0` | Timeout for Gemini claim extraction & verification calls |
| `ANALYSIS_TIMEOUT_SECONDS` | `30.0` | Timeout for Gemini intelligence report synthesis calls |
| `RESEARCH_MAX_PAGES` | `8` | Maximum public pages retrieved per investigation |
| `RESEARCH_TIMEOUT_SECONDS` | `10.0` | HTTP timeout per fetched page |
| `RESEARCH_MAX_RESPONSE_BYTES` | `8388608` | Maximum response payload size in bytes (8 MiB) |
| `RESEARCH_TRUNCATE_OVERSIZED_HTML` | `true` | Whether oversized HTML responses above limit store a bounded prefix |
| `RESEARCH_MAX_REDIRECTS` | `5` | Maximum redirect hops followed per URL |
| `RESEARCH_MAX_EXTRACTED_CHARS` | `20000` | Maximum extracted text length stored per source |
| `RESEARCH_USER_AGENT` | `SENTINEL-ResearchAgent/0.2` | Honest crawler User-Agent string |

### Frontend (`frontend/.env`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Backend API base URL |

---

## Run Instructions

### Start the Backend (Port 8000)

```powershell
cd backend
.\.venv\Scripts\uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Interactive OpenAPI docs will be available at `http://127.0.0.1:8000/docs`.

### Start the Frontend (Port 5173)

```powershell
cd frontend
npm run dev
```

Open `http://127.0.0.1:5173` in your browser.

---

## API Endpoints

| Method | Path | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Check API and SQLite database connectivity |
| `GET` | `/api/ai/health` | Check live Gemini API connectivity (sanitized status) |
| `GET` | `/api/investigations` | List all investigations ordered newest first |
| `POST` | `/api/investigations` | Create a new investigation (`status: "pending"`) |
| `GET` | `/api/investigations/{investigation_id}` | Fetch investigation detail and Evidence Ledger records |
| `DELETE` | `/api/investigations/{investigation_id}` | Delete an investigation and cascade-remove its persisted records |
| `POST` | `/api/investigations/{investigation_id}/run` | Run the Research Agent (`pending -> researching -> research_completed` or `failed`) |
| `POST` | `/api/investigations/{investigation_id}/verify` | Run the Verification Agent (`research_completed -> verifying -> verified` or `failed`) |
| `POST` | `/api/investigations/{investigation_id}/analyze` | Run the Analysis Agent (`verified -> analyzing -> completed` or `failed`) |
| `POST` | `/api/investigations/{investigation_id}/execute` | Execute the full Research -> Verification -> Analysis pipeline in sequence |
| `GET` | `/api/investigations/{investigation_id}/events` | Fetch ordered lifecycle, Research, Verification, and Analysis audit events |
| `GET` | `/api/investigations/{investigation_id}/evidence` | Fetch persisted retrieved web sources and verified Evidence Ledger entries |
| `GET` | `/api/investigations/{investigation_id}/report` | Fetch the persisted structured intelligence report |
| `GET` | `/api/investigations/{investigation_id}/report/export` | Export the persisted intelligence report as downloadable Markdown |

---

## Testing Instructions

Run the backend test suite with Pytest:

```powershell
cd backend
.\.venv\Scripts\pytest -v
```

Run frontend unit tests, typecheck, and production build verification:

```powershell
cd frontend
npm test
npm run typecheck
npm run build
```

---

## GitHub Repository Information

- **Repository Name:** `sentinel-company-intelligence`
- **Visibility:** Public
- **Initial Branch:** `main`
- **Description:** *"SENTINEL is an autonomous company intelligence investigator that researches public information and produces evidence-backed reports."*
