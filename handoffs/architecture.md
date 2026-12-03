# Handoff — Architecture reference & engineering-decision guide

**Date:** 2026-07-07
**Repo:** `D:\postmortem` (github: sdv1708/postmortem)
**Next-session focus (per user):** Produce/refresh **architectural documents, feature
descriptions, and engineering-decision records.** This doc is the map to everything you
need; it references the canonical artifacts rather than copying them.

---

## 0. How to use this document

This is a **navigation layer**, not a source of truth. The project is already
heavily documented — do not restate what these files say, extend/refresh them:

| Canonical artifact | Path | What it holds |
|---|---|---|
| Domain language | [context.md](../context.md) (titled CONTEXT.md) | Every core concept: Incident, Evidence, Artifact, Chunk, Claim, Hypothesis, Challenge, Conclusion, Reasoning Budget, etc. **Start here.** |
| Product requirements | [docs/PRD.md](../docs/PRD.md) | User stories, feature scope, the "founder demo bar". |
| Architecture decisions | [docs/adr/](../docs/adr/) — **45 ADRs**, `0001`–`0045` | Every significant decision already recorded. Read the index by filename; they're descriptively named. |
| Agent/workflow conventions | [AGENTS.md](../AGENTS.md) | Plan-mode rules, verification-before-done, self-improvement loop (`tasks/lessons.md`). |
| Deploy | [docs/DEPLOY.md](../docs/DEPLOY.md) | Render backend deploy. |
| Client framing | [client-brief.md](../client-brief.md), [README.md](../README.md) | High-level pitch. |
| Task backlog / issue drafts | [tasks/todo.md](../tasks/todo.md), [tasks/issue-drafts/](../tasks/issue-drafts/), [tasks/lessons.md](../tasks/lessons.md) | Planned work + lessons. |

**Gap this session exposed:** several engineering decisions were shipped (see §3) that
are **not yet captured in an ADR**. Turning those into ADRs `0046+` is a natural first
task for the next session.

---

## 1. System architecture at a glance (navigational)

Evidence-grounded incident-analysis pipeline. **Backend:** FastAPI + SQLAlchemy under
`backend/postmortem/`. **Frontend:** Next.js (App Router) under `frontend/`, talking to
the backend through a server-side BFF proxy at `frontend/src/app/bff/[...path]/route.ts`
(injects the bearer token; browser never sees it).

### The six-stage pipeline (ADR 0026, 0033)
Order (persisted, DB-backed): `normalizing_evidence` → `extracting_incident_facts` →
`analyzing_causal_hypotheses` → `verifying_citations` → `drafting_postmortem` →
`flagging_unsupported_claims`. Orchestrated in `backend/postmortem/pipeline.py` /
`services/stages.py`; async run model (ADR 0003), stage-level failure with single retry
(ADR 0029).

### Reasoning Roles (each = system prompt + strict JSON schema; ADR 0028)
| Role | Module | Notes |
|---|---|---|
| Incident-facts | `incident_facts.py` | Run-level impact claims (ADR 0033). |
| Builder (RCA) | `rca.py` | Generates ranked hypotheses. **Prompt `rca-5`** (see §3). |
| Falsifier | `falsification.py` | Challenges every hypothesis; bounded alternative-expansion (ADR 0034, 0036). |
| Ranking | `ranking.py` | Deterministic advisory ranking (ADR 0037). |
| Composer | `drafting.py` | **Deterministic template, NOT an LLM** (`DeterministicPostmortemComposer`). Do not "prompt-tune" it. |

Supporting: `retrieval.py` (strategies), `chunking.py` (source-type-aware line windows,
ADR 0027), `verification.py` (citation integrity, ADR 0002/0013/0014), `reasoning.py`
(`ReasoningBudget`, ADR 0043), `provenance.py` (output-token caps + experiment metadata,
ADR 0025/0038), `llm.py` (provider client; GPT-5/o-series param handling), `evaluation.py`
(LLM-judge framework, ADR 0010/0044).

### API surface (`backend/postmortem/api/`)
Resource + explicit-command endpoints (ADR 0022): `incidents`, `artifacts`,
`analysis_runs` (+ `/hypotheses`, `/impact`, `/timeline`, `/postmortem`, `/remediation`,
`/diagnostics`, `/conclusion`, `/review-notes`), `scenarios` (demo seed), `evaluations`.
Auth = single-user bearer gate (ADR 0017) via `auth.py`; per-visitor **workspace**
tenancy enforced by `require_owned_incident` (`api/deps.py`).

### Frontend
Single large incident page: `frontend/src/app/incidents/[id]/page.tsx` (~3.9k lines,
Evidence → Analysis runs → Postmortem/Review Surface in one scroll). Shared bits:
`_components/badges.tsx`, `_components/InfoTip.tsx` (added this session — tooltip +
glossary). API client: `src/lib/api.ts`.

---

## 2. Where the session left the code (branches / PRs)

All work this session shipped as small PRs; **read the PR bodies for rationale/diffs —
not duplicated here.**

| PR | State | What |
|---|---|---|
| [#68](https://github.com/sdv1708/postmortem/pull/68) | merged | Hypothesis cap 4→5 (quality-gated) + scenario-seed expansion fix |
| [#69](https://github.com/sdv1708/postmortem/pull/69) | merged + deployed | "Never drop a strongly-invited red herring" (`rca-4`→`rca-5`) |
| [#70](https://github.com/sdv1708/postmortem/pull/70) | merged | UI polish: plain-language terms, tooltips, bulk upload |
| [#71](https://github.com/sdv1708/postmortem/pull/71) | **open** | UI polish follow-up: run-stage warning tooltips, sentence-case headers, evidence density |

`main` tip at handoff: `ef617f7` (#70). #71 (`fix/ui-polish-run-stages`) is open and
**not yet merged/deployed**. Deployed backend runs `rca-5` / budget `causal-budget-2`.

---

## 3. Engineering decisions made this session → candidate ADRs

These are **live in code but not in an ADR.** Prime material for the next session's
"engineering decisions" deliverable.

1. **Hypothesis cap is a *quality-gated ceiling*, not a quota (was 4, now 5).**
   `MAX_INITIAL_HYPOTHESES=5` (`rca.py`), `ReasoningBudget` default `5/0/5`
   (`reasoning.py`, version `causal-budget-2`). The builder prompt explicitly forbids
   padding to reach 5. Relates to ADR 0036 (bounded expansion) and 0043 (budget) but the
   "ceiling-not-quota" principle isn't recorded. **Candidate ADR.**
2. **Never drop a strongly-invited red herring** that has its own distinct
   counter-evidence; merging several into one ranked-down hypothesis is allowed when they
   share a rebuttal. Prompt `rca-5`. Extends the red-herring intent behind ADR 0034/0037.
   **Candidate ADR.**
3. **Scenario seeds re-enable the bounded expansion round.** The shipped live default runs
   expansion off (`max_proposed=0`); `services/scenarios.py` now passes a
   `_SCENARIO_REPLAY_BUDGET` (`max_proposed=2`) so demo replays keep their proposed
   alternatives. Interacts with ADR 0006/0007 (scenario fixtures) and 0044 (baseline eval).
4. **Review Surface uses a plain-language presentation layer** (`InfoTip.tsx` glossary +
   relabeling) over the domain terms, so the schema/domain vocabulary stays intact while
   the UI reads for non-experts. Touches ADR 0016 (review annotations) / 0032 (demo bar).
   Presentation-only; may or may not warrant an ADR.

**Known live tensions to document/decide (not yet resolved):**
- **Depth-vs-brevity:** `gpt-5.4-mini` reliably emits **4** hypotheses even with the
  5-ceiling and *merges* deploy+ES red herrings — defensible, but the tutorial goldens
  (`tutorial/scenario/replay/*.json`, `tutorial/EXPECTED_REASONING.md` checklist #3,
  `scenario.yaml` `causal_evaluation`) still encode a 6-distinct-factor expectation. The
  goldens were **not** updated. Decide: accept merged form (update goldens) or push the
  prompt harder. See project memory `tutorial-depth-tuning`.
- **Impact-claim verbosity is uncapped** — live runs vary 5–8 impact claims, some
  diagnostic facts mislabeled as impact (`incident_facts.py`). Candidate for a cap like
  the postmortem trims in #67.
- **Evidence-gaps output drifted** off the three canonical incident-level gaps in
  `EXPECTED_REASONING.md`.

---

## 4. Deployment & verification state

- **Deployed backend:** `https://postmortem-backend-o1v2.onrender.com`. Bearer token
  required (prod token is **NOT in the repo and REDACTED here** — ask the user to paste
  each session; the local `dev-token` is rejected by prod). Provider `gpt-5.4-mini`.
- **Reusable scenario driver** (creates incident, uploads the 7 tutorial evidence files,
  starts a run, polls, dumps hypotheses/impact/timeline/postmortem/remediation): lived in
  the session scratchpad as `run_scenario.py` + `metrics.py`. Scratchpad is ephemeral —
  regenerate from the pattern in the previous handoff
  ([hypothesis-cap-verbosity-and-ui-polish-handoff.md](hypothesis-cap-verbosity-and-ui-polish-handoff.md))
  if gone. Run with `backend/.venv/Scripts/python.exe`, `TOK` env = pasted token.
- **Grading bar:** `tutorial/EXPECTED_REASONING.md` (7-item checklist) + goldens in
  `tutorial/scenario/`. Last live grade on `rca-5`: layered narrative correct, 100%
  verified citations, ES red herring surfaced 3/3 runs (the #69 fix). Full detail in
  project memory `tutorial-depth-tuning`.

---

## 5. Env / infra gotchas (save yourself the pain)

- **Backend tests:** `cd backend && .venv/Scripts/python.exe -m pytest -q`. `fresh_session`
  fixture skips schema-compat triggers. Per the user, full suite not required for scoped
  changes — run affected files. (Memory: `backend-test-infra`.)
- **Local run for the UI:** backend with `POSTMORTEM_DEV_BYPASS=1
  POSTMORTEM_DATABASE_URL=sqlite:///./preview.db` (no token needed), then **seed a scenario
  through the browser's BFF** (`POST /bff/api/scenarios/deploy-ambiguity/seed`) so it lands
  in the browser's visitor **workspace** — seeding via the raw API lands in a different
  workspace and the UI shows "incident not found" (tenancy, ADR 0017). Preview config:
  `.claude/launch.json` (frontend dev server) — untracked, safe to recreate.
- **Do NOT persist the prod token in `.env.local`** — the auto-classifier blocks it
  (correctly). Use dev-bypass + scenario seed for visual work.
- **`npm run lint` is broken** in the frontend (`next lint` mis-parses args on Next 16) —
  independent of any change; use `npm run typecheck` (`tsc --noEmit`) as the gate.
- **PR merges are squash merges** — a follow-up commit pushed *after* a squash merge is
  NOT on `main`; branch fresh off `origin/main` and cherry-pick (this bit us twice this
  session with #69 and #71).
- `prompt-tuning.md` at repo root is an untracked scratch brief — leave it alone.
- Windows / PowerShell primary shell; Bash tool available for POSIX.

---

## 6. Suggested next steps (for the architectural-docs focus)

1. **Write ADRs `0046+`** for the four undocumented decisions in §3 (esp. the
   quality-gated cap and the never-drop-red-herring rule). Follow the existing ADR format
   in `docs/adr/`.
2. **Reconcile the tutorial goldens** with the merged-red-herring reality, or record a
   decision to keep them aspirational.
3. Consider a short **feature catalog / architecture overview** doc (there isn't a single
   one — knowledge is spread across `context.md` + 45 ADRs + PRD). A one-page "how the
   pipeline fits together" could be the main reference the user is asking for.
4. Optionally cap impact-claim verbosity (mirror #67's postmortem trims).

## 7. Suggested skills

- **`improve-codebase-architecture`** — explicitly designed to work from `context.md`
  (CONTEXT.md) + `docs/adr/`; ideal for the "find architectural improvements / deepening"
  angle of the next session.
- **`grill-with-docs`** — stress-test a proposed architecture/decision against the existing
  domain model and update `context.md` / ADRs inline. Best fit for "engineering decisions".
- **`request-refactor-plan`** or **`to-issues`** — if the architectural review produces
  concrete work, turn it into an RFC / tracked issues.
- **`/code-review`** — before merging #71 or any new prompt/schema change.
- **`review`** — the repo's branch/spec review skill, to check changes against
  `tutorial/EXPECTED_REASONING.md` if the depth goldens are revisited.

## 8. Project memory (already persisted, auto-loaded next session)

`tutorial-depth-tuning` (RCA depth + cap/red-herring PRs #63–69), `token-cutdown-findings`,
`token-measurement-harness`, `backend-test-infra`, `e2e-stack-and-principal`. Index at
`~/.claude/projects/D--postmortem/memory/MEMORY.md`.
