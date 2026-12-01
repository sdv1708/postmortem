# PostMortem AI

PostMortem AI investigates production incidents from logs, deploy notes, and on-call reports. A **builder** proposes competing explanations. A **falsifier** challenges each one against the evidence. The on-call engineer gets a provisional postmortem with line-level citations, the strongest objections, and a decision to make about root cause.

[Try the hosted demo](https://postmortem-frontend-euyq.onrender.com/incidents) · [Walk through a search outage](tutorial/) · [Inspect the pipeline](backend/postmortem/services/stages.py)

## Agent architecture

The causal analysis in stage 3 gives the falsifier access to the full incident evidence, including lines the builder never cited. The support verifier judges whether a candidate’s cited lines support its claim. The ranker weighs that support alongside counterevidence, assumptions, and gaps. [Falsifier](backend/postmortem/falsification.py) · [Ranker](backend/postmortem/ranking.py)

```mermaid
flowchart LR
    B["Builder<br/>Propose causes"] --> F["Falsifier<br/>Challenge each cause"]
    E["Incident evidence"] --> B
    E --> F
    F --> V["Verify references<br/>and assess support"]
    V --> R["Rank candidates<br/>for review"]
```

The executor records progress and timing for each of the six stages. Only the first three may introduce factual claims. [Stage contract](backend/postmortem/pipeline.py)

| Stage | Result |
| --- | --- |
| 1. Normalize evidence | Source-aware chunks with stable artifact IDs and line ranges. |
| 2. Extract incident facts | A timestamp-derived timeline and cited impact claims, recorded before causal analysis. |
| 3. Analyze causal hypotheses | Up to five initial explanations by default, each with a challenge, a support judgment, and a deterministic advisory rank. |
| 4. Verify citations | A final audit checks the artifact, line bounds, and exact snippet against stored evidence. |
| 5. Draft the postmortem | A deterministic composer assembles the provisional report from the run's recorded findings. |
| 6. Flag unsupported claims | The audit reuses hypothesis support judgments, checks impact claims, and flags weak support for the reviewer. |

**Human review.** The reviewer inspects supporting and contradicting lines, accepts hypotheses, then finalizes one failure mechanism with optional triggers or amplifiers. If later evidence changes that decision, the reviewer can dispute it and append a superseding conclusion. Both decisions remain in the record. [Conclusion lifecycle](backend/postmortem/services/conclusions.py)

**Guardrails.** The causal stage limits model calls and retrieved chunks. A malformed role response can receive a targeted repair. Exhausting that allowance or a reasoning budget produces a recorded failure with the affected substep. [Reasoning budget](backend/postmortem/reasoning.py) · [Run executor](backend/postmortem/services/run_executor.py)

**Run diagnostics.** HTTP logs carry a request ID. Run diagnostics show stage attempts, latency and warnings, plus role-level model-call records with prompt versions and provider-reported token usage. Retrieval traces distinguish evidence a role saw from the lines it cited. [Diagnostics API](backend/postmortem/api/analysis_runs.py) · [Diagnostics tests](backend/tests/test_api_diagnostics.py)

## Measured results

| Question | Recorded result |
| --- | --- |
| Do citations resolve to the source? | **100% of cited references verified** across three live GPT-5.4-mini runs on the search outage fixture. One run still omitted a plausible Elasticsearch explanation. After a builder prompt change, all three follow-up runs surfaced it. [Live-run review](https://github.com/sdv1708/postmortem/pull/69) · [Follow-up results](docs/LEARNINGS.md) |
| Can repeated challenges reuse input? | On the same config-drift incident, GPT-4o-mini reported **0 cached input tokens** across two falsifier calls before prompt reordering and **2,304** across three afterward. Putting shared evidence and timeline first let later calls reuse that prefix. The differing call counts limit any comparison of total cost. [Per-role measurements](handoffs/token-usage-cutdown-results.md) |

**Reproduce the comparison offline.** In the app’s **Evaluations** view, choose **Run all evaluations**. On the four bundled scenarios, the multi-pass replay passed all checks on **4/4** and verified **67/67** source references. The builder-only baseline passed **1/4** and verified **64/64**. Both correctly declined to assign a cause in the insufficient-evidence case. The other three fixtures require each hypothesis to be challenged, a step the baseline deliberately skips. These results exercise the workflow against known examples. [Scenario fixtures](backend/scenarios/) · [Evaluation runner](backend/postmortem/services/evaluation.py)

## Inside an investigation

In the synthetic search outage, a deploy begins at 14:00 and search starts returning 503s minutes later. Rolling back the deploy leaves the errors in place. At 14:06 the connection pool has **20 active connections, zero idle, and 180 requests waiting**. When the on-call engineer disables a separately released feature flag, the pool drains and search recovers. [Search log](tutorial/scenario/evidence/search-api.log#L1-L10) · [On-call thread](tutorial/scenario/evidence/oncall-slack.md#L2-L7)

The reference postmortem distinguishes the **failure mechanism** (pool exhaustion), the **trigger** (a flag enabled an unindexed facet query), and the **amplifiers** (retries and flash-sale traffic). It also records that the team had no direct measurement of connection hold time. Each distinction changes what an engineer would fix. [Reference postmortem](tutorial/scenario/ground_truth_postmortem.md) · [Reasoning checklist](tutorial/EXPECTED_REASONING.md)

## Run locally

Use Python 3.11+ and Node.js 20.9+. From the repository root, run these commands in two terminals (POSIX shell).

**API** · FastAPI, SQLAlchemy, local SQLite

```sh
cd backend
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
POSTMORTEM_DEV_BYPASS=1 python -m uvicorn postmortem.app:app --reload --host 127.0.0.1
```

**Web** · Next.js, React, TypeScript

```sh
cd frontend
npm ci
POSTMORTEM_API_ORIGIN=http://127.0.0.1:8000 npm run dev
```

Open `http://localhost:3000/incidents`, find **Ambiguous deploy-related API error spike**, and choose **Seed demo scenario**. Seeding creates the incident and runs the bundled replay. Open a hypothesis and follow its citation back to the uploaded lines.

For live analysis of your own evidence, set `POSTMORTEM_LLM_API_KEY` and `POSTMORTEM_LLM_MODEL` in the repo-root `.env`. Use `POSTMORTEM_LLM_BASE_URL` for an OpenAI-compatible endpoint. For hosted deployments, configure `POSTMORTEM_API_TOKEN` on both services and keep the development bypass disabled. The Next.js server attaches the token when forwarding browser requests. [Configuration](backend/postmortem/config.py) · [Render and Postgres deployment](docs/DEPLOY.md)

## Verify the project

| Check | Command |
| --- | --- |
| Backend suite, including agent stages and guardrails | From `backend/` with the virtual environment active, run `python -m pytest`. |
| Frontend types and production build | From `frontend/`, run `npm run typecheck` and `npm run build`. |
| Browser workflow against the real API | From the repo root with the backend environment active, run `bash scripts/e2e.sh` with Playwright Chromium installed. Set `PLAYWRIGHT_BROWSERS_PATH` if it is outside `/opt/pw-browsers`. |

[Architecture decision records](docs/adr/) · [Engineering retrospective](docs/LEARNINGS.md) · [End-to-end harness](scripts/e2e.sh)
