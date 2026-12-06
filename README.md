# MemoraX

**Safe, Auditable, Bitemporal AI Memory Governance Engine**

MemoraX is a full-stack memory governance platform (**FastAPI + PostgreSQL / In-Memory + React + Vite + Gemini**) that ensures AI systems verify facts before saving them, isolate rules by environment/scope, track both **World Time** and **Knowledge Time**, preview downstream dependency impacts, and undo mistakes cleanly without deleting history.

---

## How MemoraX Works

Instead of blindly overwriting an AI's memory on every new message, every incoming claim goes through a deterministic governance pipeline:

```text
  Unstructured Text
         │
         ▼  (Optional, Read-Only — POST /claims/extract)
  GeminiClaimExtractor  ──▶  Candidate Claims (never auto-saved; no DB access)
         │
         ▼  Human Review / Dry-Run Preview (POST /claims/simulate)
  Deterministic TriageKernel (POST /claims/ingest)
    ├── 1. Context Engine       → DISJOINT (COEXIST) | OVERLAPPING (UPDATE) | UNKNOWN (REJECT)
    ├── 2. Trust & Correlation  → Source priors × evidence strength; flags correlated duplicates
    ├── 3. Bitemporal Engine    → Tracks World Time [valid_from, valid_to) & Knowledge Time [tx_from, tx_to)
    ├── 4. Impact Simulator     → Traverses dependent → dependency graph before high-impact writes
    └── 5. Event Ledger         → Strictly append-only log + compensating EVENT_REVERTED rollback
```

### Core Guarantees
* **Strict four-way decisions:** Every ingestion produces exactly one of `CREATE`, `UPDATE`, `COEXIST`, or `REJECT`.
* **Strict lifecycle vs. integrity separation:**
  * Lifecycle statuses: `ACTIVE`, `SUPERSEDED`, `QUARANTINED`, `REVERTED`.
  * Downstream dependency health: `VALID`, `NEEDS_RECHECK`, `INVALIDATED`.
* **No silent overwrites from weak sources or ambiguous scope:** Low-trust claims (such as Slack rumors) or claims with `UNKNOWN` scope are routed to `QUARANTINED` rather than overwriting `ACTIVE` state. Repeated/forwarded copies sharing `origin_ref`, `correlation_group_id`, or `author_id` are marked `CORRELATED` (`is_independent = false`) and provide zero corroboration boost.
* **Two Clocks (Bitemporal Memory):**
  * **World Time (`[valid_from, valid_to)`):** When a fact was actually true in reality.
  * **Knowledge Time (`[tx_from, tx_to)`):** When MemoraX knew or corrected that belief. Late-arriving audits split slices cleanly and expose **Knowledge Lag** without erasing history.
* **Append-Only Audit Log & Safe Undo (Rollback):** PostgreSQL enforces immutability on `memory_events` via trigger `trg_memory_events_append_only` (`BEFORE UPDATE OR DELETE`). Undoing a bad change closes erroneous slices as `REVERTED`, inserts new `ACTIVE` slices restoring prior state, and appends an `EVENT_REVERTED` compensating event.
* **Strict AI Isolation:** `GeminiClaimExtractor` (`app/services/extractor.py`) only parses natural language into structured `ClaimExtractionResponse` candidates (`committed = false`). Its `extraction_confidence` measures parsing certainty only—never source trust or factual truth.

---

## Frontend Pages (React + Vite + TypeScript)

| Route | Page | What It Does |
| --- | --- | --- |
| `/` | **Dashboard** | Plain-language overview, quick links, live counts, status breakdown, recent activity, and quarantine queue |
| `/memories` | **Memory Explorer** | Search stored facts and inspect versions, proof records, timeline events, and dependency links |
| `/claims` | **Claim Workspace** | Optional Step 1 Gemini extraction, Step 2 structured fact & evidence editor, dry-run preview, and save |
| `/impact` | **Impact Simulator** | Interactive dependency graph (`@xyflow/react`) showing direct and transitive downstream impact |
| `/timeline` | **Bitemporal Timeline** | 2D `World Time × Knowledge Time` chart and historical time-travel queries (`POST /memories/query-temporal`) |
| `/trust` | **Trust Ledger** | Inspect attached evidence provenance, correlation groups, and independent vs. copied reports |
| `/quarantine` | **Quarantine** | Review held claims and execute auditable `PROMOTE` or `DISMISS` decisions |
| `/events` | **Event History** | Inspect the append-only event log, before/after state snapshots, and dry-run/confirmed undo (rollback) |

---

## Project Structure

```text
MemoraX/
├── app/
│   ├── main.py                      # FastAPI app factory, CORS, and exception handlers
│   ├── config.py                    # Pydantic Settings loaded from .env / environment
│   ├── api/
│   │   ├── dependencies.py          # Container wiring (PostgresMemoryRepository / InMemoryMemoryRepository)
│   │   └── routes/                  # health, claims, memories, events, quarantine, demo
│   ├── db/
│   │   ├── session.py               # Lazy psycopg3 ConnectionPool + credential redaction
│   │   ├── migrate.py               # Advisory-locked SQL migration runner with SHA-256 verification
│   │   ├── seed_evaluator.py        # Guarded idempotent CLI seeder for PostgreSQL evaluator DB
│   │   └── migrations/              # 001_init_schema.sql, 002_seed_sources.sql, 003_event_immutability_trigger.sql
│   ├── models/schemas.py            # Authoritative Pydantic v2 domain and API contracts
│   ├── repositories/                # MemoryRepository protocol, InMemoryMemoryRepository, PostgresMemoryRepository
│   ├── scenarios/novapay_demo.py    # Deterministic 6-stage NovaPay end-to-end scenario
│   └── services/                    # context_engine, trust_engine, temporal_engine, impact_simulator,
│                                    # event_ledger, triage_kernel, quarantine_service, extractor
├── config/context_taxonomy.json     # Hierarchical context environment/scope definitions
├── frontend/                        # React 18 + TypeScript + Vite + Tailwind + @xyflow/react
├── tests/                           # Offline unit/API tests, evaluator seed tests, live Gemini & Postgres tests
├── .env.example                     # Safe configuration template
└── requirements.txt                 # Python dependencies
```

---

## Setup & Running Locally (Windows PowerShell)

### Prerequisites
* **Python 3.11+** (project virtualenv at `D:\MemoraX\.venv`)
* **Node.js & npm** (for the React + Vite frontend)
* **PostgreSQL 18+** (optional—only needed for persistent PostgreSQL mode)
* **Gemini API key** (optional—only needed for Step 1 AI claim extraction in Claim Workspace)

---

### Step 1 — Configure `.env`

Create `D:\MemoraX\.env` from `.env.example` (`.env` is gitignored; **never commit real API keys or database passwords**):

```env
REPOSITORY_BACKEND=postgres
DATABASE_URL=postgresql://memorax_app:<YOUR_PASSWORD>@localhost:5432/memorax
DB_POOL_MIN_SIZE=1
DB_POOL_MAX_SIZE=10

APP_ENV=development
LOG_LEVEL=INFO
CONTEXT_TAXONOMY_PATH=config/context_taxonomy.json

GEMINI_API_KEY=<YOUR_GEMINI_API_KEY>
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_TIMEOUT_SECONDS=20.0
GEMINI_MAX_RETRIES=2
GEMINI_CACHE_ENABLED=false

DEMO_MODE_ENABLED=false
EVALUATOR_SEED_ALLOWED=false
```

---

### Step 2 — Install Dependencies

```powershell
# Backend (if .venv is not yet set up)
cd D:\MemoraX
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Frontend
cd D:\MemoraX\frontend
npm install
```

---

### Step 3A — Initialize & Seed PostgreSQL (Recommended Evaluator Mode)

1. In PostgreSQL (e.g. via pgAdmin as `postgres`), create database `memorax`, role `memorax_app` with `LOGIN`, grant schema privileges, and install `uuid-ossp` inside `memorax`:
   ```sql
   CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
   ```
2. Run the SQL migrations (`001_init_schema.sql`, `002_seed_sources.sql`, `003_event_immutability_trigger.sql`):
   ```powershell
   cd D:\MemoraX
   .\.venv\Scripts\python.exe -m app.db.migrate
   ```
3. Seed the 6-stage NovaPay evaluator scenario (guarded and idempotent—skips safely if data already exists):
   ```powershell
   $env:EVALUATOR_SEED_ALLOWED='true'; .\.venv\Scripts\python.exe -m app.db.seed_evaluator
   ```
4. Start the FastAPI backend (with `REPOSITORY_BACKEND=postgres` in `.env`):
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

---

### Step 3B — Or Run in Temporary In-Memory Mode (No PostgreSQL Required)

```powershell
cd D:\MemoraX
$env:REPOSITORY_BACKEND='in_memory'; $env:DEMO_MODE_ENABLED='true'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

*(In `in_memory` + `DEMO_MODE_ENABLED=true` mode, you can also call `POST /demo/novapay/seed` with `{"max_step": 5}` or `{"max_step": 6}` and `POST /demo/reset`. Both demo routes are intentionally blocked with HTTP `403`/`409` in PostgreSQL mode.)*

---

### Step 4 — Start the React Frontend

Open a second PowerShell terminal:

```powershell
cd D:\MemoraX\frontend
npm run dev
```

### Application URLs
* **Frontend App:** `http://127.0.0.1:5173/`
* **Backend API:** `http://127.0.0.1:8000`
* **Health Check:** `http://127.0.0.1:8000/health`
* **Swagger API Docs:** `http://127.0.0.1:8000/docs`

---

## Built-In NovaPay Demo Scenario (6 Stages)

Seeding populates a realistic authentication-configuration story (`13` memory slices, `12` events, `11` evidence records, `7` sources, `3` dependency edges, `2` quarantined items):

1. **Nov 15:** Signed RFC establishes production `AuthService.auth_mode = RS256` (`HIGH` criticality) and `token_ttl = 15 minutes`, plus 3 downstream dependents (`PartnerWebhook`, `MobileGateway`, `ReportingService`).
2. **Nov 18:** Engineering update sets staging `AuthService.token_ttl = 24 hours` (`COEXIST` via disjoint context `{env: ["staging"]}`).
3. **Nov 22:** Unverified Slack rumor (`chat_slack`) + forwarded duplicate claim prod `auth_mode = opaque` → `REJECT` → `QUARANTINED`, with the forwarded copy flagged as correlated (`is_independent = false`).
4. **Dec 02:** Signed security audit + telemetry log confirm prod migrated to `opaque` retroactively effective **Nov 28** (pre-commit impact preview flags 2 direct + 1 transitive dependent `NEEDS_RECHECK`, and Knowledge Time splits `[Nov 15, Nov 28) = RS256` and `[Nov 28, ∞) = opaque`).
5. **Dec 03:** Controlled erroneous monitoring fixture (`oncall_alert_fixture`) updates prod `auth_mode` to `HS256`.
6. **Dec 04:** Dry-run rollback + confirmed `EVENT_REVERTED` compensating rollback marks `HS256` as `REVERTED`, restores `opaque` as a new `ACTIVE` revision, and keeps all original events intact.

---

## Verification & Testing Commands

```powershell
# 1. Backend offline suite (passes without needing PostgreSQL or Gemini)
cd D:\MemoraX
$env:REPOSITORY_BACKEND='in_memory'; .\.venv\Scripts\python.exe -m pytest

# 2. Guarded evaluator seeder tests
.\.venv\Scripts\python.exe -m pytest tests\test_evaluator_seed.py

# 3. Live Gemini extraction test (requires GEMINI_API_KEY in environment)
.\.venv\Scripts\python.exe -m pytest tests\test_gemini_live.py -v

# 4. Live PostgreSQL integration test (WARNING: truncates tables — use a dedicated TEST database only)
$env:MEMORAX_TEST_DATABASE_URL='postgresql://<user>:<pass>@localhost:5432/<test_db>'; .\.venv\Scripts\python.exe -m pytest tests\test_postgres_integration.py -v

# 5. Frontend TypeScript lint & production build
cd D:\MemoraX\frontend
npm run lint
npm run build
```
