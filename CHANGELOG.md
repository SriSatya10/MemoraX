# Changelog

Summary of the Phase A (Backend), Phase B (Frontend Simplification), and Phase C (Packaging) upgrades applied to MemoraX.

## Phase A — Backend

- **Task 1 — `MODIFY` Decision (`REFINEMENT` & `ADDITIVE`):**
  - Added `IngestionDecision.MODIFY` and `EventType.MEMORY_MODIFIED` in `app/models/schemas.py` plus migration `app/db/migrations/004_add_modify_decision.sql`.
  - Added `config/predicate_registry.json` and `app/services/predicate_registry.py` (`ONE` / `MANY` cardinality, strict version/hierarchy refinement, additive union merge).
  - Updated `app/services/triage_kernel.py` and `app/services/event_ledger.py` to support deterministic `MODIFY`, explanation metadata (`modify_subtype`, `modify_reason`, `refined_from_memory_id`), and compensating rollback.
  - Added tests in `tests/test_modify_decision.py` and updated frontend badges/types (`MODIFY` in purple).
- **Task 2 — Subject & Predicate Canonicalization:**
  - Added `config/entity_aliases.json` and pure functions `canonicalize_subject()` and `canonicalize_predicate()` in `app/services/canonicalizer.py`.
  - Wired canonicalization before fingerprinting and lineage lookup in `TriageKernel.ingest`, `_wire_dependencies`, `TemporalEngine`, `GET /memories`, and `GeminiClaimExtractor` while keeping raw text and exposing raw vs. canonical names in `TriageExplanation`.
  - Added tests in `tests/test_canonicalizer.py`.
- **Task 3 — Context-Aware Retrieval (`POST /retrieve`):**
  - Created `app/services/retrieval_service.py` and `app/api/routes/retrieve.py` (`POST /retrieve`), wired into `MemoraXContainer` (`app/api/dependencies.py`) and `app/main.py`.
  - Added deterministic context-tier -> confidence -> recency ranking with documented weights, context isolation, `include_historical`, `include_conflicts`, provenance & dependency counts, free-text query resolution, and optional Gemini query parsing with offline graceful fallback.
  - Added tests in `tests/test_retrieve.py`.
- **Task 4 — Post-Commit Dependency Cascade:**
  - Added `MemoryRecord.needs_review` (`bool`), `EventType.DEPENDENCY_FLAGGED`, migration `app/db/migrations/005_add_needs_review_cascade.sql`, and `MemoryRepository.set_needs_review()` across `base.py`, `in_memory.py`, and `postgres.py`.
  - Updated `TriageKernel` to mark direct and transitive dependents `needs_review=True` and log one `DEPENDENCY_FLAGGED` ledger event per flagged dependent on committed `UPDATE`/`MODIFY`.
  - Exposed `stale_dependency` warnings in `/retrieve` and `NEEDS_REVIEW` badges/banners in `MemoryExplorerPage.tsx`; updated `EventLedger.rollback_event` to clear `needs_review` flags caused by the reverted event.
  - Added tests in `tests/test_dependency_cascade.py`.
- **Task 5 — Spec Example Demo (`server_python_demo.py`):**
  - Created the 10-step reproducible Server A Python runtime scenario (`app/scenarios/server_python_demo.py`) covering `CREATE`, dependency link, verified `UPDATE` + `NEEDS_REVIEW` cascade, Slack rumor `REJECT`, forwarded `CORRELATED` rumor, staging `COEXIST`, `MODIFY (REFINEMENT)`, `MODIFY (ADDITIVE)`, retroactive audit + `compare_knowledge_lag`, and 3-date retrieval.
  - Added `POST /demo/python/seed` in `app/api/routes/demo.py` and E2E tests in `tests/test_server_python_demo.py`.
- **Task 6 — Conflict Evaluation Harness:**
  - Added 32 labeled cases in `eval/conflict_cases.json`, runner `eval/run_eval.py`, generated `EVAL_RESULTS.md` (32/32 passed, 100.0% accuracy), and `tests/test_eval_cases.py`.

## Phase B — Frontend Simplification

- **Task 7 — Landing Page (`/`):** Created `frontend/src/pages/HomePage.tsx` with plain-English hero, primary `"Watch the 60-second demo"` / `"Try it yourself"` CTAs, 4 outcome cards, and live status strip; moved old Dashboard to `/advanced/overview`.
- **Task 8 — Simplified Navigation & Glossary:** Updated `AppShell.tsx` and `App.tsx` with 3 primary nav items (`Demo`, `Ask Memory`, `Add Information`), collapsed-by-default `Advanced` group (`Overview`, `All Memories`, `What Will Break?`, `Time Travel`, `Source Trust`, `Needs Review`, `Change Log`), redirects for all old routes, plain subtitles, and `?` glossary popovers (`lib/glossary.ts`, `GlossaryTerm.tsx`).
- **Task 9 — Plain-Language Explanations:** Created `lib/explain.ts` (`explainDecision`, `explainRejectionReason`) and applied it in `TriageResultPanel.tsx`, `DemoPage.tsx`, `QuarantinePage.tsx`, and `EventHistoryPage.tsx`, placing raw codes/JSON inside `"Show technical details"` disclosures.
- **Task 10 — Guided 10-Step Demo (`/demo`):** Built `DemoPage.tsx` calling `POST /demo/python/seed` (with NovaPay fallback), progress bar, Next/Back/Autoplay/Pause/Reset controls, 4-row cards, mini timeline, technical details toggle, and Step 10 multi-date retrieval view.
- **Task 11 — Ask Memory (`/ask`):** Built `AskPage.tsx` over `POST /retrieve` with environment & as-of filters, confidence bars, plain provenance, collapsed history, amber `stale_dependency` warnings, and red conflict strip linking to `/advanced/review`.
- **Task 12 — Simplified Add Information (`/add`):** Streamlined `ClaimWorkspacePage.tsx` to one textarea + friendly source/env selector + `"Check it"` dry-run preview + `"Save it"` commit button, collapsing `StructuredClaimEditor` under `"Edit fields manually"`.
- **Task 13 — Simple vs. Advanced Mode:** Added `ViewModeContext.tsx` (`localStorage`-persisted, default `simple`) with header toggle, simplifying the 6 dense pages (`All Memories`, `What Will Break?`, `Time Travel`, `Source Trust`, `Needs Review`, `Change Log`) and adding friendly empty states (`PageHelpers.tsx`).
- **Task 14 — Polish & Onboarding:** Added skeleton loaders, mobile-responsive layout/stepper, backend-offline demo banner, and dismissible `WelcomeModal.tsx` reopened via header `"Help"`.

## Phase C — Packaging

- **Task 15 — Docker, Makefile, Requirements, Docs:** Added `Dockerfile`, `.dockerignore`, `frontend/Dockerfile`, `frontend/nginx.conf`, `frontend/.dockerignore`, `docker-compose.yml`, `docker-compose.demo.yml`, `Makefile`, cleaned `requirements.txt` (removed unused `streamlit`), rewrote cross-platform `README.md`, and added `CHANGELOG.md`.

## Notes on Unexecuted Live Checks

- Live `docker compose -f docker-compose.demo.yml up` container startup was not executed inside the sandbox environment (verified `Dockerfile` syntax/configuration statically and verified Vite + FastAPI + Nginx configuration structure).
- Live PostgreSQL (`@pytest.mark.postgres`) and live Gemini API (`@pytest.mark.gemini`) tests were deselected per offline test suite configuration (`-m "not postgres and not gemini"`).

## Final Review Fixes

- **Review Task 1 — Relative Python Demo Timestamps (`server_python_demo.py`):**
  - Replaced hardcoded December 2026 calendar timestamps with `_compute_anchor()` (`datetime.now(timezone.utc)` truncated to the hour) and relative `timedelta` offsets so all slices and the three retrieval snapshots always precede "now" and `POST /retrieve` with default arguments returns the final active state (`3.12.4`, `supported_runtimes = "3.12.4, 3.10"`, historical `3.10`/`3.12`, and `billing_service` `stale_dependency` warning).
  - Updated labels and `tests/test_server_python_demo.py` to assert relative ordering and default retrieval output instead of hardcoded calendar dates; left `novapay_demo.py` unchanged to preserve `tests/test_novapay_e2e.py`.
- **Review Task 2 — Neutral `QUERY` Kind for Demo Step 10:**
  - Added `step_kind` (`"INGEST"` | `"QUERY"`) and nullable `decision` / `resulting_status` on `PythonDemoStepResult` so Step 10 (`Retrieve Server A prod runtime across 3 timeline snapshots`) returns `step_kind="QUERY"`, `decision=None`, `resulting_status=None` instead of misleading `CREATE`/`ACTIVE`.
  - Updated `frontend/src/api/types.ts`, `frontend/src/lib/explain.ts`, and `frontend/src/pages/DemoPage.tsx` to display a `"Query"` badge, hide the `"What MemoraX decided"` row, and surface snapshots directly.
- **Review Task 3 — Honest Adversarial Evaluation Suite (`eval/adversarial_cases.json`):**
  - Added 11 adversarial edge cases (`A01`–`A11`) reported separately alongside the 32 core cases in `eval/run_eval.py` and `EVAL_RESULTS.md`; updated `tests/test_eval_cases.py` (`core >= 90%`, `adversarial >= 80%`) and documented scope/limitations in `README.md`.
  - **Failure Analysis (`A08` engine bug fixed):** Initial slices in `TriageKernel` Path 1 & Path 2A (`app/services/triage_kernel.py`) returned `MemoryStatus.ACTIVE` even when `valid_to <= observed_at`. Fixed initial-slice status to `MemoryStatus.SUPERSEDED` for already-expired facts (matching `apply_bitemporal_correction`), bringing adversarial score from `9/11` (`81.8%`) to `10/11` (`90.9%`).
  - **Failure Analysis (`A04` left honest):** `chat_slack` (`0.2275 < 0.50`) agreeing with an active `official_rfc` fact returns `REJECT`/`QUARANTINED` (`INSUFFICIENT_SOURCE_CONFIDENCE`) rather than `UPDATE`/`ACTIVE` because `TriageKernel` applies the minimum trust floor (`0.50`) uniformly before corroboration; kept `A04` as a documented honest failure (`42/43 = 97.7%` combined).
