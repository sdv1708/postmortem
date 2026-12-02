# Fix Three Frontend/BFF Correctness Bugs

## Plan
- [x] Worker 1 (`worker-bff`): Fix BFF workspace session race (`frontend/src/app/bff/_session.ts`, `frontend/src/app/bff/session/route.ts`, `frontend/src/app/bff/[...path]/route.ts`, `frontend/src/lib/api.ts`, `frontend/e2e/bff-session-race.spec.ts`)
- [x] Worker 2 (`worker-evidence`): Fix evidence persistence and error propagation (`frontend/src/app/incidents/[id]/page.tsx`, `frontend/e2e/evidence-persistence.spec.ts`)
- [x] Worker 3 (`worker-conclusion`): Fix conclusion draft consistency (`frontend/src/app/incidents/[id]/page.tsx`, `frontend/e2e/conclusion-draft.spec.ts`)
- [x] Integrate worker branches into `fix/swarm-frontend-bff-bugs` (`841296d`, `8a4df8d`, `2522086`, `80c209a`, `eacc05a`)
- [x] Run `@verifier` (`gemini-4-neon-medium`) for diff audit, typecheck, lint, production build, backend tests, and Playwright E2E + before/after reproduction checks

## Review
- Integration branch: `fix/swarm-frontend-bff-bugs` (`eacc05a` on top of `794a07b`).
- `npm run typecheck`: passed (`tsc --noEmit`, exit 0).
- `npm run build`: passed (`next build`, exit 0).
- `npm run lint`: exited 1 due to pre-existing Next.js 16.2.6 `next lint` CLI issue (`Invalid project directory provided, no such directory: D:\postmortem\frontend\lint`) and no `eslint` binary installed.
- Backend pytest (`tests/test_api_tenancy.py`, `tests/test_api_incidents.py`, `tests/test_api_artifacts.py`, `tests/test_api_conclusions.py`, `tests/test_api_hypotheses.py`): 65 passed.
- Playwright E2E against live uvicorn (`:8000`) + production `next start` (`:3000`):
  - New regression specs: 12/12 passed (`bff-session-race.spec.ts` 4/4, `evidence-persistence.spec.ts` 5/5, `conclusion-draft.spec.ts` 3/3), vs. 3/12 passed (9 failed) against `794a07b`.
  - Pre-existing `incidents.spec.ts`: 5/8 passed, 3 pre-existing selector mismatches from `794a07b` (`:44`, `:156`, `:466`).

---

# Live Click-Through Audit & Behavioral Fixes

## Plan
- [x] Launch FastAPI (`:8000`) + Next.js (`:3000`) and run full Chromium click-through + visual audit across all 5 routes
- [x] Fix backend concurrent workspace creation race (`backend/postmortem/services/workspaces.py`) + add concurrency test
- [x] Add typed `ApiError` with HTTP status (`frontend/src/lib/api.ts`) and distinguish 404 from real failures in `RunConclusion`
- [x] Fix `EvidenceManager` stale-render `replaceBody` dirty bug + per-artifact `deletingArtifactId` label (`frontend/src/app/incidents/[id]/page.tsx`)
- [x] Fix `IncidentOverviewPage` route-change state reset, `HypothesisCard.submitNote` unhandled rejection, `RunConclusion` instant cache update + query invalidations, and `RemediationProposalRow` stale link target (`frontend/src/app/incidents/[id]/page.tsx`)
- [x] Fix `NewIncidentPage` double-submit/trim guard (`frontend/src/app/incidents/new/page.tsx`) and `EvaluationsPage` stuck loading state & concurrent run disable (`frontend/src/app/evaluations/page.tsx`)
- [x] Update stale selectors in `frontend/e2e/incidents.spec.ts` and add regression coverage
- [x] Restart live servers and verify pytest, typecheck, build, all Playwright specs, and full live click-through audit pass with 0 failures

## Live Audit Review
- **Backend concurrency race fixed:** `ensure_default_workspace` and `ensure_workspace_for_session` in `backend/postmortem/services/workspaces.py` now use dialect-safe `ON CONFLICT (slug) DO NOTHING` (PostgreSQL & SQLite) with a savepoint/`IntegrityError` fallback, eliminating `500 UniqueViolation` crashes on concurrent first-session requests against PostgreSQL. Added multithreaded regression test in `backend/tests/test_api_tenancy.py`.
- **Frontend behavioral & state fixes:**
  - `frontend/src/lib/api.ts`: added typed `ApiError` carrying HTTP `status`.
  - `frontend/src/app/incidents/[id]/page.tsx`:
    - `EvidenceManager`: replaced `useEffect`-synced `replaceBody` with artifact-scoped `replaceDraft` so switching artifacts never flashes `"Unsaved changes"` or enables `"Replace evidence"` with another artifact's body; replaced boolean `isDeleting` with `deletingArtifactId` so the next auto-selected artifact doesn't flash `"Deleting..."`; cleared stale `bulkStatus` on single-file select.
    - `IncidentOverviewPage`: resets incident/artifact/error state when route `id` changes.
    - `HypothesisCard.submitNote`: guarded against concurrent submit and caught errors cleanly (preventing unhandled promise rejections while preserving draft note text).
    - `RunConclusion`: distinguishes `ApiError(404)` from real backend/network failures instead of silently falling back to the unfinalized form; synchronously updates both `["run-conclusion", ...]` and `["run-postmortem", ...]` caches on finalization/supersession (eliminating the contradictory post-finalize `"Draft"` flash and double-submit window) and invalidates `["run-remediation", ...]` and `["incident-disputed-conclusions", ...]`.
    - `RemediationProposalRow`: validates `linkValue` against current `linkOptions` so stale selections cannot leave `Accept proposal` enabled as a no-op.
  - `frontend/src/app/incidents/new/page.tsx`: guards against double-submit, trims title/summary, and keeps submit disabled during redirect.
  - `frontend/src/app/evaluations/page.tsx`: fixes stuck `"Loading evaluations…"` state on fetch failure (with Retry button), disables `"Run all evaluations"` while a single scenario is running, and uses Next.js `<Link>` for incident links.
- **Verification:**
  - Backend pytest (`test_api_tenancy.py`, `test_services.py`, `test_api_incidents.py`, `test_api_artifacts.py`, `test_api_conclusions.py`, `test_api_hypotheses.py`): 71 passed.
  - Frontend `npm run typecheck` (`tsc --noEmit`): passed.
  - Frontend `npm run build` (`next build`): passed.
  - Playwright regression specs (`bff-session-race`, `evidence-persistence`, `conclusion-draft`): 13/13 passed against live FastAPI + Neon Postgres + Next.js.
  - Full 40-check live Chromium click-through audit across all 5 routes: 40/40 passed, 0 console/page/500 errors.

---

# Analysis Budget & Evidence Selection (Frontend)

## Plan
- [x] Coordinate with `@backend-worker` and `@coordinator` on `AnalysisRunCreate`, structured 422 preflight `detail`, runtime `budget_exhausted` semantics, and locking/retry semantics
- [x] Update `frontend/src/lib/api.ts` (`ApiError.detail`, `RetrievalBudgetExceededDetail`, `isRetrievalBudgetExceededDetail`, `readApiError`) while keeping existing callers compatible
- [x] Create `frontend/src/app/incidents/_components/AnalysisEvidenceSelector.tsx` with default all-selected state, auto-select new / preserve deselections / prune deleted, locked badge display, informational line/byte size, `Select all` / `Clear selection`, zero-selection guard, and `"Start analysis run"` button
- [x] Integrate `AnalysisEvidenceSelector`, structured 422 recovery UI (with quick deselect & retry), and `RunStatusCard` `budget_exhausted` guidance in `frontend/src/app/incidents/[id]/page.tsx`
- [x] Add Playwright E2E regression tests in `frontend/e2e/analysis-budget-recovery.spec.ts`
- [x] Verify with `npm run typecheck`, `npm run build`, and Playwright tests, then commit on worktree branch

## Analysis Budget & Evidence Selection Review
- `frontend/src/lib/api.ts`: added `RetrievalBudgetArtifactBreakdown`, `RetrievalBudgetExceededDetail`, `isRetrievalBudgetExceededDetail`, `ApiError.detail`, and `parseApiError` so structured 422 budget errors preserve both `detail` and human-readable `message` while remaining backward-compatible with plain-string and validation-array FastAPI errors.
- `frontend/src/app/incidents/_components/badges.tsx` & `frontend/src/app/incidents/_components/AnalysisEvidenceSelector.tsx`: extracted shared `SourceTypeBadge` / `ARTIFACT_SOURCE_TYPES` and built `AnalysisEvidenceSelector` + `RetrievalBudgetErrorPanel` (no backend chunking/budget duplication, no silent log truncation, informational line & byte/KiB size only, `Select all` / `Clear selection`, locked badge display while remaining toggleable, zero-selection submit guard, `"Start analysis run"` accessible name preserved).
- `frontend/src/app/incidents/[id]/page.tsx`: integrated `AnalysisEvidenceSelector` (default all selected, auto-selects newly added artifacts while preserving explicit user deselections, prunes deleted artifacts), structured 422 `RetrievalBudgetErrorPanel` with quick deselect & same-page retry, and `RunStatusCard` actionable recovery guidance on historical `budget_exhausted` failures.
- `frontend/e2e/analysis-budget-recovery.spec.ts`: added Playwright regression tests covering default selection, add/delete selection preservation, zero-selection prevention, structured 422 recovery & subset retry without reload/recreate, and historical `budget_exhausted` locked-subset retry.
- Verification:
  - `npm run typecheck` (`tsc --noEmit`): passed (exit 0).
  - `npm run build` (`next build`): passed (exit 0).
  - Playwright (`e2e/analysis-budget-recovery.spec.ts` 3/3, `e2e/evidence-persistence.spec.ts` 6/6, `e2e/conclusion-draft.spec.ts` 3/3): 12/12 passed against production `next start`.
  - Playwright (`e2e/bff-session-race.spec.ts` 4/4, `e2e/incidents.spec.ts` 5/8 with 3 pre-existing baseline failures unrelated to analysis selection): all `Start analysis run`, `Locked · in analysis`, and multi-run workflows passed.
