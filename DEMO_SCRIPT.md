# MemoraX — Hackathon Demo Script & Judge Q&A Prep

> **Presenter quick rule:** Keep `REPOSITORY_BACKEND=in_memory` and `DEMO_MODE_ENABLED=true` active for live demos, speak in plain outcomes (**Replace**, **Modify**, **Keep both**, **Reject**), and keep the **Simple** mode toggle selected during the main 3-minute walkthrough.

---

## 1. The 3-Minute Live Demo Script

| Time | What to Click / Open | What to Say (Spoken Script) |
| :--- | :--- | :--- |
| **0:00–0:20** | Open Home page (`/`) | "AI agents fail when memory goes stale, holds clashing claims, or trusts repeated rumors. MemoraX is AI memory that knows what's still true. When new facts clash with old ones, MemoraX decides whether to replace, modify, keep both, or reject, and explains why cleanly." |
| **0:20–0:40** | Point to the **Four clear outcomes** cards on `/` | "Every incoming claim hits one of four clear outcomes. Replace swaps old facts while keeping older versions as history. Modify refines a value or adds to a list. Keep both separates environments cleanly. Reject holds low-trust or vague claims in review." |
| **0:40–0:50** | Click **Watch the 60-second demo** (`/demo`) → **Step 1** | "In Step 1, a senior engineer records that Server A runs Python 3.10 in production. MemoraX saves it as active and normalizes naming aliases." |
| **0:50–0:58** | Click **Next** → **Step 2** | "Next, our architecture spec links the billing service to Server A in the memory graph, tracking that downstream dependency before any future changes." |
| **0:58–1:10** | Click **Next** → **Step 3** | "In Step 3, telemetry logs an upgrade to Python 3.12. MemoraX matches the alias, replaces 3.10, keeps 3.10 as history, and flags the billing service." |
| **1:10–1:20** | Click **Next** → **Step 4** | "Now an unverified Slack rumor claims Server A still runs 3.10. Checking provenance and trust rules, MemoraX rejects the rumor and holds it in review." |
| **1:20–1:32** | Click **Next** → **Step 5** | "Next, a teammate forwards that exact same rumor. Our provenance tracker flags the correlated evidence, rejects it, and refuses to count it as second proof." |
| **1:32–1:42** | Click **Next** → **Step 6** | "In Step 6, an engineer reports Staging Server A runs Python 3.11. Context isolation keeps both staging and production active together with zero overlap." |
| **1:42–1:52** | Click **Next** → **Step 7** | "In Step 7, telemetry reports the exact patch Python 3.12.4. Since that strictly narrows 3.12 without contradicting it, MemoraX chooses modify as a refinement on the same record." |
| **1:52–2:03** | Click **Next** → **Step 8** | "In Step 8, an engineer adds that legacy cron jobs still need Python 3.10. MemoraX uses additive modify to store 3.12.4 and 3.10 together." |
| **2:03–2:15** | Click **Next** → **Step 9** | "Later, a signed audit finds the 3.12 upgrade actually happened two days earlier. MemoraX applies a retroactive bitemporal correction while still preserving what it previously believed." |
| **2:15–2:25** | Click **Next** → **Step 10** | "Finally, a read-only query runs as-of retrieval across three dates: eight days ago returns 3.10, six days ago returns corrected 3.12, and today returns 3.12.4." |
| **2:25–2:50** | Click **Try Ask Memory yourself** (`/ask`) → keep **Production (prod)** → click **Ask Memory** *(optional: toggle to **Staging (staging)**)* | "Now let's ask MemoraX directly: What Python version does Server A run in Production? We get 3.12.4 with verified trust and source proof. History shows 3.10 and 3.12, the conflict banner warns about the held Slack rumors, and Staging still keeps 3.11 completely separate." |
| **2:50–3:00** | Stay on `/ask` or return briefly to `/` | "Vector search just guesses from snippets. MemoraX governs facts across conflicts, context, provenance, and time. Happy to show the graph or time-travel view next." |

### Timing Tips
- **Target length & pace:** About **402 words** spoken total — aim for **about 140 words per minute** so you finish cleanly under 3:00.
- **If running long:** Merge Steps 4 and 5, and Steps 7 and 8, into one sentence each if running long ("two copies of the same Slack rumor are rejected as correlated duplicates"; "3.12.4 refines the version, and cron 3.10 merges additively"). Do not rush Step 9 (retroactive audit) or `/ask`.
- **If running 60 seconds short on time:** Skip toggling **Staging** live on `/ask` (mention Step 6 already proved 3.11 stays isolated) and use **Autoplay** across Steps 3–8 while narrating the badges.
- **If the live app fails or hangs:** Switch straight to the pre-captured screenshots or recorded video of `/`, `/demo` (Step 3, Step 9, Step 10), and `/ask`, and narrate the exact same script above.

---

## 2. Requirement-to-Evidence Map

| Hackathon Spec Requirement | Where the Judge Can See It in the Demo | File(s) in the Repo |
| :--- | :--- | :--- |
| **Memory Graph** | `/demo` Step 2 (`billing_service -> server_a.runtime`) and **Advanced → What Will Break?** (`/advanced/impact`) interactive node graph | [`app/services/impact_simulator.py`](app/services/impact_simulator.py), [`frontend/src/components/impact/ImpactDependencyGraph.tsx`](frontend/src/components/impact/ImpactDependencyGraph.tsx) |
| **Contradiction Engine** (`replace / modify / coexist / reject`) | `/` outcome cards and `/demo` Steps 3 (`UPDATE`), 4 (`REJECT`), 6 (`COEXIST`), 7 (`MODIFY` refinement), 8 (`MODIFY` additive) | [`app/services/triage_kernel.py`](app/services/triage_kernel.py), [`config/predicate_registry.json`](config/predicate_registry.json), [`config/entity_aliases.json`](config/entity_aliases.json) |
| **Temporal Reasoning System** | `/demo` Steps 3, 7, 9 (retroactive correction + `KnowledgeLagDiff`), Step 10 (3 as-of snapshots), and **Advanced → Time Travel** (`/advanced/timeline`) | [`app/services/temporal_engine.py`](app/services/temporal_engine.py), [`frontend/src/components/timeline/BitemporalMatrixView.tsx`](frontend/src/components/timeline/BitemporalMatrixView.tsx) |
| **Provenance Tracker** | `/demo` Steps 4 & 5 (`correlation_group_id` duplicate detection), `/ask` source attribution, and **Advanced → Source Trust** (`/advanced/trust`) | [`app/services/trust_engine.py`](app/services/trust_engine.py), [`frontend/src/pages/TrustLedgerPage.tsx`](frontend/src/pages/TrustLedgerPage.tsx) |
| **Confidence** | `/demo` trust percentage badge & trust gate rejection (`0.35 × 0.65 = 0.2275 < 0.50`), `/ask` confidence bar | [`app/services/trust_engine.py`](app/services/trust_engine.py), [`app/api/dependencies.py`](app/api/dependencies.py) |
| **Context** | `/demo` Step 6 (`env: staging` coexisting with `env: prod`), `/ask` environment selector (`prod` vs `staging`), unknown scope rejection in `ClaimWorkspace` | [`app/services/context_engine.py`](app/services/context_engine.py), [`config/context_taxonomy.json`](config/context_taxonomy.json) |
| **Dependencies** | `/demo` Step 2 wiring, Step 3 flagging `billing_service` (`NEEDS_REVIEW`), `/ask` amber `stale_dependency` warning (`billing_service` query), `/advanced/impact` preview | [`app/services/impact_simulator.py`](app/services/impact_simulator.py), [`app/services/triage_kernel.py`](app/services/triage_kernel.py) |
| **Context-Aware Retrieval** | `/demo` Step 10 (`step_kind="QUERY"`) and `/ask` (`POST /retrieve` returning ranked current answers, history, conflicts, provenance, and dependency counts) | [`app/services/retrieval_service.py`](app/services/retrieval_service.py), [`frontend/src/pages/AskPage.tsx`](frontend/src/pages/AskPage.tsx) |
| **Conflicting-Info Demo** | `/demo` end-to-end 10-step Server A Python walkthrough (`POST /demo/python/seed`) plus optional NovaPay fallback scenario (`POST /demo/novapay/seed`) | [`app/scenarios/server_python_demo.py`](app/scenarios/server_python_demo.py), [`frontend/src/pages/DemoPage.tsx`](frontend/src/pages/DemoPage.tsx) |

---

## 3. Four Differentiators (30 Seconds Each)

### 1. Bitemporal Time (World Time vs. Knowledge Time) + Retroactive Correction
Most memory stores only track `created_at` or overwrite rows in place. MemoraX tracks every fact as a half-open `[valid_from, valid_to) × [tx_from, tx_to)` box in `TemporalEngine`. When a security audit learns days later that Python was already `3.12` earlier in the week (Demo Step 9), MemoraX closes the old knowledge interval (`tx_to = tx_now`) and writes corrected slices instead of mutating history — so `compare_knowledge_lag` can show both what was *actually true* on a date and what the AI *believed* before the audit arrived.

### 2. Gemini Is Extraction-Only; All Decisions Stay Deterministic & Auditable
When `GEMINI_API_KEY` is configured, `GeminiClaimExtractor` (`app/services/extractor.py`) is strictly read-only with zero repository or write access: it extracts structured candidate triples and nothing else. Every `CREATE`, `UPDATE`, `MODIFY`, `COEXIST`, and `REJECT` choice is executed deterministically by `TriageKernel`, `ContextEngine`, `TrustEngine`, and `TemporalEngine` with explicit reason codes and explanations — meaning identical inputs produce identical decisions offline with zero API keys required.

### 3. Correlated-Evidence Detection (Forwarded Rumors Aren't Independent Proof)
If one engineer posts an unverified Slack claim and three teammates forward it, naive voting treats that as 4 confirmations. `detect_correlated_evidence()` in `trust_engine.py` tracks `origin_ref`, `correlation_group_id`, and `author_id` against a canonicalized claim SHA-256 fingerprint (`compute_claim_fingerprint`). Correlated copies are marked `is_independent=False` so they never inflate `independent_groups_count` or optional noisy-OR confidence.

### 4. Append-Only Event Ledger with Compensating Rollback
Every committed memory change writes an immutable, gap-free `seq_no` entry in `EventLedger` (`app/services/event_ledger.py`) with `before_state` and `after_state` snapshots. Calling rollback never deletes or mutates past rows: it appends a compensating `EVENT_REVERTED` event, closes the erroneous slice as `REVERTED`, restores the prior accepted slices as new open-transaction records, blocks unsafe rollbacks if a newer mutating event intervened, and clears `needs_review` flags created by the reverted change.

---

## 4. Judge Q&A Prep

1. **What doesn't it do yet? What are its real limitations?**
   Four honest limits are visible in the repo today. First, in adversarial case `A04`, a low-trust Slack message *agreeing* with an active `official_rfc` fact is quarantined (`INSUFFICIENT_SOURCE_CONFIDENCE`) instead of attaching supporting evidence, because `trust_engine.py` enforces the `0.50` confidence floor before checking agreement. Second, entity and predicate aliases (`config/entity_aliases.json`, `config/predicate_registry.json`) are explicitly configured rather than learned automatically. Third, the 6 default source reliability priors (`0.95` audit down to `0.35` Slack) are illustrative priors, not calibrated probabilities. Fourth, our offline evaluation measures the deterministic triage engine over structured claims, not Gemini's free-text extraction accuracy.

2. **Why use deterministic rules instead of an LLM to decide conflicts?**
   Prompting an LLM to arbitrate updates makes conflict handling non-deterministic, opaque, and dependent on paid network calls. By keeping Gemini strictly read-only for text extraction and running all 5-way decisions in `TriageKernel`, every replacement, refinement, quarantine, and cascade warning is reproducible, testable (`129` offline tests), and explainable field-by-field (`TriageExplanation`). You can always inspect *why* a fact won or got quarantined.

3. **How does it handle two high-trust sources that disagree?**
   When an incoming claim overlaps in context and time with an active memory, `assess_incoming_trust()` checks source confidence and a margin (`0.05` normally, `0.15` for `criticality="HIGH"`). High-authority verified specs or logs (`>= 0.85`, i.e., `SIGNED_SPEC` or `DIRECT_LOG`) can supersede within that tolerance margin; otherwise, if the incoming claim doesn't clear the margin (like `telemetry_log` at `0.855` vs. `security_audit` at `0.95` in adversarial case `A05`), it fails with `INSUFFICIENT_TRUST_VS_ACTIVE` and is saved as `QUARANTINED` for human review rather than silently overwriting the stronger record.

4. **How is this different from RAG or vector memory?**
   Vector memory embeds text chunks and retrieves by semantic similarity, so outdated notes (`3.10`), environment-specific rules (`staging: 3.11`), and forwarded Slack rumors all compete in top-K similarity with no concept of contradiction or validity windows. MemoraX resolves conflicts *at write time* on canonical `(subject, predicate, context)` lineages, tracks two timelines, detects correlated duplicates, and returns one ranked current answer alongside history, held conflicts, and `stale_dependency` warnings.

5. **What does the 97.7% evaluation score actually measure?**
   It runs `eval/run_eval.py` offline over structured `ClaimInput` payloads using `InMemoryMemoryRepository` and `TriageKernel` (zero LLM calls). Broken down honestly: the 32 **core cases** in `eval/conflict_cases.json` were written alongside the rules and pass at **32/32 (100.0%)**; the 11 **adversarial cases** in `eval/adversarial_cases.json` were written independently to probe weaknesses and pass at **10/11 (90.9%)**, giving **42/43 (97.7%)** combined. Writing the adversarial suite also exposed a real bug (`A08`, where already-expired claims with `valid_to <= observed_at` were returned as `ACTIVE` instead of `SUPERSEDED`), which we fixed while leaving `A04` documented as an honest trade-off.

6. **How does MemoraX scale? What does the storage layer do today?**
   MemoraX supports a clean repository abstraction (`MemoryRepository`) with both an `InMemoryMemoryRepository` (for fast demos and CI) and a `PostgresMemoryRepository` backed by `psycopg_pool` and 5 SQL migrations (`001`–`005`). Right now, `TriageKernel.ingest` and `RetrievalService.retrieve` fetch open-transaction records and canonicalize/filter in Python (`find_memories(open_tx_only=True)`), which works well for small-to-medium agent workspaces. For millions of facts, we would push canonical indexes and bitemporal range predicates down into Postgres SQL/GIST indexes — verify specific latency targets before presenting benchmarks, as no load test is in the repo.

7. **What happens if the exact same fact arrives from two unrelated sources?**
   In `TriageKernel` Path `2B-i`, when an incoming claim matches the existing canonical `(subject, predicate)`, overlaps in context, and carries an equivalent value (case/whitespace normalized, or an already-present `MANY` value), MemoraX does *not* duplicate the memory slice. As long as the new source passes the `0.50` trust floor, it attaches a new `EvidenceRecord` with `is_independent=True` (since `origin_ref`, `correlation_group_id`, and `author_id` are distinct), appends an `UPDATE` ledger event (`EVIDENCE_ATTACHED_NO_VALUE_CHANGE`), and increments the source's provenance support.

8. **How do you handle a fact that was true in the past, but we only learned about it later?**
   That is the exact purpose of Demo Step 9 (`apply_bitemporal_correction` in `TemporalEngine`). A claim arrives with `valid_from` and `valid_to` in the past and `observed_at` today: MemoraX closes existing open-transaction slices covering that interval by setting `tx_to = tx_now`, inserts corrected slices for `[valid_from, valid_to)` with `tx_from = tx_now`, and preserves the old belief at earlier `tx_time` values so historical audits stay intact.

9. **Why quarantine low-trust claims instead of just dropping them?**
   Silently dropping claims loses auditability and hides potential emerging issues (for example, when multiple genuinely independent engineers start seeing an anomaly in chat). Storing them as `QUARANTINED` keeps `ACTIVE` answers completely clean while surfacing `"conflicting claim waiting for review"` banners in `/ask` and giving humans an explicit Approve / Reject workflow in **Needs Review** (`/advanced/review`).

10. **How do you prevent phrasing differences like `"Server A"` vs. `"srv-a"` or `"python_version"` vs. `"runtime"` from hiding contradictions?**
    `canonicalizer.py` normalizes identifiers (trimming, lowercasing, collapsing separators) and maps aliases via `config/entity_aliases.json` and `config/predicate_registry.json` *before* fingerprinting, lineage lookup, dependency wiring, and retrieval. Original strings are preserved in `raw_statement`, while both raw and canonical identifiers are exposed in `TriageExplanation`.

11. **What happens if someone ingests a claim without saying which environment or scope it applies to?**
    `ContextEngine` classifies comparisons between `UNSPECIFIED` scope and an existing scoped memory (such as `env: ["prod"]`) as `UNKNOWN` (`UNSPECIFIED_CONTEXT` or `AMBIGUOUS_MISSING_KEYS`). Rather than guessing that a global or prod override was intended, `TriageKernel` rejects it into `QUARANTINED` (`AMBIGUOUS_CONTEXT`) so unscoped notes never silently clobber production rules.

12. **Can an operator undo a bad update or accidental overwrite?**
    Yes. `EventLedger.rollback_event()` executes a compensating rollback inside a single repository transaction: it verifies the target event is mutating and has no newer un-reverted mutating event on the same lineage, marks the erroneous open slice `REVERTED` (closing `tx_to`), restores the prior slices from `before_state`, writes an `EVENT_REVERTED` event, and clears `needs_review` flags triggered by the reverted change.

13. **Does MemoraX require internet access or a paid Gemini API key to run?**
    No. With `REPOSITORY_BACKEND=in_memory` and `DEMO_MODE_ENABLED=true`, the full backend, React UI, 10-step Python demo, NovaPay demo, all 129 offline tests, and all 43 evaluation cases run locally with zero external API keys or database servers. `GeminiClaimExtractor` is strictly optional for parsing unstructured free text in `/extract` and query parsing in `/retrieve`.

14. **Do downstream dependencies automatically change their values when an upstream fact updates?**
    No — intentionally never. `DependencyImpactSimulator` maps declared `DEPENDS_ON`, `DERIVED_FROM`, and `VALIDATES` edges in a cycle-free NetworkX `DiGraph`. When an upstream memory changes, MemoraX computes the blast radius, requires `confirm_high_impact=True` when high-impact updates fire, flags downstream memories with `needs_review=True`, and emits `stale_dependency` warnings during retrieval so a human reviews what actually needs updating.

15. **What would you build next after the hackathon?**
    Three immediate priorities: first, allow trusted-agreement corroboration or configurable low-trust confirmation attachment so `A04` attaches non-overwriting supporting evidence without corrupting active claims; second, push canonicalization indexes and bitemporal interval queries into Postgres SQL for larger scale; and third, build a labeled natural-language extraction benchmark to evaluate `GeminiClaimExtractor` end-to-end alongside the deterministic triage suite.

---

## 5. Backup Plan

### Pre-Demo Setup Commands
- **Fastest zero-DB Docker demo** (from [`docker-compose.demo.yml`](docker-compose.demo.yml)):
  ```bash
  docker compose -f docker-compose.demo.yml up --build
  ```
  Open `http://localhost:5173` (API on `:8000`).
- **Local PowerShell fallback (no Docker required, Windows):**
  - Terminal 1 (Backend):
    ```powershell
    $env:REPOSITORY_BACKEND='in_memory'; $env:DEMO_MODE_ENABLED='true'; .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    ```
  - Terminal 2 (Frontend):
    ```powershell
    cd frontend
    npm run dev
    ```
  Open `http://127.0.0.1:5173/`.
- **Local macOS / Linux fallback (`bash`):**
  - Terminal 1: `REPOSITORY_BACKEND=in_memory DEMO_MODE_ENABLED=true uvicorn app.main:app --host 127.0.0.1 --port 8000`
  - Terminal 2: `cd frontend && npm run dev`

### Reset Between Runs
- In the UI on `/demo`, click **Reset demo** (top right) — this calls `POST /demo/reset` and re-seeds the 10-step Python scenario cleanly with relative UTC timestamps.
- Or via terminal: `curl -X POST http://127.0.0.1:8000/demo/reset` followed by visiting `/demo`.

### If Docker or Network Fails
1. Use the demo compose file `docker-compose.demo.yml` (`docker compose -f docker-compose.demo.yml up --build`) — it runs in-memory and needs no database. Do **not** run plain `docker compose up` (`docker-compose.yml`), which starts PostgreSQL and should not be used for the live demo. If Docker itself fails, use the local in-memory commands listed above (`REPOSITORY_BACKEND=in_memory` and `DEMO_MODE_ENABLED=true`).
2. Leave `GEMINI_API_KEY` unset; nothing in the demo, `/ask`, `/add`, or evaluation needs network access or Gemini.
3. Verify health quickly before stepping on stage: `http://127.0.0.1:8000/health` returns `{"status": "ok"}`.

### Screenshot / Video Fallback Narration
- Keep 5 pre-taken screenshots ready (or a 90-second screen recording):
  1. **Home (`/`)** — point out the 1-line pitch and the 4 outcome cards (**Replace**, **Modify**, **Keep both**, **Reject**).
  2. **`/demo` Step 3** — telemetry `UPDATE` (`3.10` → `3.12`) + `billing_service` flagged for review.
  3. **`/demo` Step 5** — forwarded Slack rumor caught as `CORRELATED` duplicate & quarantined.
  4. **`/demo` Step 9 & Step 10** — retroactive audit diff (`KnowledgeLagDiff`) and the 3 snapshot cards (`3.10`, `3.12`, `3.12.4`).
  5. **`/ask`** — `Server A` in `prod` showing `3.12.4`, confidence bar, expanded History, and red unresolved-conflicts banner.

---

## 6. One-Page Cheat Sheet

### Four Outcomes
- **Replace (`UPDATE`):** Newer verified fact supersedes old slice (`3.10` → `3.12`), keeping old slice as history.
- **Modify (`MODIFY`):** Strict version refinement (`3.12` → `3.12.4`) or multi-value list addition (`3.12.4, 3.10`) without breaking lineage.
- **Keep both (`COEXIST`):** Disjoint scopes stay active together (`prod: 3.12` and `staging: 3.11`).
- **Reject (`REJECT` → `QUARANTINED`):** Low-trust rumors, correlated forwards, margin conflicts, or unknown scopes go to **Needs Review**.

### The 10 Demo Steps (One Line Each)
1. **Baseline (`CREATE`):** `senior_engineer` records `Server A` (`server_a.runtime`) = `3.10` in `prod`.
2. **Dependency (`CREATE`):** `official_rfc` wires `billing_service.dependencies` → `server_a.runtime` (`DEPENDS_ON`).
3. **Migration (`UPDATE`):** `telemetry_log` updates `srv-a` to `3.12`; `3.10` becomes history and `billing_service` flags `NEEDS_REVIEW`.
4. **Rumor (`REJECT`):** Low-trust `chat_slack` claim (`3.10`) fails confidence floor and is quarantined.
5. **Forwarded copy (`REJECT` + `CORRELATED`):** Second Slack forward shares `correlation_group_id` and gets zero independence weight.
6. **Staging (`COEXIST`):** `senior_engineer` adds `env: staging` = `3.11` cleanly alongside `prod`.
7. **Patch refinement (`MODIFY / REFINEMENT`):** Telemetry narrows `3.12` → `3.12.4` on the same lineage.
8. **Legacy cron (`MODIFY / ADDITIVE`):** Engineer adds `3.10` via alias `cron_runtimes` (`supported_runtimes` → `"3.12.4, 3.10"`).
9. **Retroactive audit (`UPDATE` + `KnowledgeLagDiff`):** Signed audit moves the `3.12` migration 2 days earlier in world time without erasing past knowledge snapshots.
10. **Three-date retrieval (`QUERY`):** As-of queries return `3.10` (8d ago), `3.12` (6d ago corrected), and `3.12.4` (now) with history + held conflicts.

### Three Numbers to Remember
- **`129` tests passing** (`pytest -q -m "not postgres and not gemini"`: `129 passed, 2 deselected`)
- **`97.7%` combined eval accuracy** (`42/43` cases: **`100.0%` [32/32]** core + **`90.9%` [10/11]** adversarial, with `A04` honestly documented)
- **`10` demo steps** (walking through all 5 conflict outcomes, canonicalization, dependencies, bitemporal time, and as-of retrieval)
