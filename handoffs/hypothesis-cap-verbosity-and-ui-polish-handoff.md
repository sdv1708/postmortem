# Handoff — hypothesis cap / verbosity fixes + UI polish

**Date:** 2026-07-06
**Repo:** `D:\postmortem` (github: sdv1708/postmortem)
**Next session focus:** shake out any fixes from the changes below once deployed, then UI polish.

---

## TL;DR of where things stand

We spent this session getting the tutorial scenario `search-pool-cascade` to run
end-to-end against the **deployed** backend on a smarter model, then tuning output
shape. Four PRs came out of it (three merged, one open):

| PR | State | What |
|---|---|---|
| [#63](https://github.com/sdv1708/postmortem/pull/63) | merged+deployed | GPT-5/o-series param fix (temperature omitted, `max_completion_tokens`) |
| [#64](https://github.com/sdv1708/postmortem/pull/64) | merged+deployed | (pre-existing) falsifier `item`→`description` remediation robustness |
| [#65](https://github.com/sdv1708/postmortem/pull/65) | merged+deployed | (pre-existing) truncate over-cap falsifier proposals instead of failing |
| [#66](https://github.com/sdv1708/postmortem/pull/66) | merged+deployed | promote falsification evidence gaps into the composed postmortem |
| [#67](https://github.com/sdv1708/postmortem/pull/67) | **OPEN — not yet merged/deployed** | cap hypotheses to 4, trim verbosity |

Read the PR bodies for the full rationale/diffs — not duplicated here.

## Immediate next step

**PR #67 is open and NOT deployed.** Once the user merges it and redeploys Render,
re-run the scenario and confirm the live run returns **≤4 hypotheses** and the
trimmed lists (evidence gaps ≤5, validation steps ≤5, remediation ≤6). See
"How to hit the backend" below. Watch for the failure mode we kept hitting: the
smarter model overshooting a cap and repair-exhausting the run — if a run fails at
`analyzing_causal_hypotheses` with `repair_exhausted` / `limit_exceeded`, the
builder prompt in `backend/postmortem/rca.py` needs to push harder toward ≤4.

## Known open risk from #67 (may need a fix next session)

- **Depth-vs-brevity tradeoff is now live.** Capping to 4 hypotheses means a run may
  no longer show *both* red herrings (deploy regression AND ES fault) as their own
  ranked-down hypotheses. The golden depth bar in
  `tutorial/EXPECTED_REASONING.md` (checklist #3) wants both. If grading now fails
  #3, that is expected from this change — decide whether to accept it or bump the
  cap to 5.
- The `tutorial/scenario/replay/*.json` golden files and `causal_evaluation` block
  still encode the 6-hypothesis-deep expectation. They were **not** updated to match
  the 4-cap. If we keep the cap, those goldens / `EXPECTED_REASONING.md` may need
  revising so the tutorial isn't self-contradictory.

## How to hit the backend (repeat this to verify)

- Deployed backend: `https://postmortem-backend-o1v2.onrender.com`
- Auth: **bearer token required** (the local `.env` `dev-token` is rejected by prod).
  The production token is **not stored in the repo** — ask the user to paste it each
  session. Do not commit it.
- Driver script (reusable, reads the 7 evidence files, creates incident, uploads
  artifacts, starts a run, polls, dumps results): lives in the session scratchpad at
  `…\scratchpad\run_scenario.py` (scratchpad is ephemeral — if gone, it's ~90 lines
  of stdlib `urllib`; regenerate from the pattern: POST `/api/incidents`, POST
  `/api/incidents/{id}/artifacts` x7, POST `/api/incidents/{id}/analysis-runs`, poll
  GET the run, then GET `/hypotheses`, `/impact`, `/timeline`, `/postmortem`,
  `/remediation`). Run with `backend/.venv/Scripts/python.exe`, env var `TOK` set to
  the pasted token.
- Provider is set server-side; last confirmed `gpt-5.4-mini`.
- Evidence + source-type mapping is in `tutorial/scenario/scenario.yaml`.

## Grading a run

Grade live output against `tutorial/EXPECTED_REASONING.md` (7-item checklist) and the
golden `tutorial/scenario/replay/*.json`. Last good `gpt-5.4-mini` run (pre-#67)
scored 6/7 — only miss was doc-level evidence gaps, which #66 fixed. Citations were
34/34 verified. Fields to note: hypothesis `origin`/`support_status`/`challenge`,
impact claim `evidence_refs` (NOT `evidence`), postmortem `evidence_gaps` /
`next_validation_steps` / `evidence_sufficiency`.

## UI polish (second half of next session)

Not yet scoped. Frontend lives in `D:\postmortem\frontend` (Next.js; BFF proxy at
`/bff/[...path]`, `POSTMORTEM_API_ORIGIN` in `frontend/.env.local`). No specific
polish tasks were given yet — ask the user what surfaces to polish (likely the
Review Surface: hypotheses list, postmortem doc, remediation panel). Consider the
Claude Preview MCP (`preview_start` via `.claude/launch.json`) to run the frontend
and iterate visually.

## Env / infra notes

- Backend tests: use `backend/.venv/Scripts/python.exe`; `fresh_session` fixture
  skips schema-compat triggers. Per the user, the **full** suite need not be run for
  these changes — run only affected files.
- `prompt-tuning.md` at repo root is an untracked scratch file; leave it alone.
- Windows / PowerShell primary shell; Bash tool available for POSIX.

## Suggested skills for next session

- **`/code-review`** — review PR #67's diff (and any new fix commits) for correctness
  before merge/deploy.
- **`verify`** — drive the live app/API to confirm the ≤4 cap and trimmed output
  actually take effect after deploy.
- **`run`** — launch the frontend for the UI-polish half.
- **`review`** — the repo's branch/spec review skill, to check changes against
  `tutorial/EXPECTED_REASONING.md` if we revisit the depth goldens.
