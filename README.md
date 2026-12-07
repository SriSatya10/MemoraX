# MemoraX

**AI memory that knows what's still true.**

When new information conflicts with older knowledge, MemoraX deterministically decides whether to **replace** (`UPDATE`), **modify** (`MODIFY`), **keep both** (`COEXIST`), or **reject** (`REJECT` -> Quarantine) — while tracking real-world validity vs. AI knowledge time, flagging downstream dependencies, and keeping an append-only audit log with safe rollback.

---

## Problem Statement → Feature Mapping

| Hackathon Requirement | MemoraX Implementation | Primary Source File(s) |
| --- | --- | --- |
| **Memory Graph** | Directed dependency DAG (`DEPENDS_ON`, `DERIVED_FROM`, `VALIDATES`) with cycle rejection & blast-radius traversal | [impact_simulator.py](app/services/impact_simulator.py), [ImpactDependencyGraph.tsx](frontend/src/components/impact/ImpactDependencyGraph.tsx) |
| **Contradiction Engine** | Deterministic 5-way engine (`CREATE`, `UPDATE`, `MODIFY` refinement/additive, `COEXIST`, `REJECT`) | [triage_kernel.py](app/services/triage_kernel.py), [predicate_registry.json](config/predicate_registry.json) |
| **Canonicalization** | Subject & predicate normalization + alias unification prior to conflict lookup | [canonicalizer.py](app/services/canonicalizer.py), [entity_aliases.json](config/entity_aliases.json) |
| **Temporal Reasoning** | Dual-clock bitemporal intervals (`valid_from/to` × `tx_from/to`) & Knowledge Lag diffing | [temporal_engine.py](app/services/temporal_engine.py), [BitemporalMatrixView.tsx](frontend/src/components/timeline/BitemporalMatrixView.tsx) |
| **Provenance Tracker** | Append-only evidence records, correlation group deduplication, independent group counts | [trust_engine.py](app/services/trust_engine.py), [TrustLedgerPage.tsx](frontend/src/pages/TrustLedgerPage.tsx) |
| **Confidence & Trust Gating** | Illustrative source priors × evidence type weights, high-impact verification gate, optional noisy-OR | [trust_engine.py](app/services/trust_engine.py), [QuarantinePage.tsx](frontend/src/pages/QuarantinePage.tsx) |
| **Context Isolation** | 3-way scope classifier (`DISJOINT` / `OVERLAPPING` / `UNKNOWN`) preventing prod/staging leakage | [context_engine.py](app/services/context_engine.py), [context_taxonomy.json](config/context_taxonomy.json) |
| **Dependency Cascade** | Post-commit `NEEDS_REVIEW` cascade + `DEPENDENCY_FLAGGED` ledger events + rollback cleanup | [triage_kernel.py](app/services/triage_kernel.py), [event_ledger.py](app/services/event_ledger.py) |
| **Context-Aware Retrieval** | `POST /retrieve` returning ranked current answers, history, conflicts, provenance & `stale_dependency` | [retrieval_service.py](app/services/retrieval_service.py), [AskPage.tsx](frontend/src/pages/AskPage.tsx) |
| **Conflicting-Info Demos** | 10-step **Server A Python** conflict walkthrough (`POST /demo/python/seed`) + **NovaPay** scenario | [server_python_demo.py](app/scenarios/server_python_demo.py), [DemoPage.tsx](frontend/src/pages/DemoPage.tsx) |

---

## Ingestion & Governance Pipeline

```mermaid
flowchart LR
    A["1. Read-Only Extraction (Optional Gemini / Manual)"] --> B["2. Canonicalize Subject & Predicate"]
    B --> C["3. Classify Context (DISJOINT / OVERLAPPING / UNKNOWN)"]
    C --> D["4. Trust Gate & Correlated-Duplicate Check"]
    D -->|"REJECT"| Q["Quarantine (Needs Review)"]
    D -->|"CREATE / COEXIST / UPDATE / MODIFY"| E["5. Read-Only Impact Preview"]
    E --> F["6. Bitemporal Slice Write & Cascade Flags"]
    F --> G["7. Append-Only Event Ledger (Safe Rollback)"]
```

---

## Evaluation Results

Evaluated offline across **43 labeled conflict cases** via [`eval/run_eval.py`](eval/run_eval.py) — split into the original 32 core cases ([conflict_cases.json](eval/conflict_cases.json)) and 11 out-of-sample adversarial cases ([adversarial_cases.json](eval/adversarial_cases.json)) (see [EVAL_RESULTS.md](EVAL_RESULTS.md)):

| Suite | Cases | Passed | Accuracy |
| --- | ---: | ---: | ---: |
| **Core cases** (`eval/conflict_cases.json`) | 32 | 32 | **100.0%** |
| **Adversarial cases** (`eval/adversarial_cases.json`) | 11 | 10 | **90.9%** |
| **Combined total** | **43** | **42** | **97.7%** |

Core breakdown (`32 / 32`): `CREATE` (3), `UPDATE` (7), `MODIFY` (7), `COEXIST` (5), `REJECT` (10) — 100.0% precision and recall per class.
Adversarial breakdown (`10 / 11`): probes alias boundaries, `3.1 -> 3.12` refinement false positives, duplicate `MANY` entries, high-trust margin rejections, high-impact gating, ambiguous scoped+global conflicts, already-expired `valid_to`, multi-slice retroactive overlap, whitespace/case no-ops, and low-trust agreement (`A04` honestly fails because `TriageKernel` enforces the minimum source confidence floor of `0.50` even when a low-trust source agrees with an existing active claim).

### Evaluation Scope and Limitations

- **Deterministic rule engine, not a learned model:** Both suites test the deterministic rule logic in [`TriageKernel`](app/services/triage_kernel.py), `TemporalEngine`, `ContextEngine`, and `TrustEngine` over structured `ClaimInput` payloads. They do not measure statistical ML generalization.
- **Reducing in-sample bias:** The original 32 `conflict_cases.json` scenarios were authored alongside the triage rules and therefore score 100%. The separate 11-case `adversarial_cases.json` suite was written independently from intended semantics to expose edge-case trade-offs and bugs without tuning expectations after the fact.
- **Extraction evaluated separately:** Free-text extraction via [`GeminiClaimExtractor`](app/services/extractor.py) is strictly read-only and is evaluated independently from this deterministic triage benchmark.

---

## 60-Second Quick Start

### Option A: One-Command Docker Demo *(No API keys or database setup needed)*

```bash
docker compose -f docker-compose.demo.yml up --build
```

Then open **`http://localhost:5173`** and click **Watch the 60-second demo**.

### Option B: Local Development (macOS / Linux & Windows PowerShell)

#### 1. Install Dependencies

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd frontend && npm install && cd ..
```

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm install
cd ..
```

#### 2. Run in In-Memory Demo Mode (Fastest, Zero Postgres Needed)

**macOS / Linux (`make`):**
```bash
make test    # run all backend tests
make eval    # run 32-case conflict evaluation benchmark -> EVAL_RESULTS.md
```

Or launch backend + frontend locally:

**Terminal 1 (Backend):**
```bash
# macOS / Linux
REPOSITORY_BACKEND=in_memory DEMO_MODE_ENABLED=true uvicorn app.main:app --host 127.0.0.1 --port 8000
```
```powershell
# Windows PowerShell
$env:REPOSITORY_BACKEND='in_memory'; $env:DEMO_MODE_ENABLED='true'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 (Frontend):**
```bash
cd frontend
npm run dev
```

Open **`http://127.0.0.1:5173/`** (API docs at `http://127.0.0.1:8000/docs`).

### Option C: Full PostgreSQL Stack via Docker Compose

```bash
docker compose up --build
```

Runs PostgreSQL 16, applies SQL migrations (`app/db/migrations/001`–`005`), starts FastAPI on `:8000`, and serves the frontend on `:5173`.

---

## Design Decisions

1. **Why Deterministic Triage Instead of Letting an LLM Decide?**
   LLMs (optional Gemini in [extractor.py](app/services/extractor.py)) are strictly read-only text parsers. Every `CREATE`, `UPDATE`, `MODIFY`, `COEXIST`, and `REJECT` decision is computed deterministically in [`TriageKernel`](app/services/triage_kernel.py) from configurable source priors, predicate cardinality, and context rules — guaranteeing auditability, zero hallucinated overwrites, and full offline functionality without paid API calls.
2. **Why Bitemporal Intervals (`valid_time` × `tx_time`)?**
   Real systems discover facts late (e.g., an audit reveals a Python migration happened two days earlier). Half-open `[valid_from, valid_to)` × `[tx_from, tx_to)` slices let operators time-travel across *what was true* vs. *what the AI knew at the time* (`compare_knowledge_lag`) without mutating historical snapshots.
3. **Why Quarantine Instead of Silent Drop or Blind Overwrite?**
   Unverified chat rumors, correlated forwards, and context-ambiguous notes (`UNKNOWN` scope) are held as `QUARANTINED` records in **Needs Review** rather than dropped or allowed to corrupt production memory — preserving every disputed claim for human triage and retrieval conflict warnings.

---

## Screenshots

### Home Hero & Four Outcomes (`/`)
![MemoraX Home Page showing pitch and four conflict outcomes](docs/screenshots/home.png)

### 10-Step Interactive Demo (`/demo`, Step 3)
![Server A Python Demo Step 3 showing Replaced outcome and dependency cascade warning](docs/screenshots/demo-step3.png)

### Ask Memory with Provenance, History & Conflicts (`/ask`)
![Ask Memory showing current Python 3.12.4 answer, confidence bar, provenance, expanded history, and held Slack conflicts](docs/screenshots/ask.png)

### Bitemporal Time Travel Map (`/advanced/timeline`)
![Time Travel two-clock bitemporal timeline map across World Time and Knowledge Time](docs/screenshots/time-travel.png)
