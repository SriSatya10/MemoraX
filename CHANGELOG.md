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
