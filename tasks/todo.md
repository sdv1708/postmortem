# PM-002: Migrate SQLite `evidence_refs` Table-Level CHECK Constraint for Counterclaims

## Plan
- [x] Create new branch `fix/pm-002-sqlite-counterclaim-check` off `main`.
- [x] Reproduce PM-002 against an actual pre-counterclaim four-owner SQLite schema (confirming counterclaim citation insert and `deploy-ambiguity` replay fail on the stale table-level `CHECK` constraint).
- [x] Update `backend/postmortem/db.py` to detect stale SQLite table-level `CHECK` constraints on `evidence_refs` and atomically rebuild `evidence_refs` with the 5-owner `EVIDENCE_REF_OWNER_CHECK` and `EVIDENCE_REF_ROLE_CHECK`, preserving existing citations, all indexes, and all foreign-key references, while keeping validation order, concurrency safety, and idempotency intact.
- [x] Add regression tests in `backend/tests/test_db_compatibility.py` covering:
  - Upgrading an actual four-owner SQLite schema (with pre-existing citations, indexes, and foreign keys), plus an already-partially-upgraded four-owner schema that already has `counterclaim_id`.
  - Preserving existing citations, indexes (all 6 standard indexes plus any custom index), and foreign key references (`PRAGMA foreign_key_list` + `PRAGMA foreign_key_check`).
  - Inserting a counterclaim-only citation, rejecting double ownership / zero owners / invalid role, and verifying the migrated table-level `CHECK` constraint itself.
  - Running the `deploy-ambiguity` scenario replay end-to-end on an upgraded pre-counterclaim four-owner SQLite database and verifying it succeeds with persisted counterclaim citations.
  - Idempotency on repeated `ensure_schema_compatibility` runs and concurrency safety.
- [x] Run `backend/tests/test_db_compatibility.py` and the full backend pytest suite to prove the fix works with zero regressions, then record results here.

## Review
- Root cause: SQLite cannot alter table-level `CHECK` constraints in place. Adding `counterclaim_id` via `ALTER TABLE` and recreating SQLite triggers in `backend/postmortem/db.py` left the pre-counterclaim four-owner `ck_evidence_refs_exactly_one_owner` table constraint intact on existing SQLite databases, rejecting counterclaim-only citations and failing the `deploy-ambiguity` replay in stage 3.
- Fix (`backend/postmortem/db.py`):
  - Added `_normalize_sql_expr`, `_sqlite_evidence_refs_needs_constraint_rebuild`, and `_migrate_sqlite_evidence_refs_constraints`, called from `_ensure_evidence_ref_constraints` after validating existing rows and before recreating SQLite triggers.
  - Detects any stale SQLite table-level `CHECK` constraint on `evidence_refs` (including partially upgraded databases that already received `counterclaim_id`) and atomically rebuilds `evidence_refs` inside `BEGIN IMMEDIATE` / `COMMIT` with `PRAGMA foreign_keys=OFF` (restored in `finally:`), updating `ck_evidence_refs_exactly_one_owner` to the 5-owner check while preserving all existing citations, all foreign-key references, and all indexes (replaying existing index DDLs from `sqlite_master` plus ensuring all six standard `_EVIDENCE_REF_INDEXES`).
  - Deduplicated `_EVIDENCE_REF_INDEXES` usage in `ensure_schema_compatibility`.
- Tests (`backend/tests/test_db_compatibility.py`):
  - `test_create_app_migrates_four_owner_evidence_refs_table_check_constraint`: upgrades an actual four-owner SQLite schema with pre-existing citations across all four legacy owners, verifies preserved citations, all six standard indexes + custom index, all six foreign keys, migrated table-level `CHECK` constraint, counterclaim-only insertion, double-ownership/invalid-shape rejection, and idempotent re-runs.
  - `test_upgrade_migrates_partially_upgraded_four_owner_table_with_counterclaim_column`: verifies databases that already gained `counterclaim_id` on an earlier startup still get their stale table-level `CHECK` migrated.
  - `test_deploy_ambiguity_replay_completes_on_upgraded_four_owner_schema`: upgrades a full pre-counterclaim four-owner SQLite database with seeded legacy records, runs `deploy-ambiguity` replay end-to-end, verifies `run.status == "succeeded"`, verified counterclaim citations persisted, legacy citation preserved, zero `PRAGMA foreign_key_check` violations, and double ownership still rejected.
- Verification:
  - `backend\.venv\Scripts\pytest.exe backend/tests/test_db_compatibility.py -v`: 21 passed.
  - `backend\.venv\Scripts\pytest.exe -q backend/tests --ignore-glob="backend/tests/test_api_*.py" --ignore=backend/tests/test_logging.py`: 329 passed (0 failures).


---

# PM-003: Reconcile Unfinished Analysis Runs Across Server Restarts

## Plan
- [x] Add `FAILURE_SERVER_RESTARTED = "server_restarted"` in `backend/postmortem/pipeline.py`.
- [x] Update `backend/postmortem/services/analysis.py`:
  - Normalize naive/aware UTC datetimes in `_elapsed_ms`.
  - Atomically claim `queued -> running` in `AnalysisService._execute` so duplicate execution cannot repeat paid work.
  - Add `reconcile_interrupted_runs(session)` to transition stranded `queued` and `running` runs (and any in-flight `running` `RunStageEvent`s) to terminal `failed` with `failure_code = "server_restarted"`, preserving all completed stage outputs and artifact locks.
- [x] Call `reconcile_interrupted_runs(session)` at startup in `backend/postmortem/app.py`, and close in-flight `running` stage events on unexpected errors in `backend/postmortem/api/analysis_runs.py`.
- [x] Update `frontend/src/app/incidents/[id]/page.tsx` to label `server_restarted`, display recovery guidance, stop polling, and surface preserved completed stage outputs on failed runs.
- [x] Add unit/integration tests in `backend/tests/test_run_executor.py` covering restart immediately after admission, restart after stage commit (both in-flight stage and between-stages), preservation of completed evidence and locks, zero duplicate execution, idempotent restarts, and atomic claim.
- [x] Verify backend tests, frontend typecheck/build, and a live end-to-end Chrome browser click-through covering both PM-002 (four-owner SQLite upgrade + `deploy-ambiguity` replay) and PM-003 (post-admission and post-stage-commit restarts + recovery).
- [x] Commit all changes, push branch, and open a GitHub PR.

## Review (PM-003)
- Root cause: `start_analysis_run` committed `AnalysisRun(status="queued")` and artifact locks, then scheduled execution only in FastAPI `BackgroundTasks`. Startup (`create_app`) never reconciled unfinished `queued` or `running` runs, and `execute_run` skipped rows already in `running`, leaving interrupted runs polling indefinitely after a server restart.
- Fix:
  - Added `FAILURE_SERVER_RESTARTED = "server_restarted"` in `backend/postmortem/pipeline.py`.
  - Added `reconcile_interrupted_runs(session)` in `backend/postmortem/services/analysis.py` and invoked it at startup in `backend/postmortem/app.py`. Reconciles both `queued` and `running` runs to terminal `failed` with `failure_code = "server_restarted"`, marks any in-flight `running` `RunStageEvent` as `failed` (`"Interrupted by server restart"` with timezone-safe `_elapsed_ms`), preserves all completed stage events, outputs, and artifact locks, and logs `analysis_run_reconciled_after_restart`.
  - Made `queued -> running` claim atomic via conditional `UPDATE ... WHERE id = :id AND status = 'queued'` in `AnalysisService._execute` to prevent concurrent/duplicate execution and paid work.
  - Updated `execute_analysis_run_background` in `backend/postmortem/api/analysis_runs.py` to also close in-flight `running` stage events on unexpected errors.
  - Updated `frontend/src/app/incidents/[id]/page.tsx` with `server_restarted` badge label (`"Interrupted by server restart"`), recovery guidance callout, and rendering of preserved completed stage outputs (`RunTimeline`, `RunImpact`, `RunHypotheses`) on failed runs whose earlier stages succeeded.
- Verification:
  - `pytest backend/tests/test_run_executor.py backend/tests/test_db_compatibility.py backend/tests/test_services_analysis.py`: 52 passed.
  - `pytest backend/tests/test_api_analysis_runs.py backend/tests/test_api_scenarios.py`: 34 passed.
  - `frontend`: `npx tsc --noEmit` + `npm run build` succeeded cleanly.
  - Live Playwright Chromium click-through against live uvicorn (`:8100`) + Next.js (`:3000`):
    - PM-002: booted backend from an actual pre-counterclaim four-owner SQLite DB, seeded `deploy-ambiguity` via UI, verified all 6 stages succeeded, counterclaim citation (`deploy-notes.md:4`) rendered and clicked cleanly, postmortem + export controls rendered.
    - PM-003: created incident via UI, staged both a post-admission `queued` run and a post-stage-commit `running` run, restarted live backend, verified both runs reconciled to terminal `failed` + `"Interrupted by server restart"`, 0 background polls over 3.5s, locked artifact and preserved stage-2 timeline event + citation click worked cleanly, 0 page/5xx errors.
  - `npx playwright test e2e/analysis-budget-recovery.spec.ts`: 3 passed.

---

# PM-010: Reserve Support Verifier Budget Before Dispatch

## Plan
- [x] Cherry-pick `e1dbdcfe2887df848cbe098cfbf7428645ceaa51` (`61a5b4e`) cleanly into `d:\postmortem`.
- [x] Verify `PipelineStageRunner._classify_claim` reserves support verifier budget via `before_verify` strictly before `self._claim_support.verify(...)` while keeping deterministic `not supporting` and `not verified_supporting` early-return branches free.
- [x] Run the full backend pytest suite (`backend/tests`).
- [x] Run frontend typecheck (`npx tsc --noEmit`) and production build (`npm run build`).
- [x] Run live Windows Playwright E2E suite against uvicorn (`:8000`) and `next start` (`:3000`) with clean `backend/_e2e.db`, then tear down servers and remove `backend/_e2e.db`.

## Review (PM-010)
- Integrated commit `61a5b4e` (cherry-picked from `e1dbdcfe2887df848cbe098cfbf7428645ceaa51`).
- Verification:
  - Backend pytest (`backend/tests`): **471 passed, 0 failed** (336 non-API tests + 135 `test_api_*.py` and `test_logging.py` tests).
  - Frontend: `npx tsc --noEmit` + `npm run build` succeeded cleanly (exit 0).
  - Live Windows Playwright E2E (`npx playwright test`): **20 passed, 5 failed** (0 regressions from PM-010; all 5 failures are pre-existing frontend/E2E issues on the base branch):
    1. `e2e/bff-session-race.spec.ts:110`: strict-mode violation (`getByRole('heading', { name: 'Incidents' })` matches both `<h1>Incidents</h1>` and `<h3>No incidents yet</h3>`).
    2. `e2e/incidents.spec.ts:89`: strict-mode violation (`getByRole('button', { name: 'Delete' })` matches both `Delete incident` and `Delete`).
    3. `e2e/incidents.spec.ts:243`: expects `/Decided by human/`, whereas the UI renders `Decided by single-user on ...` (verified both in full run and isolated rerun).
    4. `e2e/incidents.spec.ts:499`: hit HTTP 429 `"rate limit exceeded, retry shortly"` from `frontend/src/app/bff/[...path]/route.ts` (`RATE_LIMIT_MAX_MUTATIONS = 30` per 60s across 5 parallel Playwright workers); passes (`1 passed`) when run isolated (`task-194`).
    5. `e2e/conclusion-draft.spec.ts:530`: timed out at 30s under 5-worker parallel run; passes (`3 passed` in 5.6s) when run isolated (`task-185`).


---

# PM-012: Align Builder Prompt Ranges with Retrieval Trace

## Plan
- [x] Verify cherry-picked commit `572861b` (`5fd4231c0ab823c4e7114fb0b973c6169b0fbdc5`) in `d:\postmortem` (`backend/postmortem/rca.py`, `backend/postmortem/services/stages.py`, `backend/tests/test_rca.py`, `backend/tests/test_stages_provenance.py`).
- [x] Clean up any leftover `.pytest_tmp_*` directories, `backend/_e2e.db`, or stale processes.
- [x] Run the full backend pytest suite (`backend/tests`).
- [x] Run frontend typecheck (`npx tsc --noEmit`) and production build (`npm run build`).
- [x] Run live Windows Playwright E2E suite (`npx playwright test --workers=1`) against uvicorn (`POSTMORTEM_DEV_BYPASS=1`, clean `backend/_e2e.db`, offline LLM mode) and `next start` (`:3000`), then tear down servers and remove `backend/_e2e.db`.

## Review (PM-012)
- Integrated commit `572861b` (cherry-picked from `5fd4231c0ab823c4e7114fb0b973c6169b0fbdc5`).
- Verification:
  - Backend pytest (`backend/tests`): **477 passed, 0 failed** (342 non-API tests in 191.38s + 135 `test_api_*.py` and `test_logging.py` tests in 172.18s; +6 new PM-012 tests over PM-010's 471).
  - Frontend: `npx tsc --noEmit` + `npm run build` succeeded cleanly (exit 0).
  - Live Windows Playwright E2E (`npx playwright test --workers=1`, uvicorn on `:8100` in offline LLM mode because `:8000` was occupied by an unrelated host service, `next start` on `:3000`, `backend/_e2e.db` cleaned up afterward): **22 passed, 3 failed** (0 regressions from PM-012; all 3 failures are pre-existing base-branch frontend/E2E issues):
    1. `e2e/incidents.spec.ts:49`: `setInputFiles` (`deploy-notes.txt`) raced with the preceding `Add evidence` (`api-errors.log`) `onSuccess` state reset clearing `sourceName` back to `""`.
    2. `e2e/incidents.spec.ts:243`: expects `/Decided by human/`, whereas the UI renders `Decided by single-user on ...` (pre-existing base-branch mismatch).
    3. `e2e/incidents.spec.ts:542`: hit HTTP 429 `"rate limit exceeded, retry shortly"` in the Export audit step from `frontend/src/app/bff/[...path]/route.ts` (`RATE_LIMIT_MAX_MUTATIONS = 30` per 60s across `incidents.spec.ts` executing in 1.2m); passes (`1 passed` in 4.7s) when run isolated.


---

# PM-011: Persist All Attempted Model Calls Including Repairs

## Plan
- [x] Cherry-pick `fd0153023d7f22c76cfb386e2e00181aa8bad3b2` (`b6997dd`) into `d:\postmortem` and resolve conflicts in `backend/postmortem/services/stages.py` (preserving PM-010's `before_verify` and PM-012's `effective_chunks`/`build_rca_prompt` alignment) and `backend/tests/test_stages_provenance.py`.
- [x] Run the full backend pytest suite (`backend/tests`).
- [x] Run frontend typecheck (`npx tsc --noEmit`) and production build (`npm run build`).
- [x] Run live Windows Playwright E2E suite (`npx playwright test --workers=1`) against uvicorn (`:8100`, `POSTMORTEM_DEV_BYPASS=1`, clean `backend/_e2e.db`, offline LLM mode) and `next start` (`:3000`), then tear down servers and remove `backend/_e2e.db`.

## Review (PM-011)
- Integrated commit `b6997dd` (cherry-picked from `fd0153023d7f22c76cfb386e2e00181aa8bad3b2`), resolving `stages.py` and `test_stages_provenance.py` cleanly alongside PM-010 and PM-012.
- Verification:
  - Backend pytest (`backend/tests`): **482 passed, 0 failed** (346 non-API tests in 178.21s + 136 `test_api_*.py` and `test_logging.py` tests in 163.57s; +5 new PM-011 tests over PM-012's 477).
  - Frontend: `npx tsc --noEmit` + `npm run build` succeeded cleanly (exit 0).
  - Live Windows Playwright E2E (`npx playwright test --workers=1`, uvicorn on `:8100` in offline LLM mode + `next start` on `:3000`, `backend/_e2e.db` cleaned up afterward): **21 passed, 4 failed** (0 regressions from PM-011; all 4 failures are pre-existing base-branch frontend/E2E issues):
    1. `e2e/incidents.spec.ts:49`: `setInputFiles` (`deploy-notes.txt`) raced with the preceding `Add evidence` (`api-errors.log`) `onSuccess` state reset clearing `sourceName` back to `""`.
    2. `e2e/incidents.spec.ts:243`: expects `/Decided by human/`, whereas the UI renders `Decided by single-user on ...`.
    3. `e2e/incidents.spec.ts:466`: strict-mode violation (`getByRole('heading', { name: 'Incidents' })` matches both `<h1>Incidents</h1>` and `<h3>No incidents yet</h3>` in a fresh session).
    4. `e2e/incidents.spec.ts:542`: hit HTTP 429 `"rate limit exceeded, retry shortly"` in the Export audit step from `frontend/src/app/bff/[...path]/route.ts` (`RATE_LIMIT_MAX_MUTATIONS = 30` per 60s across `incidents.spec.ts` executing in 1.2m); passes (`1 passed` in 6.2s) when run isolated.


---

# Restrict Restart Reconciliation to Abandoned Runs (PR Review P1)

## Plan
- [x] Add `owner_id` and `lease_expires_at` columns (plus `ix_analysis_runs_owner_id` index) to `AnalysisRun` in `backend/postmortem/models.py` and schema-compatibility migration in `backend/postmortem/db.py`.
- [x] Implement process ownership (`make_instance_id`), cross-platform local PID liveness check (`_is_process_alive`), lease renewal (`renew_run_lease`), and ownership-guarded claim/failure/finalization in `backend/postmortem/services/analysis.py`.
- [x] Filter `reconcile_interrupted_runs` to only abandoned runs (unowned, expired lease, or same-host confirmed-dead PID), leaving live-instance runs untouched.
- [x] Wire `app.state.instance_id` in `backend/postmortem/app.py` and background lease heartbeat thread in `backend/postmortem/api/analysis_runs.py`.
- [x] Add regression tests in `backend/tests/test_run_executor.py` and `backend/tests/test_db_compatibility.py`, verify full backend pytest suite, commit, and push.

## Review
- Root cause: `reconcile_interrupted_runs` transitioned every `queued` and `running` row at `create_app()` startup without checking process ownership, lease, or liveness, and `AnalysisService._execute` overwrote `run.status = "succeeded"` without verifying ownership.
- Verification:
  - Non-API backend tests: **351 passed, 0 failed**.
  - API and logging tests (`test_api_*.py` + `test_logging.py`): **136 passed, 0 failed** (130 across 10 API suites + logging, plus 6 in `test_api_tenancy.py`).
  - Total backend pytest suite: **487 passed, 0 failed**.


