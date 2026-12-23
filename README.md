# PostMortem AI

PostMortem AI investigates production incidents from logs, deploy notes, and on-call reports. A **builder** proposes competing explanations. A **falsifier** challenges each one against the evidence. The on-call engineer gets a provisional postmortem with line-level citations, the strongest objections, and a decision to make about root cause.

[Try the hosted demo](https://postmortem-frontend-euyq.onrender.com/incidents) · [See measured results](#measured-results) · [Walk through a search outage](tutorial/) · [Inspect the pipeline](backend/postmortem/services/stages.py)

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

**Run diagnostics.** HTTP logs carry a request ID. Run diagnostics show stage attempts, latency and warnings, plus role-level model-call records with prompt versions and provider-reported token usage. Retrieval traces distinguish evidence a role saw from the lines it cited. [Diagnostics API](backend/postmortem/api/analysis_runs.py) · [Diagnostics tests](backend/tests/test_api_diagnostics.py)

## Measured results

### What does the falsifier add?

The evaluation runs the same synthetic incident twice, with and without the challenge round. Both modes verified every reference they produced. On the ambiguous deploy, the multi-pass replay surfaced **3/3 expected pieces of counterevidence** in its challenges. One was a cache eviction that could explain extra database load. The falsifier challenged that alternative too: the pool queue was already growing two minutes before the eviction. Each pair below shows **multi-pass / builder-only**. [Recorded challenges](backend/scenarios/deploy-ambiguity/replay/falsification.json) · [Pool log](backend/scenarios/deploy-ambiguity/evidence/db-pool.log#L1-L4) · [Evaluation checks](backend/postmortem/evaluation.py)

| Offline replay | Verified references | Recorded role invocations | Passed all checks |
| --- | ---: | ---: | --- |
| Config drift | 17 / 17 | 8 / 5 | Yes / No |
| Dependency failure | 20 / 20 | 8 / 5 | Yes / No |
| Ambiguous deploy | 30 / 27 | 10 / 5 | Yes / No |
| Insufficient evidence | 0 / 0 | 2 / 2 | Yes / Yes |
| **Total** | **67 / 64** | **28 / 17** | **4 of 4 / 1 of 4** |

Three fixtures require a challenge for each hypothesis, which explains the baseline failures. On sparse evidence, both modes correctly declined to assign a cause. The role counts include deterministic steps such as ranking. Replay consumes zero provider tokens. To reproduce the table, choose **Evaluations → Run all evaluations** in a local instance without a provider key. [Scenario fixtures](backend/scenarios/) · [Evaluation runner](backend/postmortem/services/evaluation.py)

### What changed in live runs?

- **Hypothesis coverage.** Across three GPT-5.4-mini runs on the search outage, **100% of cited references** resolved to their source lines. Yet one run omitted Elasticsearch as a plausible alternative despite specific evidence against it. Raising the hypothesis ceiling from four to five still yielded four candidates each time. Changing the builder prompt to retain alternatives with distinct counterevidence surfaced Elasticsearch in **3/3 follow-up runs**. [Live-run review](https://github.com/sdv1708/postmortem/pull/69) · [Follow-up results](docs/LEARNINGS.md)
- **Inference cost.** In the GPT-4o-mini config-drift baseline, **5,221 of 6,474 recorded tokens were input (81%)**. The falsifier alone used 2,914 input tokens because each challenge repeated the evidence. Moving the shared evidence and timeline ahead of the hypothesis-specific text took cached input from **0 across two challenges to 2,304 across three**. The different call counts support a cache-reuse finding but prevent a like-for-like total-cost estimate. [Role-by-role measurements](handoffs/token-usage-cutdown-results.md)

## Design decisions and tradeoffs

| Decision | Benefit and cost |
| --- | --- |
| Give the falsifier the full incident evidence | It can find a contradiction in a source the builder overlooked. Each additional hypothesis can repeat a large input. A stable prompt prefix makes that repetition cacheable while preserving access to every line. [Retrieval](backend/postmortem/retrieval.py) · [Falsifier](backend/postmortem/falsification.py) |
| Bound the search for causes | Live runs allow up to **5 initial hypotheses** and disable alternative expansion by default. The causal stage allows **12 regular calls per role**, **1 repair per role**, **64 calls overall**, and **200 retrieved chunks per role invocation**. Hitting a required limit fails the stage and records the substep. A bundled replay can enable expansion to exercise that path. [Budget](backend/postmortem/reasoning.py) · [Replay configuration](backend/postmortem/services/scenarios.py) |
| Check references mechanically and judge support separately | Artifact ID, line range, and snippet equality can be checked exactly. Whether those words support a proposed cause takes a separate judgment. A reviewer can inspect both outcomes before accepting a hypothesis. [Verification](backend/postmortem/verification.py) |
| Set output ceilings by role | The live provider gets room for **4,096 builder tokens**, **2,048 per falsifier response**, and **1,024 per support verdict**. A truncated structured response can fail validation. Generous ceilings preserve room for valid answers while bounding a runaway response. In the recorded cache experiment, ordinary outputs already fit below the caps. [Current limits](backend/postmortem/provenance.py) · [Experiment](handoffs/token-usage-cutdown-results.md) |
| Run the analysis in the API process | A single FastAPI service can acknowledge a request and expose persisted stage progress without a separate worker deployment. If that process restarts, it can interrupt the active run. [Run scheduling](backend/postmortem/api/analysis_runs.py) · [Deployment](docs/DEPLOY.md) |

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
POSTMORTEM_DEV_BYPASS=1 python -m uvicorn postmortem.app:create_app --factory --reload --host 127.0.0.1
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
| Backend lint | From `backend/` with the virtual environment active, run `ruff check .`. |
| Backend suite, including agent stages and guardrails | From `backend/` with the virtual environment active, run `python -m pytest`. |
| Frontend lint, types and production build | From `frontend/`, run `npm run lint`, `npm run typecheck` and `npm run build`. |
| Browser workflow against the real API | From the repo root with the backend environment active, run `bash scripts/e2e.sh` with Playwright Chromium installed. Set `PLAYWRIGHT_BROWSERS_PATH` if it is outside `/opt/pw-browsers`. |

GitHub Actions runs every check above on each pull request and on each push to `main`. The end-to-end job runs offline, with no LLM key. [CI workflow](.github/workflows/ci.yml)

[Engineering retrospective](docs/LEARNINGS.md) · [End-to-end harness](scripts/e2e.sh)
