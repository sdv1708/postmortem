# Architecture review, 2026-12-22

Commit reviewed: `bb978a6` on branch `ci/github-actions`.

## 1. Verdict

The application is a correct demo of a review workflow. It is not an incident analysis system. Four facts support this verdict.

1. **The evaluation cannot detect a wrong answer.** A replay whose lead hypothesis is "Solar flare bit flips corrupted the load balancer" passes 13 of 13 checks.
2. **The system rejects long evidence.** The largest log that a run accepts is 6,806 lines. At that size each prompt is about 338,000 tokens, which is 2.6 times the 128,000-token window of the default model.
3. **The trust checks do not test trust.** A "verified citation" proves that a line range exists. The ranker gives a higher rank for more citations and a lower rank for a thorough challenge.
4. **No performance baseline exists.** The code records no latency per model call, no percentile, and no version key for a comparison.

The parts in section 9 are sound and stay.

## 2. Method and limits

Seven sub-agents ran in parallel, one area each. I then checked the main claims myself.

| Label | Meaning |
| --- | --- |
| **Checked** | I read the code or ran the probe myself. |
| **Measured** | A sub-agent ran it and reported the number. I did not rerun it. |
| **Read** | A sub-agent read the code. I did not open the line. |

Limits of this review:

- No call went to a live LLM provider. Live latency, live cost, and the live truncation rate are estimates.
- No test ran on Postgres. Each statement about Postgres behavior comes from the code, not from a run.
- Token counts use 4 characters for each token. The real count for logs with hex ids is probably higher.
- Times come from one Windows machine with a slow disk. Use the ratios, not the absolute seconds.

Probe scripts are in `.tmp/review/` (ignored by git).

## 3. Evaluation and claims

| # | Finding | Evidence | Label |
| --- | --- | --- | --- |
| E1 | No check uses the ground truth. | `ground_truth_postmortem.md` reaches only the LLM judge input (`services/evaluation.py:566`). A wrong-cause replay on `deploy-ambiguity` passes 13 of 13 checks. | Checked |
| E2 | The comparison "multi-pass 4 of 4, builder-only 1 of 4" is true by construction. | The baseline fails only `causal_challenge_coverage` and `counterevidence_coverage`. Both count rows that only the skipped step writes. | Checked |
| E3 | A falsifier that returns empty challenges passes. | The probe replaced each challenge on `config-drift` with an empty one. Result: PASS, "3/3 hypotheses challenged". | Checked |
| E4 | The offline evaluation scores the fixture author. | The replay JSON files are hand-written. `services/scenarios.py:109-121` hard-codes replay clients, so no code path runs a live model on a scenario that has expectations. | Read |
| E5 | The tutorial golden replay fails its own evaluation. | 2 of 13 checks fail (`hypothesis_multiplicity`, `alternative_consideration`). No test loads the tutorial scenario. | Checked |
| E6 | The LLM judge has no stored result and no validation. | No judge score exists in the repository. The judge input has no timeline and no citations, but the rubric asks for `timeline_accuracy`. The prompt tells the judge to score the baseline low (`services/evaluation.py:566-568`). | Read |
| E7 | Each live-run claim has a sample of 1 or 3. | "3/3 follow-up runs" has a 95% interval of 29% to 100%. No run output is stored. The scenario is the one used to tune the prompts. | Read |
| E8 | The evidence states its own answer. | `tutorial/scenario/evidence/oncall-slack.md:3`: "so the deploy is likely not the trigger". All 20 evidence files total 113 lines. | Checked (line count) |
| E9 | The citation tally omits counterclaim citations. | `config-drift` stores 20 references; the tally shows 17 (`services/evaluation.py:579-604`). | Measured |

README claims with a verdict other than "supported":

| README claim | Verdict |
| --- | --- |
| "Both modes verified every reference" | Misleading. See R1 below. |
| "3/3 expected pieces of counterevidence" | Tautology. The fixture and the replay cite the same 3 lines. A counterclaim with the text "n/a" scores 3/3. |
| "4 of 4 / 1 of 4" | Tautology (E2). |
| "100% of cited references resolved" across 3 live runs | Unsupported. No run record. True by construction (R1). |
| "Elasticsearch in 3/3 follow-up runs" | Unsupported. One sentence in `docs/LEARNINGS.md`. |
| "81% input tokens", cache 0 to 2,304 | Stale. One run before, one run after, on a 19-line incident, with prompts that changed since. |
| "Ordinary outputs already fit below the caps" | Stale. The experiment used other caps. |
| "GitHub Actions runs every check" | Pending. The workflow is on this branch only. |

Not measured at all: root-cause accuracy, role separation, timeline accuracy, citation precision and recall, false accusation rate, calibration, abstention quality, remediation quality, robustness to noise and length, run-to-run stability, real latency, and cost for each incident.

## 4. Reasoning pipeline and harness

One run makes 2 + 2N + K model calls in sequence, for N hypotheses and K impact claims. Each role gets one static prompt with all evidence inline. No role uses a tool.

| # | Finding | Evidence | Label |
| --- | --- | --- | --- |
| R1 | "Verified citation" cannot fail for model output. | `_resolve_ref` copies the snippet from the artifact (`services/stages.py:952`). The verifier compares that copy with the same artifact (`verification.py:70`). | Checked |
| R2 | The ranker rewards citation count and penalizes a thorough falsifier. | `ranking.py:143-154`. The same claim moved from score 1.85 (last) to 3.35 (first) with 4 citations and not 1. A critically refuted candidate (2.50) outranked the true cause with a thorough challenge (1.85). | Checked (formula), Measured (scores) |
| R3 | The support verdict is not independent. | Same client and model as the builder. It sees only the snippets that the builder selected. It is the largest rank term. | Read |
| R4 | Code does no temporal or causal reasoning. | Parsed timestamps feed only sorting, export, and prompt text. `prompt-tuning.md:44-47` records a falsifier that claimed an order of events that its own citation contradicts. The fix was a prompt sentence. | Read |
| R5 | The causal layer (mechanism, trigger, amplifier) is not a typed model output. | The builder writes it as a summary prefix (`rca.py:100`). The ranker then orders the layers of one causal chain as rivals. | Read |
| R6 | The LLM client is one blocking POST with a 60-second timeout. | `llm.py:103,158-164`. No retry, backoff, 429 handling, streaming, JSON-schema mode, tool calling, `finish_reason` check, or model for each role. | Checked |
| R7 | One HTTP 429 ends the run. | The second call came 0.05 ms after the 429. The HTTP error text went into the repair prompt as validation feedback. | Measured |
| R8 | One malformed support verdict replays the full causal stage. | With N = 3: builder 2 calls, falsifier 6, support 6. | Measured |
| R9 | Stage-6 calls have no record and no budget charge. | 9 provider calls produced 6 `ModelCallRecord` rows. | Measured |
| R10 | The default model is inconsistent. | `config.py:31` and `render.yaml` say `gpt-4o-mini`. `docs/LEARNINGS.md:61` says that model is under the quality bar. The README reports quality from GPT-5.4-mini. | Read |
| R11 | `PipelineStageRunner` is one class of about 1,320 lines with hidden shared state. | The recorder buffer assigns captures to roles by drain order (`stages.py:1376`). That blocks parallel calls. | Read |

## 5. Evidence ingestion at production size

| # | Finding | Evidence | Label |
| --- | --- | --- | --- |
| I1 | No retrieval exists. | The only reference to chunk text in the backend is the line that writes it (`services/stages.py:206`). `rca.py:153` renders the full body of each artifact, then the full timeline. | Checked |
| I2 | The chunk cap rejects the run. It does not limit the prompt. | 6,807 lines returns HTTP 422. `max_input_tokens_per_role` is 0, which means off (`reasoning.py:90`). | Checked (code), Measured (limit) |
| I3 | The largest accepted input overflows the default model. | 6,806 lines gives about 338,000 tokens in each of the facts, builder, and falsifier prompts. | Measured |
| I4 | The timeline doubles the prompt and writes one row for each line. | 100,000 lines make 99,438 `TimelineEvent` rows and the same number of `EvidenceRef` rows. A 9.5 MB log makes a 107 MB database. | Measured |
| I5 | Citation verification is quadratic. | `verification.py:63` splits the full body for each citation. 9.6 s at 10,000 lines, 35.7 s at 20,000, 891 s projected at 100,000. | Measured |
| I6 | The timestamp parser reads one log shape. | JSON lines, syslog, and a bracketed timestamp return no timestamp. `2026-11-03 14:02:11 PST` returns 14:02:11 UTC with `inferred=False`, an 8-hour error. | Checked |
| I7 | Ingestion has no limit and no decoding. | No limit on bytes, lines, or line length. Gzip bytes sent as text return 201 and store a garbage artifact. A 9.57 MB upload returns a 21.6 MB response. | Measured |
| I8 | A rare signal line has no priority. | At 100,000 lines the signal line is at token offset 1,271,724. Nothing ranks a rare WARN line above INFO noise. | Measured |

Measured growth (real chunking and prompt code):

| Lines | Size | Chunks (cap 200) | Builder prompt tokens | Ratio to a 128k window | Ratio to a 1M window |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 0.95 MB | 295 | 496,923 | 3.9 | 0.50 |
| 100,000 | 9.47 MB | 2,951 | 4,975,330 | 38.9 | 4.98 |
| 1,000,000 | 94.88 MB | 29,417 | 50,154,323 | 391.8 | 50.2 |

## 6. Storage and run execution

| # | Finding | Evidence | Label |
| --- | --- | --- | --- |
| S1 | Postgres is the production engine and has zero test coverage. | CI and all tests use SQLite (`ci.yml:42,84`, `conftest.py:17`). `render.yaml` points production at Neon. | Read |
| S2 | Import of `postmortem.app` opens the configured database. | `app = create_app()` at `app.py:120`. `Settings.from_env()` loads `.env`. Startup runs `create_all`, schema DDL, and `reconcile_interrupted_runs`. | Checked |
| S3 | Startup reconciliation fails each queued or running run, with no owner check. | `services/analysis.py:606-663`. A second process start during a live run produced the row `status=succeeded` with `failure_code=server_restarted`. | Checked (code), Measured (race) |
| S4 | A transaction stays open across model calls. | Commits occur only at stage boundaries (`run_executor.py:128-130`). With 2 s of simulated latency, a second writer waited up to 15.4 s and 2 of 21 writes failed with `database is locked`. | Checked (code), Measured (waits) |
| S5 | No queue, concurrency cap, cancellation, or run timeout. | Runs execute in FastAPI `BackgroundTasks` (`api/analysis_runs.py:132`). 20 runs at once: 3 succeeded, 13 failed, 4 stayed `queued`. | Checked (code), Measured (20 runs) |
| S6 | No versioned migration. | `ensure_schema_compatibility` runs at each start. One start with no schema change ran 79 statements, with 13 DROP and 22 CREATE. On Postgres it drops and adds a CHECK in 2 transactions (`db.py:281-287`). | Measured (SQLite), Read (Postgres) |
| S7 | A new database and an upgraded database have different schemas. | `decided_at` has no zone on the ALTER path. Old databases never get the `action_items` CHECKs. | Read |
| S8 | SQLite hides errors that Postgres raises. | Foreign keys are off on SQLite connections. `model_provider` is VARCHAR(64) and can receive 68 characters. A hypothesis title has no maximum; the column is VARCHAR(255). | Measured (pragma), Read |
| S9 | A stage retry repeats each paid call of that stage. | `run_executor.py:179-209`. | Read |
| S10 | The read models have N+1 queries. | One page view of a finished incident: 11 requests, 143 SQL statements. At 5,000 lines the timeline endpoint runs 5,005 statements and returns 3.0 MB. | Measured |

## 7. Performance and measurement

| # | Finding | Evidence | Label |
| --- | --- | --- | --- |
| P1 | No latency exists for a model call. | `ModelCallRecord` has no timing field (`models.py:244-269`). No time to first token. No `finish_reason`, so truncation is invisible. | Read |
| P2 | No aggregation exists. | No percentile, no metrics export, no benchmark script, no load test. `scripts/` holds only `e2e.sh`. | Read |
| P3 | No version key supports a comparison. | `pipeline_version` is the constant `mvp-0`. No git commit is stored. | Read |
| P4 | Stage `duration_ms` includes the commit that opens the stage. | Recorded 111 to 660 ms for 3 to 75 ms of work. | Measured |
| P5 | Pipeline overhead with no model is small. | 21 to 78 ms for each bundled scenario on in-memory SQLite. The model calls are the cost. | Measured |
| P6 | A live run at 5 hypotheses is about 58 s in sequence (estimate). | 15 calls. With fan-out the estimate is about 26 s. | Estimate |
| P7 | Time to first result equals time to complete. | The page shows sections only at a terminal status. | Read |
| P8 | The hosting plan cannot hold an objective. | Render free plan: each service sleeps after 15 minutes and can restart at any time. A restart stops the run in the API process. | Read |

## 8. Prior audit and ADRs

- The audit PDF lists 49 findings (13 P1, 27 P2, 9 P3) against commit `323ea75`.
- Status at `bb978a6`: 5 fixed, 1 partly fixed, 43 open. 10 of the 13 P1 findings are open.
- Fixes for PM-010, PM-011, and PM-012, and a follow-up for PM-003 (`9a79b61`), exist only on the branch `fix/pm-002-sqlite-counterclaim-check`. I checked that the branch contains them.
- 35 of the 45 ADRs state a demo or MVP scope. No ADR sets a capacity target, an SLA, a concurrency model, a migration method, or a retention rule.
- ADR 0020 names a storage boundary that the code does not have. ADR 0008 defers vector retrieval until evaluations show a need, but no retrieval and no retrieval evaluation exist.
- Evidence text goes to the provider with no redaction of secrets or personal data (ADR 0030 defers it).
- Tenancy is not an authorization boundary. The code makes a workspace for each visitor from a client header, behind 1 shared token.

## 9. Parts to keep

- Line-addressed citations that the server resolves from immutable artifacts. The model never supplies snippet text.
- Strict Pydantic output contracts with `extra="forbid"`.
- `BudgetLedger` and `targeted_repair` as concepts, with coded failures.
- The role Protocols and the fake clients. They made each offline probe in this review possible.
- `ModelCallRecord` and `RetrievalTrace` as the provenance model.
- The deterministic composer, the provisional status, and the human conclusion with typed causal roles.
- The atomic queued-to-running claim (`services/analysis.py:492`).
- The isolated evaluation runner and its metadata columns.

## 10. Target architecture

```mermaid
flowchart LR
    U["Upload<br/>stream, gzip, decode"] --> P["Parse<br/>format, time, level, service"]
    P --> T["Template mining<br/>counts, first and last time"]
    T --> X[("Postgres<br/>line store, index, queue")]
    T --> S["Signals<br/>new template, rate change, burst"]
    X --> I["Investigator loop<br/>tools, step budget"]
    S --> I
    I -->|record_finding| G["Gates<br/>citation, temporal, entailment"]
    G --> V["Reviewer<br/>second model, own tools"]
    V --> K["Ranker<br/>one rank for each causal chain"]
    K --> C["Deterministic composer"]
    I -.->|request_evidence| H["Human"]
```

| Layer | Today | Target |
| --- | --- | --- |
| Storage | SQLite in tests, untested Postgres in production, DDL at start | Postgres 16 for development, CI, and production. Alembic migrations. |
| Execution | `BackgroundTasks` in the API process | A worker process. A Postgres queue with `FOR UPDATE SKIP LOCKED`, a lease, and a heartbeat. Resume from the last finished step. No open transaction during a model call. |
| Ingestion | One JSON string into one `Text` column | Streamed upload with gzip and encoding detection. A line store with size limits. |
| Parsing | ISO timestamp at line start only | Format detection (JSON lines, logfmt, syslog, bracketed, epoch). Time zone with stated uncertainty. |
| Reduction | None | Template mining. 100,000 lines become some hundreds of templates with counts and time ranges. |
| Signals | None | Deterministic detectors: a template that is new after a change, a rate change, an error burst, a rare line. Change events from deploy and flag notes. |
| Retrieval | All evidence inline | An index on time, level, service, template, and text. Queries return line ranges. |
| Reasoning | Fixed chain of static prompts | An investigator loop with tools: `search_logs`, `fetch_lines`, `list_changes`, `compare_windows`, `template_stats`, `record_finding`, `request_evidence`. A step budget and a token budget. Recorded trajectories for replay. |
| Gates | Range-exists check | Three gates inside `record_finding`: the citation exists, the cause is before the effect in parsed time, and a second model judges that the lines support the claim while it also sees the contradicting lines. |
| Review | Same model challenges with the same prompt | An independent reviewer on a second model with its own tool access. An uncited counterclaim has no weight. |
| Ranking | Sum of weights that rewards citation count | One rank for each causal chain, from distinct evidence, temporal fit, and the reviewer result. |
| LLM client | One blocking POST | Async client. Retry with backoff. Strict JSON schema or tool calls. `finish_reason` check. A model for each role. One record for each provider call with latency, tokens, cached tokens, and cost. |
| Telemetry | Stage time that includes commit time | A `run_metrics` row for each run with the git commit. Percentiles by version and evidence tier. |

Two honest limits of this target:

- An investigator loop has more variance in cost and in stop behavior than a fixed chain. The step budget, the gates, and recorded trajectories limit that risk. They do not remove it.
- The first measured scores will be low. Published strict scores for strong models on hard public RCA benchmarks are 10% to 35% (OpenRCA, ITBench).

## 11. Evaluation design

**Scenario schema.** Each scenario has gold labels:

- `gold.factors[]`: role (mechanism, trigger, amplifier), statement, aliases, and gold evidence lines.
- `gold.rejected_alternatives[]` with the lines that refute each one.
- `distractors[]` with a kind (misleading note, unrelated deploy, noise burst).
- `timeline[]` with a UTC time, a tolerance, and a required flag.
- `abstain`, `evidence_gaps`, `remediation[]` linked to a factor, and `forbidden_claims[]`.
- `tier`, `provenance`, and `generator_seed`.

**Rubric.** Each dimension has a score from 0 to 4.

| Dimension | Method |
| --- | --- |
| Root-cause match: lead hypothesis against the gold mechanism | A judge matches statements. The score is then deterministic. |
| Role separation: mechanism, trigger, amplifier | Same |
| Citation precision and recall against gold lines | Deterministic |
| Timeline: required events, tolerance, order | Deterministic |
| False accusation: a distractor stated as the cause | Deterministic after the match |
| Abstention and calibration (Brier score) | Deterministic |
| Counterclaim validity: the statement follows from its cited lines | Judge |
| Remediation actionability | Judge |

Latency, cost, stability across repeats, and recall by evidence size are operational metrics. They are reported apart from the rubric.

**Judge validation.** Two people label 60 outputs, including planted wrong-cause outputs. A judged dimension is published only if the weighted kappa between the judge and the people is 0.6 or more. The judge uses a model family that the pipeline does not use, and it does not see the pipeline version.

**Dataset tiers.**

| Tier | Source | Size | Use |
| --- | --- | --- | --- |
| T0 smoke | Replay fixtures plus evaluator mutation tests (a wrong-cause replay must fail) | 8 to 12 | CI, no key |
| T1 real telemetry | RCAEval RE3 and RE2 (MIT and CC BY 4.0). Real logs from fault injection on 3 microservice systems, up to 314,000 log lines for each case. Labeled service, fault type, and injection time. | About 30 cases | Main score |
| T2 real postmortems | Wikimedia incident reports (CC BY-SA). Evidence is reconstructed, so it is synthetic evidence with a real ground truth. | 5 to 8 | Trigger and mechanism separation |
| T3 long | One incident at 10,000, 100,000, and 1,000,000 lines with gold lines at known offsets | 3 sizes, several seeds | Recall against size |
| T4 adversarial | Misleading note, unrelated deploy, missing log with expected abstention, mixed time zones, 2 faults, conflicting timestamps, instructions inside a log line | 10 to 15 | Robustness |
| Held-out | 30% of T1 and T2, never used for tuning | | Release only |
| Optional | OpenRCA Bank and Market (CC BY-NC, fetched at test time, never committed) | | Comparison with published baselines |

Two limits of the data:

- No public dataset has change notes or on-call notes. Each T1 case needs a written deploy note and 2 or 3 distractor notes. The logs are real; the notes are synthetic. Each scenario states that in `provenance`.
- RCAEval comes from fault injection on demonstration systems, not from a company's production incidents. The volume and the shape are production-like. The origin is not.

**Statistics.** 5 live repeats for each scenario and version. A 95% bootstrap interval, resampled by scenario. A paired bootstrap between versions on the same scenarios. No published delta whose interval includes 0.

## 12. Service level objectives

Each "now" value is a local measurement or an estimate. Each objective is a first target that needs a hosted baseline.

| Indicator | Now | First objective |
| --- | --- | --- |
| Interactive GET at the backend | p50 5 to 25 ms, local, in-process | p50 ≤ 100 ms, p95 ≤ 300 ms, p99 ≤ 1 s |
| Page view of a finished incident | 11 requests, 143 SQL statements | ≤ 5 requests, ≤ 15 SQL statements, p95 ≤ 1.5 s warm |
| Timeline payload at 5,000 lines | 3.0 MB, 5,005 SQL statements | ≤ 200 KB for each page, ≤ 5 SQL statements |
| Ingestion throughput | About 10 MB/s local, store only | ≥ 5 MB/s with parsing; 1,000,000 lines accepted in ≤ 60 s |
| Run, small (under 1,000 lines) | About 58 s (estimate) | First result p95 ≤ 15 s. Complete p50 ≤ 45 s, p95 ≤ 90 s. |
| Run, medium (100,000 lines) | Rejected with HTTP 422 | First result ≤ 60 s. Complete p95 ≤ 5 min. |
| Run, large (1,000,000 lines) | Rejected with HTTP 422 | First result ≤ 3 min. Complete p95 ≤ 15 min. |
| Queue wait | Not reported | p95 ≤ 2 s |
| Run success rate | Not measured | ≥ 99% with no provider outage; 0 stranded runs |
| Cost for each run | Not measured | A stated p95 for each tier, set after the first live baseline |
| Quality guardrail | None with ground truth | No rubric dimension drops by more than its confidence interval between versions |

For reference, published research figures for LLM agents: 72 s mean time to diagnosis on ITBench, and 9 to 59 s for each case on AIOpsLab. Vendor figures exist but have no stated method.

## 13. Side effect during this review

One sub-agent ran `pytest` on 2 test files with no `POSTMORTEM_DATABASE_URL` override. Because of S2, that import connected to the Postgres database in `.env` and ran the startup sequence one time: `create_all`, the schema DDL, and `reconcile_interrupted_runs`. The effect equals one backend restart. A run that was queued or running at about 15:15 local time on 2026-12-22 now has the status `failed` with the code `server_restarted`. I did not connect to that database to check.

The brief pointed the agent to a note about this trap and did not state the rule. The first item of the plan removes the trap from the code.

## 14. Not checked

- Live provider behavior: latency, cache hits, truncation rate, and JSON-schema support at the configured endpoint.
- Postgres and Neon behavior, and Render deploy overlap.
- The browser at large upload sizes. The Next.js server did not run.
- The audit statuses. A sub-agent set 42 of the 49 statuses from a line read at this commit. The other 7 rest on an unchanged file and the audit's own reproduction. I did not rerun any audit reproduction.
- If the replay fixtures began as real model output. The commit history shows manual edits.
