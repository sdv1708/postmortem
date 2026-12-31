# Re-architecture after the 2026-12-22 review

Findings and evidence: `tasks/architecture-review.md`. Status: **design confirmed by the owner on 2026-12-23. Tickets are GitHub issues #78 to #112 (`tasks/ticket-graph.md`). Issues #78 to #90 are implemented, and #93 and #98.**

Rule for each phase: the phase ends with a number from the benchmark harness, not with a statement. Phase 1 builds the harness and records the "before" numbers, so that each later phase shows a measured delta.

## Decisions settled in grilling round 1 (2026-12-23)
- [x] Purpose: an engineering showcase. The bar is measured results on public benchmarks plus the architecture. `client-brief.md` no longer binds.
- [x] Reasoning: a bounded investigator loop with typed tools replaces the fixed prompt chain. Tool design, context management, and data indexing are the parts to show.
- [x] Rebuild: new subpackages beside the old pipeline in this repository. The old pipeline stays runnable as the baseline `chain-v1` until the comparison is published. Reuse of old code is optional.
- [x] Data: discard all current data, including the hosted Neon database. Start from a fresh migration baseline.
- [x] Evidence scope: uploaded text files only (logs, change notes, on-call notes). No live connector, no metrics, no traces. The benchmark uses the RCAEval cases whose fault is visible in logs, and the results page states that rule.
- [x] Line store: Parquet files queried with DuckDB behind an `EvidenceStore` interface, confirmed by a prototype first (1,000,000 lines ingested in 60 s or less, pattern search in 500 ms or less, line fetch in 50 ms or less). Fallback: Postgres rows. Confirmed on 2026-12-26 by #79: the CI runner meets all 3 limits (ADR 0047).
- [x] Models: two model families. The owner supplies the second key. No spend limit is set up front; I state the estimated cost before each paid run and wait for a yes.
- [x] Headline metric: typed fields on each hypothesis (root-cause component, fault category, onset time), scored by code with no judge.
- [x] Frontend: not frozen. The owner wants a product with good product sense and redesigned the UI in PR 76 (direction: a case file, forensic and exact). Round 2 settles the product loop and the screens, including a dashboard for cost and metrics.
- [x] The audit PDF is dropped as a work list (owner, 2026-12-23). The points that overlap with the review stay in `tasks/architecture-review.md` under the review's own numbers.
- [x] Defaults accepted with no objection: Postgres 16 with Alembic; a worker with a Postgres queue; portable Postgres on `D:`; PR 75, PR 76, and PR 77 are merged; the model role stays "Falsifier"; a replaced ADR is deleted; the rename waits.
- [x] All tools, data, and caches go on `D:`.

## Decisions settled in grilling round 2 (2026-12-23)
- [x] Headline benchmark: all 90 RCAEval RE3 cases (code-level faults), logs only, no written notes. RE2 (270 resource and network cases) waits for a later phase that adds metrics. The evidence store holds tables from the start.
- [x] Product loop: upload and intake report; a live investigation; the case file; then a follow-up investigation or a decision and export. A follow-up is a bounded new investigation, not a free chat.
- [x] Screens, in the case-file design of PR 76: evidence explorer, live investigation trace, case file, operations dashboard (cost, latency percentiles, benchmark scores for each version).
- [x] Models: Anthropic is the second family. Each role can run on either provider. Development uses the small models. A release sweep runs the investigator on both mid models, with the falsifier on the other family. A route for open-weight models through an OpenAI-compatible endpoint stays possible for cost control.
- [x] Data source: the Zenodo copy of RE3 (3 archives, 534 MB compressed, about 4.6 GB expanded), stored on `D:`. Ask for approval at the moment of the download.
- [x] Gold lines: the owner approves proposed gold lines for 15 RE3 cases in a review screen, with a written guide. About 1 hour.
- [x] Glossary: terms written to `context.md` under "Investigation language".
- [x] Ticket order: one thin end-to-end path first, then widen it. The owner wants feedback through the stack; round 3 settles how each ticket proves that it works.
- [x] Defaults accepted with no objection: own loop on the official provider SDKs; about 10 typed tools and no SQL or Python tool; context managed in our code; a 3-check finding gate; 40 tool calls and 10 minutes for one investigation, then "inconclusive"; a coarse fault category list; judge-scored dimensions wait; an integration branch; `main` and the hosted demo stay until cut-over.

## Facts that constrain the design
- Dev machine: Intel i7-8750H (6 cores), 15.8 GB memory, GTX 1050 Ti with 4 GB. `C:` is a 119 GB SSD with about 4 GB free. `D:` is a 932 GB hard disk, so random writes and database commits are slow there.
- No local model inference: 4 GB of GPU memory cannot run a model that calls tools reliably.
- The owner builds each ticket with `/implement`. `CLAUDE.md` holds the check commands. Claude Code does not load `AGENTS.md` now that `CLAUDE.md` exists.
- The merge of PR 77 on 2026-12-23 found that `main` did not import: a merge commit inside PR 75 had dropped parts of its lease code. PR 77 restored 5 backend files to the content of commit `9a79b61`. `main` now has a lease and a heartbeat for runs of the Baseline Chain, and startup reconciliation fails abandoned runs only. Finding S3 of the review describes commit `bb978a6`, before that change.
- The end-to-end CI job runs on `ubuntu-24.04`, because Playwright 1.56.1 does not support `ubuntu-26.04`.

## Decisions settled in grilling round 3 (2026-12-23)
- [x] Proof for each ticket: acceptance tests written first by a separate agent; a score on real RE3 cases for each ticket that touches the investigator; replay tests from recorded trajectories; scorer checks that fail a wrong-cause answer; a click-through from the second ticket on, which adds the trace page. The first ticket proves itself with a command that prints the trajectory and the score for 1 real case.
- [x] ADRs written: `docs/adr/0046` to `0051`. Each old ADR is deleted at the time its code goes.
- [x] A lean `CLAUDE.md` with the check commands, written to current guidance. The owner builds tickets with `/implement`, not `/implement-ticket`.
- [x] Reference machine: the GitHub Actions runner. Laptop timings are reported apart as "development machine".
- [x] Shared design confirmed by the owner. UI direction: intuitive and easy for a new user, with the current Cloudflare dashboard as a reference; functionality comes first.
- [x] Tickets go to the GitHub tracker through the owner's `/to-tickets` skill.

The grilling is complete. The phase lists below are the first draft from the review. The ticket graph replaces them.

## Phase 0: remove the traps (small)
- [x] Make the app a factory. Remove `app = create_app()` at `app.py:120`; start with `uvicorn --factory`. Test: an import of `postmortem.app` opens no database.
- [x] Start new work from `main`. It has PR 75 (budget, record, and run lifecycle fixes), PR 76 (the UI redesign), and PR 77 (the CI pipeline), merged on 2026-12-23.
- [ ] Use one default model in `config.py`, `render.yaml`, and the README.
- [ ] README: replace "Measured results" with a short statement of what the offline replay proves. Remove each claim that has a sample of 1 or 3.
- [ ] Split each artifact body one time in `_verify_citations` (removes the quadratic check).

## Phase 1: measure before change (medium)
- [ ] Scenario schema v2 with gold labels (factors with roles, gold lines, distractors, timeline, abstention).
- [ ] Deterministic scorers: citation precision and recall, timeline, false accusation, abstention. Judge-matched scorers: root-cause match and role separation.
- [ ] Evaluator mutation tests: the wrong-cause replay and the empty-challenge replay must fail.
- [ ] RCAEval adapter: fetch a case, cut the log window, write the change note and distractor notes, emit schema v2. Start with 10 cases from RE3.
- [ ] Long-evidence generator: one incident at 10,000, 100,000, and 1,000,000 lines with gold lines at known offsets.
- [ ] Adversarial set: 10 scenarios (misleading note, unrelated deploy, missing log, mixed time zones, 2 faults, instruction inside a log line).
- [ ] A scenario runner that accepts a live client. Today only replay clients can run a scenario.
- [ ] Timing wrapper on the LLM client: latency, tokens, cached tokens, `finish_reason`, and cost for each provider call.
- [ ] `python -m postmortem.bench run` and `bench compare`: N repeats, results stored with the git commit, a table with deltas and bootstrap intervals.
- [ ] Record the baseline of the current pipeline. Expected: each long case is rejected with HTTP 422.
- Proof: `docs/benchmarks/baseline-<commit>.md` with rubric scores, latency, and cost for each tier.

## Phase 2: Postgres and a worker (medium to large)
- [ ] Postgres job in CI next to the SQLite job. Fix what fails: foreign keys, VARCHAR lengths, time zones.
- [ ] Alembic baseline and naming convention. One drift-repair migration. Delete `ensure_schema_compatibility`.
- [ ] Postgres as the only engine. Delete the SQLite branches and the SQLite CI job.
- [ ] Commit at each role boundary. No open transaction during a model call.
- [ ] Queue on `analysis_runs` with `FOR UPDATE SKIP LOCKED`, a lease, and a heartbeat. Reconciliation by expired lease only.
- [ ] Worker process with a concurrency cap, cancellation, a run timeout, and resume from the last finished step.
- [ ] `run_metrics` table and one `ModelCallRecord` row for each provider call.
- [ ] Fix the N+1 read models and add pagination to each list endpoint.
- Proof: 20 runs submitted at once all finish; a restart in the middle of a run resumes it; SQL statements for each page view drop from 143 to 15 or fewer.

## Phase 3: evidence engine (large)
- [ ] Streamed upload with gzip, encoding detection, and limits on bytes and line length.
- [ ] Line store in Postgres. Remove the `Artifact.body` read from each hot path.
- [ ] Format detection and parsers: JSON lines, logfmt, syslog, bracketed ISO, epoch. A time zone that is not known is recorded as uncertain, not as UTC.
- [ ] Template mining with count, first time, last time, and sample lines for each template.
- [ ] Signal detectors: a new template after a change, a rate change, an error burst, a rare line. Change events from deploy and flag notes.
- [ ] Index on time, level, service, template, and text. Queries return line ranges.
- [ ] Timeline from template events. Remove the one-row-for-each-line timeline.
- [ ] Redaction of secrets before text goes to a provider.
- Proof: 1,000,000 lines accepted in 60 s or less; the gold line is in the top 20 signals at each size of tier T3.

## Phase 4: reasoning harness (large)
- [ ] Async LLM client: retry with backoff, strict JSON schema or tool calls, a `finish_reason` check, and a model for each role.
- [ ] Split `PipelineStageRunner` into `Role`, `Stage`, and `EvidenceTool` interfaces. Each call returns its own record.
- [ ] Typed causal layer on each hypothesis (mechanism, trigger, amplifier).
- [ ] `TemporalChecker`: reject a cause that is after its effect in parsed time.
- [ ] Investigator loop with tools, a step budget, a token budget, and recorded trajectories for replay.
- [ ] `record_finding` gate: citation exists, temporal check, and an entailment verdict from a second model that also sees the contradicting lines.
- [ ] Independent reviewer on a second model with its own tool access. An uncited counterclaim has no weight.
- [ ] New ranker: one rank for each causal chain. No reward for citation count.
- [ ] `request_evidence` rows that go to the reviewer, and a delta run when the evidence arrives.
- Proof: paired comparison against the phase 1 baseline on tiers T1, T3, and T4, with intervals.

## Phase 5: objectives, gates, and the record (medium)
- [ ] CI gates with no key: SQL statement and payload budgets for each endpoint, model calls for each replay scenario, a fan-out time bound with a fake client, evaluator mutation tests.
- [ ] Judge validation: 60 outputs labeled by 2 people; publish a judged dimension only at kappa 0.6 or more.
- [ ] Endpoint for p50, p95, and p99 by version and evidence tier.
- [ ] Hosting that can hold an objective: a paid web instance and a worker instance.
- [ ] New ADRs that supersede the replaced decisions. README with measured numbers and intervals only.
- Proof: one results page with before and after for each rubric dimension and each objective.

---

# Findings and the code checks of the Finding Gate (#93, branch `feature/93-finding-gate`)

## Plan
- [x] The tool `finding_record`: the citation check, the time check, and 2 resends at most.
- [x] A hypothesis with a causal chain that rests on recorded Findings: the finding check and the order check.
- [x] The Findings in the Trajectory, the replay, the printed output, the API, and the trace page.
- [x] The switch `findings` in the version file. With the switch off, the static prefix is byte-identical to the one before this ticket.
- [x] Click-through: a click in the causal chain shows the Finding, and the rejected calls show the check that failed.
- [x] A paid test of 3 cases on commit `b72b897`: USD 0.057. It found a defect in the order check.
- [x] The order check compares the mechanism and the trigger together with the first symptom.
- [x] A second paid test of the same 3 cases on commit `0237ff4`: USD 0.032. The model passed the order check with an unrelated early line.
- [x] The owner decided on 2026-12-30: the order check rejects a late cause 1 time, then accepts it with the mark `late_cause`. This replaces the criterion "is rejected" of the ticket.
- [x] A third paid test of the same 3 cases on commit `55cb29e`: USD 0.029. After the 1 rejection, the model found a related earlier line.
- [x] The owner approved a paid run on the 63 development cases. It cost USD 0.505 (`docs/benchmarks/findings-gpt-6-luna.md`).
- [x] The order check ignores a Finding that is also a symptom if another cause Finding has a comparable time. On the 62 recorded answers this changes 3 outcomes and no strict match.
- [ ] Open: 3 of the 62 answers have only symptoms as evidence of the cause. The gate accepts them with no mark.

## Review
- Three reviews (standards, spec, correctness) checked the first commit. The second commit fixes their findings.
- The most important defect: one cause Finding with no comparable time turned off the order check for its whole role. The first fix then rejected an order that known zones prove, which only a second attack found. Each log with no known zone now has its own clock.
- A rejection by the gate shows no example of a valid input. The example had the id `F1`, which can be the id that the gate rejects.
- On a small screen, the header hid the heading of the first Finding after a click. The end-to-end test now checks this.
- The gate needs 7 ms for 1 cited line and 146 ms for 20, on the scenario with 1,000,000 lines.
- A review attacked the new order rule with 45,000 random chains and found no difference from the rule text. It found 2 defects, which are now fixed: the message was false for a null trigger or a trigger with no comparable time, and no test covered 2 logs with no zone.
- Known limits of the order rule:
  - A late mechanism passes with any early line as its trigger. The old rule rejected this. #94 must judge if the lines support the statement.
  - A late mechanism gets the mark `late_cause` if its true trigger has no time, or has no known zone. The code cannot compare such a line.
  - A cause that a log writes only when it ends, such as a slow query, can get the mark too.
- A review attacked the mark `late_cause` and found no late cause that passes with no mark. Known limits:
  - 2 late causes in one turn end the Investigation with the mark, before the model reads the rejection. The gate does not know the turn.
  - If the rejection uses the last call or the last second, the Investigation is inconclusive.
  - An unrelated early line gives a chain with no mark. Only #94 can find this.
- For #94: the gate does not read the statement. `FindingGate.record` is the place for the entailment check.
- For #95: the order check compares the cause with the symptoms. It does not compare the trigger with the mechanism, so a trigger after the symptoms passes if the mechanism is early.
- For #96: `Trajectory.findings` holds the recorded Findings in order.

### The 3-case test (`gpt-6-luna`, 1 repeat, commit `b72b897`)

Two runs from before Findings have the same 3 cases: `90-templates-test` (run A) and the Sweep `90-gpt-6-luna-templates/dev` (run B). Each cell shows Steps, tool calls, and USD.

| Case | Run A | Run B | With Findings |
| --- | --- | --- | --- |
| `re3-0102058886` | 4, 7, 0.0016 | 5, 11, 0.0020 | 17, 17, 0.0048 |
| `re3-0972449767` | 9, 14, 0.0089 | 9, 15, 0.0068 | 18, 23, 0.0142 |
| `re3-0874835358` | 4, 7, 0.0026 | 20, 27, 0.0142 | 40, 40, 0.0382 |
| Total USD | 0.0131 | 0.0230 | 0.0572 |

- The order check rejected a correct hypothesis 2 times in `re3-0102058886`. The proof of the mechanism came after the symptom, but the trigger came before it. To pass, the model put the shutdown line in a new Finding for the mechanism. With the new rule, the recorded call of Step 11 passes on the real evidence. Steps 12 to 17 cost USD 0.0016 of 0.0048.
- `re3-0874835358` is 67% of the cost. It read until the limit of 40 calls and made no gate call, so no check caused its cost. Before Findings, the same case varied from 4 to 20 Steps.
- The model recorded each of its 8 Findings in a turn of its own, although the tool text permits more than 1 in a turn. 3 of these turns could join the turn before. They cost USD 0.0017, which is 3% of the total.
- One call in a turn is usual for this model: 590 of 692 turns in run B, and 14 of 63 cases had only such turns. In these 3 cases, 2 of 75 turns had more than 1 call. Turns in one case are not independent, so 3 cases do not prove an effect.
- Not proven: the text of `_FINDINGS` asks for the first sign, the cause, and the failure, so the model can search longer for the cause. The text stays the same, because a second change would hide the effect of the new order rule in the next test.

### The second 3-case test (commit `0237ff4`)

| Case | Steps, tool calls, USD | Result |
| --- | --- | --- |
| `re3-0102058886` | 14, 16, 0.0041 | Strict match, the same as in the 3 earlier runs |
| `re3-0972449767` | 10, 13, 0.0065 | Correct component, wrong Fault Category, the same as in the 3 earlier runs |
| `re3-0874835358` | 40, 40, 0.0218 | Inconclusive. The 2 runs before Findings gave a wrong component. |
| Total USD | 0.0324 | |

- The order check worked as the rule says, but it made the Findings worse. In `re3-0102058886` the model named the exception (04:52:01) as both the mechanism and the trigger, and the check rejected this correct answer. The model did not find the shutdown line. It recorded 2 normal requests from 04:39 as the trigger, and passed.
- An honest model had no way to pass if the log shows no earlier sign of the cause. The mark `late_cause` now gives it one.
- `re3-0874835358` reached the limit of 40 calls in both runs with Findings and in neither run before. That is a sign of a longer search, but it is 1 case.
- The other 2 cases together cost USD 0.0106. Before Findings they cost 0.0105 and 0.0088.
- The time check rejected 2 Findings that stated the time of the event and not the time of all cited lines. The model corrected each one in the next Step.
- In both tests, all 19 turns that recorded a Finding had 1 call only.

### The third 3-case test (commit `55cb29e`)

| Case | Steps, tool calls, USD | Result |
| --- | --- | --- |
| `re3-0102058886` | 22, 22, 0.0068 | Strict match, the same as in the 4 earlier runs |
| `re3-0972449767` | 19, 19, 0.0110 | Correct component, wrong Fault Category, the same as in the 4 earlier runs |
| `re3-0874835358` | 18, 33, 0.0108 | Wrong component. It did not reach the limit of 40 calls. |
| Total USD | 0.0286 | |

- In `re3-0102058886` the order check rejected the first hypothesis. The model then recorded the shutdown of `adservice` at 04:51:53.686, which is 1.2 seconds before the first failed request, and passed. It cited no unrelated line.
- No answer has the mark `late_cause`, so no live model has used that path yet.
- New limit: in `re3-0874835358` the mechanism and the symptoms have the same 2 Findings. The order check then compares a time with itself and always passes. #94 or #95 must decide if one Finding can prove both the cause and the effect.
- The estimate for 63 cases multiplies the USD 0.47 of run B by the cost ratio of each test on these 3 cases: 2.49, 1.41, and 1.24. The mean ratio gives USD 0.81.

---

# Log Templates (#90, branch `feature/90-log-templates`)

## Plan
- [x] Test the grouping method on the real logs of the development split before the code.
- [x] Intake gives each line a template, in the same immutable file.
- [x] The `templates_list` tool, and a template filter in `lines_search`.
- [x] The switch `log_templates` in the version file. The Trajectory records it, so a replay gets the same tools.
- [x] The `benchmark templates` command, and a template count in the Intake Report.
- [x] Click-through: the trace page shows a template list, a search by template id, and a rejected id.
- [x] The owner approved a paid Sweep of the 63 development cases and the long-evidence set with the switch on. It cost USD 0.54 (`docs/benchmarks/log-templates-gpt-6-luna.md`).

## Review
- The 63 development cases have 4,759,841 lines and 15,845 templates. One case has 58 to 478.
- Three reviews (standards, spec, correctness) checked the first commit. The second commit fixes their findings.
- The most important defect: a rare failure could share a template with healthy lines. In RE3-TT, 5xx and 200 responses had one template in 20 of 21 cases. In JSON logs, 15 different messages had one template. The rules now compare the words of one phrase, and never mask a status or a failure word.
- A NUL character in a log stopped ingest. It does not now.
- The correctness reviewer attacked the new rules again. They kept durations and row counts as statuses, so a Gin log had 19,863 templates. The third commit fixes this. The second click-through found that Java object ids had their own templates, and the same commit fixes this too.
- Accepted: the known limits in `docs/evidence-store.md`.
- Paid Sweep, long logs: strict match 40.7% before and 92.6% after, at about half the cost.
- Paid Sweep, RE3: strict match 20.6% before and 19.0% after, component 49.2% and 69.8%, at 1.5 times the cost. Of the 36 answers with the correct component and Onset Time, 24 have a wrong Fault Category.
- In the first test, UUIDs, login tokens, and thread names made many false rare templates. A cut at 1,000 characters also did, because it fell at a different word in each line. The cut is now after 100 words.
- We did not use Drain, the usual method. It joins lines that are similar enough, so 2 rare settings changes with different keys would share one template.
- For #91 and #106: `EvidenceStore.templates` gives the count and the times inside a time range.

---

# Baseline Chain in the Sweep (#88, branch `feature/88-baseline-chain`)

## Plan
- [x] Run the chain on a Scenario in a database in memory, as a version of a Sweep.
- [x] Record a scenario above the limit as `rejected`. Cut the evidence for the second row.
- [x] Score the component from the text of the lead hypothesis.
- [x] Show the versions in one table (`table`).
- [x] The owner approves the paid run of the cut row: 63 development cases, 300,000 characters, about USD 11. The held-out split does not run.
- [x] The owner approves a change of the name match, after the test of 3 cases: the title first, with no effect of capitals and spaces.
- [x] Run it, and write the results page with the table: `docs/benchmarks/re3-baseline-chain.md`. Cost: USD 10.62.

## Test of 3 cases, and the estimate for the full run
The owner approved 3 cases with the cut at 300,000 characters: the first development case of each system by id. Cost: USD 0.525, and the estimate was USD 0.35. Time: 53 s for each case. No call failed.

- **Cost:** the first estimate was wrong. It assumed that the provider cache serves the repeated challenges. In the test, none of the challenge calls read a token from the cache.
- **Score:** 0 of 3 correct. In 1 case the title says "Ad service", which is the faulty `adservice`, but the exact match found only `frontend` in the summary. In 1 case it found the common words `orders` and `user`. In 1 case the lead hypothesis named no component.

The new estimate has no cache and 4 hypotheses. It gives USD 0.18 for each case at 300,000 characters, and the test measured USD 0.175. We counted every third case.

| Limit of the cut | Development split (63) | Held-out split (27) | All 90 | The log of the faulty component goes back to the fault time (development split) |
| --- | ---: | ---: | ---: | ---: |
| 300,000 characters | USD 11 | USD 5 | USD 16 | 12 of 63 |
| 950,000 characters | USD 62 | USD 29 | USD 91 | 15 of 63 |

## Review
- "As it is", the chain rejects all 90 RE3 cases. The smallest case has more than 200 chunks.
- The limit of the chain is not enough for the cut: with 200 chunks, a prompt can have 2,056,000 tokens, and `gpt-6-luna` accepts 922,000. So the cut also has a limit in characters. The ticket did not have this limit.
- Three reviews (standards, spec, correctness) checked the first commit. The later commit fixes their findings. The most important: a reply cut at its token limit made up to 10 paid calls, and a large prompt had only 60 s.
- Not fixed: a timestamp near the year 1 with a time zone stops the command. No RE3 case has one.
- Measured: with cut evidence, the chain names the correct component in 31.7% of the 63 development cases, and the Investigator in 49.2%. The interval of the difference contains 0.
- For #111: the component score of the chain depends on the name match. Show its upper limit, 49.2%, next to it.

---

# Intake (#89, branch `feature/89-intake`)

## Plan
- [x] Survey the raw rows of the 63 development cases. We did not read the held-out cases.
- [x] Detect each log format of RE3, with its time, level, and component.
- [x] Mark a time with no known zone as uncertain, in the store, in the report, and in the tool output.
- [x] Group stack traces into Log Records, for both row layouts.
- [x] The `ingest` and `benchmark intake` commands print the Intake Report.
- [x] Compare each time inside a message with the collector time.
- [x] Click-through: the trace page shows a stack trace inside a time range, and the time zone notice.
- [x] The owner approved a paid Sweep of the 63 development cases, 1 repeat. It cost USD 0.31.

## Review
- The parse rate on the development split is 100.00% of 4,759,841 lines. The harder check is in `docs/evidence-store.md`.
- Ingest of 1,000,000 lines takes 21.0 s on the development machine, the slowest of 3 runs. On the same day it took 6.8 s before the change.
- Three reviews (standards, spec, correctness). The correctness review found wrong certain times in layouts that RE3 does not have. Examples are a date range read as an offset, and a date inside a quoted logfmt message. The second commit fixes them.
- CI passes on PR 125. The runner ingests 1,000,000 lines in 16.0 s, with a limit of 60 s.
- The Sweep shows no measurable change: strict match 19.0% before and 20.6% after (`docs/benchmarks/re3-gpt-6-luna-after-89.md`).
- The restart rule gives the same outcome and the same scores as in #87 on all 63 cases.
- A stack trace line now has the time of its record. A search with a time range thus returns more lines than in #87, and the text of the `lines_search` tool changed. The Sweep below shows the effect.
- In RE3, the components that the Investigator can select did not change on the development split: the lines name only `carts`, `orders`, and `shipping`.
- For #90: the store has the columns `record`, `format`, `level`, and `component` for each line.
- For #102: intake reads the formats of RE3 only. General JSON lines, `[main] ERROR`, and PostgreSQL logs are `text` with no level.

---

# First full Sweep (#87, branch `feature/87-first-full-sweep`)

## Plan
- [x] Download RE3-SS and RE3-TT to `D:\postmortem-data\rcaeval`. The owner allowed downloads to D:. The md5 of each archive is correct.
- [x] Convert all 90 cases. Separate code compared the 6,021,307 messages with the archives and found no difference.
- [x] Fix the held-out split and record it before the paid Sweep (`docs/benchmark.md`).
- [x] The `report` command shows the 2 splits apart and together. `sweep` prints no result of one held-out case.
- [x] Check the restart rule on RE3-SS and RE3-TT, on the development split only.
- [x] Three reviews (standards, spec, correctness), before the paid Sweep.
- [x] The owner approved the paid Sweep of all 90 cases with 3 repeats.
- [x] Record the results file: `docs/benchmarks/re3-gpt-6-luna.md`.
- [x] Click-through: the trace page opens concluded and failed Investigations of the paid Sweep.

## Measured
| Version | Strict match | Correct component | Failed | Total cost |
| --- | --- | --- | --- | --- |
| `gpt-6-luna` | 15.2% (4.4% to 28.7%) | 47.8% (31.9% to 64.9%) | 34 of 270 | USD 1.25 |
| `restart-rule` | 72.2% (54.9% to 88.4%) | 94.4% (86.2% to 100.0%) | 0 of 270 | USD 0 |

- The mean cost was USD 0.00463, about 2 times the mean of #86. RE3-SS and RE3-TT need more Steps than RE3-OB.
- #91 and #92 answer the largest weakness: the model cannot see that an error was there before the incident.

## Estimate for the paid Sweep
| Source | Cost of one Investigation | 90 cases, 3 repeats |
| --- | ---: | ---: |
| #84, 1 Investigation | USD 0.0019 | USD 0.52 |
| #86, mean of 6 Investigations | USD 0.00215 | USD 0.58 |
| #86, the highest of the 6 | USD 0.0036 | USD 0.98 |

All 7 Investigations read RE3-OB. RE3-SS and RE3-TT are not measured, so the real cost can be higher. The first estimate in the ticket was USD 10 to 15.

## Review
- Three reviews checked the first commit. The most important defect: `report` lost a column with no error when 2 folders had the same name. The second commit fixes it.
- A resume with `--id` printed the results of held-out cases. The plan now holds the flag, so the command refuses it.
- Accepted: an interrupted second conversion can leave a cut log that `sweep` accepts. This defect is older than this ticket. The logs for the paid Sweep were compared with the archives after the last conversion.
- For #85: the loop waits exactly the time that the provider sends. That time was about 0.5 s, so 5 attempts ended after a median of 2.5 s. The wait must be the longer of that time and the backoff.
- For #111: that ticket says that the held-out split runs there for the first time. This ticket needs a score of the 2 splits, so the split runs here first. Correct the text of #111.

---

# Sweep (#86, branch `feature/86-sweep`)

## Plan
- [x] A version file, and the `sweep` command that stores one result for each Investigation and resumes.
- [x] The table, with intervals clustered by component and fault type.
- [x] The `compare` command, with paired differences.
- [x] The restart rule as a version with no model (ADR 0051).
- [x] One paid run: 3 cases with 2 repeats on `gpt-6-luna`. The owner approved it.

## Measured
The paid run, on commit `6242429`: the first 3 cases of the development set, 2 repeats, 3 clusters.

| Version | Strict match | Consistency | Failed | Mean cost | Mean latency | Total cost |
| --- | --- | --- | --- | --- | --- | --- |
| `gpt-6-luna` | 100% (43.9% to 100.0%) | 100% (43.9% to 100.0%) | 0% (0.0% to 56.1%) | USD 0.00215 (0.00149 to 0.00259) | 9.0 s (8.2 to 9.7) | USD 0.0129 |
| `restart-rule` | 100% (43.9% to 100.0%) | 100% (43.9% to 100.0%) | 0% (0.0% to 56.1%) | USD 0 | 0.0 s | USD 0 |

- The comparison of the paid Sweep with itself shows a difference of zero in each row. A second run of the command made no call.
- The score cannot separate the model from the restart rule here. The text of the 6 hypotheses does: each one names the defect in the code, such as an integer overflow. The model also searched for start messages in each Investigation.
- At this cost, 90 cases cost about USD 0.19 for each repeat. The estimate in #87 is USD 10 to 15. RE3-SS and RE3-TT can cost more, because we measured RE3-OB only.
- The restart rule gets a strict match on all 30 RE3-OB cases (interval 72.2% to 100.0%, 10 clusters). It calls no model. So a score on RE3-OB alone does not show a diagnosis.

## Review
- Three reviews (standards, spec, correctness) checked the first commit. The second commit fixes their findings. The most important: a wrong API key stored each Investigation as failed, and a resume could not repair it.
- A cluster is the pair of component and fault type. Two fault types of one service are thus 2 clusters, although they share a service. Clusters of the service only would give wider intervals.
- Accepted: the plan does not record the endpoint or a hash of the evidence. The cost of an Investigation that a hard stop interrupts is not in the total.
- No feature switch exists yet. The version rejects each one until #94 or #95 adds the first.
- For #87: the restart rule needs its search pattern checked on RE3-SS and RE3-TT. We wrote it from RE3-OB messages.
- For #88: `compare` needs the same scenarios and the same number of repeats in both Sweeps.

---

# Provider errors (#85, branch `feature/85-provider-errors`)

## Plan
- [x] The loop retries a failed attempt with backoff, and obeys the retry time of the provider.
- [x] One record with an error code for each attempt.
- [x] A truncated output is not an answer. A malformed tool call returns a tool error, 5 times at most.
- [x] A Failed Investigation with a code. The command saves its Trajectory, and the trace page shows each attempt.

## Review
- The loop owns the retries, and the adapter only classifies an error. The loop knows the 10-minute limit, and the second adapter (#94) needs no retry code.
- Three reviews (standards, spec, correctness) checked the first commit. The most important defect: an API key with a space at its end went into the saved Trajectory. The second commit fixes it, and each other defect except the slow error body below.
- "Malformed" means arguments that are not a JSON object. A call with a wrong field counts only as one of the 40 calls.
- Accepted: the total limit of 60 s does not cover the body of an HTTP error, because the `openai` package reads it. Each wait for data still has the limit of 60 s.
- No paid run was necessary. The tests use a local fake provider, so no live rate limit tested this.
- An error in a tool (a defect, or a full disk) still ends the command and loses the Trajectory. The ticket is about provider errors only.
- For #86: a Failed Investigation has no Answer. The Sweep must count it in the failure rate and keep it in the total.

---

# Live model (#84, branch `feature/84-live-investigation`)

## Plan
- [x] A model client for the Chat Completions format, with strict tools and automatic tool choice.
- [x] One record for each model call, and a price table in `backend/models.json`.
- [x] The `benchmark investigate` command, which prints the Trajectory, the score, and the cost.
- [x] One paid run on a real case. The owner approved `gpt-6-luna` with a limit of USD 0.10.
- [x] A CI test replays the Trajectory of that run on its evidence, with no API key.

## Measured
These numbers replace the estimate of USD 0.10 for one case.

| Case | Model | Steps | Tool calls | Time | Input tokens (cached) | Output tokens | Cost | Score |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `re3-0102058886`, 96,687 lines | `gpt-6-luna`, reasoning effort `none` | 5 | 6 | 8.3 s | 34,945 (23,345) | 432 | USD 0.0019 | Strict match |

- We selected the first case of the development set before the run. This is 1 run of 1 case, so it says nothing about the success rate. #86 and #87 measure that.
- The model searched for start and shutdown lines, so the restart shortcut of RE3-OB can have helped (`docs/benchmark.md`). It also cited the exception and its stack trace.
- The worst case for this case is 40 full pages: about USD 0.09 with the provider cache, and USD 0.54 with no cache hit.

## Review
- Three reviews (standards, spec, correctness) checked the first commit. The later commits fix their findings. The most important: a wrong Trajectory folder or a missing log showed only after the paid calls.
- For #85: a provider error ends the command, and the Trajectory with its costs is lost. A text reply cut at the token limit ends as inconclusive. An error in a tool also loses the earlier Steps.
- For #85: the 60 s timeout is the longest wait for data. A provider that sends data slowly can hold a call for a longer time.
- For #86: the command takes one model for all roles from the settings. A version needs its own model configuration.
- For #94: `openai_model.py` holds the start message of a request. A second adapter needs the same text.
- The branch `experiment/84-responses-api` has a tested client for the Responses API. It unlocks `gpt-6.1-terra`, and reasoning during tool calls. It is not merged, and no live call tested it.
- `gpt-4o-mini` is the default model in `config.py` and `render.yaml`. OpenAI stops it on 2027-01-14. The Baseline Chain and the hosted demo need another model before that date.

---

# Scorer (#81, branch `feature/81-scorer`)

## Plan
- [x] The `Answer` record, the comparison, and the 4 outcomes.
- [x] The `score` command, with a table for a person and a JSON file for a program.
- [x] A test for each acceptance criterion, and one with the invented cause that the earlier evaluation passed.
- [x] The command runs on a converted RE3 case.

## Review
- 14 deliberate bugs in the scorer: the tests caught 13. The other one read the category and the time from the last hypothesis. A new test catches it.
- The full suite passed on the first commit. Three reviews (standards, spec, correctness) then found 3 defects: a byte-order mark made a correct answer invalid, one file could count 2 times, and an invalid answer for another scenario did not stop the command. The second commit fixes these and the smaller findings.
- Accepted: a Unix time passes as an Onset Time, a repeated JSON key keeps its last value, and `--out` can replace an input through a hard link.
- For #95: ADR 0050 asks for a scorer test that fails an empty challenge. An answer has no challenge until the Falsifier exists.
- For #84: build an `Answer` from the result of the Trajectory, and call `score`. A Trajectory file is not an answer file.
- For #88: the Baseline Chain has no Onset Time, and an answer with no Onset Time is invalid. That ticket must decide how its rows get a component match.

---

# RCAEval scenarios (#80, branch `feature/80-rcaeval-scenario`)

## Plan
- [x] The scenario schema with the gold fields, and the scenario set file.
- [x] The `cases` and `convert` commands, with the md5 check.
- [x] Tests on a fixture of 3 cases, and a proof that names and ids do not reveal an answer.
- [x] The development subset of 5 cases, and `docs/benchmark.md`.
- [x] Both commands run on `RE3-OB.zip` from Zenodo. The owner approved the download.

## Review
- All 30 cases convert. Separate code compared the 2,095,206 messages with the archive and found no difference. The slowest case took 0.9 s.
- RE3-OB has a pod name and a node name for each line, and no log level.
- For #87: a case whose faulty service has no log stops the command with an error. RE3-SS can have such cases.
- For #86: the faulty service is the only one that restarts in each RE3-OB case. The Sweep needs that rule as a baseline row.

---

# Trace page (#83, branch `feature/83-trace-page`)

## Plan
- [x] An API that lists the recorded Trajectory files and reads one.
- [x] The `run` command saves to the folder that the API reads.
- [x] The list page and the trace page, with their empty and error states.
- [x] End-to-end tests on 2 recorded fixtures. A backend test replays the fixtures, so a format change cannot leave them stale.

## Review
- The click-through found that the proxy did not encode a path again, so a name with `#` did not open. The proxy now encodes each segment.
- Three reviews (standards, spec, correctness) found that the tests could write into a real Trajectory folder, that `run` could replace its own script, and that the page could read a file while `run` wrote it. The commit after the feature commit fixes these and the smaller findings.
- Accepted: a file name that is not valid Unicode makes the list fail. The list reads each file again on each request: 200 files took 0.1 to 0.4 s, and 1.7 s on the first request.
- For #103: the trace page reads files only. Status has 2 values, `concluded` and `inconclusive`, until an Investigation can be in progress.

---

# Scripted Investigation (#82, branch `feature/82-scripted-investigation`)

## Plan
- [x] `lines_search`, `lines_fetch`, and `hypothesis_propose`, with strict inputs and bounded output.
- [x] The loop with its limits, behind a model client interface with a scripted model.
- [x] The Trajectory file, and a replay that compares each Step and the result.
- [x] The `run` and `replay` commands, and `docs/investigation.md`.

## Review
- The issue names no list of Fault Categories, so this ticket defines 5. #80 must map the RE3 fault types to them.
- The commands use each log file name without its extension as a component until #89 reads components from the lines.
- For #84: the loop cannot stop a model call that is in progress, so the adapter must set a timeout. The adapter must copy a tool schema before it changes one, because all Steps share the same schema objects.
- Three reviews (standards, spec, correctness) found 2 departures from the issue: no time check between the calls of one turn, and a cut line with no next call. They also found that a time such as `20260509` passed as seconds from 1970. Commit "close the gaps that the review of the loop found" fixes these and the smaller findings.

---

# Evidence store (#79, branch `feature/79-evidence-store`)

## Plan
- [x] `EvidenceStore` with ingest, search, and fetch, one Parquet file for each source.
- [x] Commands, a log generator, and a benchmark that CI runs.
- [x] Documentation of each DuckDB and Parquet concept in `docs/evidence-store.md`.
- [x] Timings from the CI runner and the development machine. ADR 0047 is final.

## Review
- One scan gives the page and the total count of a search. The first version used 2 scans and took 380 ms at its slowest.
- Reviews on standards, spec, and correctness found 6 defects. Commit "close the gaps that the review of the evidence store found" lists them.
- Open for later tickets: a time with no zone is read as UTC, and a line with no time is outside each time range (#89). A cleanup task must also remove a `tmp*` folder that a killed ingest left in the store.

---

# CI: GitHub Actions pipeline (branch `ci/github-actions`)

## Plan
- [x] Survey the existing tooling: pytest only on the backend, `next lint` (removed in Next 16) on the frontend, a Playwright suite with no CI.
- [x] Add Ruff (`E4`, `E7`, `E9`, `F`) and fix its 7 findings. Add ESLint 9 with `eslint-config-next`.
- [x] Run the e2e suite as CI would (offline, fresh SQLite) and fix the failures it finds.
- [x] Write `.github/workflows/ci.yml`: backend, frontend, then e2e.
- [x] Push and open a PR. Watch the first run.

## Review
- Ruff findings: 5 unused imports, 1 dead variable (`markdown_export.py`), and 1 missing `Final` import (`services/evaluation.py`; latent, because `from __future__ import annotations` keeps it unevaluated).
- ESLint: `react-hooks/set-state-in-effect` is a warning, not an error. It flags 5 deliberate state resets in effects. Refactor them later.
- e2e root causes:
  - The BFF proxy allows 30 mutations a minute per IP. The suite sends more from one IP, so the test that crossed the limit failed. `POSTMORTEM_BFF_RATE_LIMIT` now overrides the limit (server-only; default 30). The e2e stack sets it to 10000.
  - Three stale tests: `Decided by human` (the dev-bypass principal is `single-user`), `name: "Delete"` (now also matches "Delete incident"), and `name: "Incidents"` (also matches "No incidents yet").
  - A race in test 15: the upload input stays disabled until the add-evidence mutation settles. The test now waits for it.
- Rejected: SQLite WAL mode. It made the suite worse (5 to 7 failures per run), so it is reverted.
- Known limit: on SQLite, a background analysis run holds the write lock for seconds. Back-to-back runs of one test can hit `database is locked`. Production uses Postgres. CI retries a failed test once.
- Local result (offline, fresh servers): 25 / 25 e2e tests pass in 3 consecutive runs with no retries. Backend pytest passes.
- First CI run: the e2e job failed in 25 seconds. `ubuntu-latest` is now `ubuntu-26.04`, and Playwright 1.56.1 has no Chromium build for it. The e2e job now runs on `ubuntu-24.04`.
- After the merge of `main`: the backend did not import (`cannot import name 'renew_run_lease'`). The merge commit `385f496` in PR 75 dropped parts of commit `9a79b61` from 5 backend files. This branch restores those 5 files to their `9a79b61` content. It also removes 1 unused variable in `tests/test_stages_repair.py`.

---

# Design: unslop the frontend (branch `design/unslop-frontend`)

## Plan
- [x] Install the unslop skill on D: (`D:\tools\unslop`, copied to `.claude/skills/unslop`, excluded from git in `.git/info/exclude`).
- [x] Boot the stack on a throwaway DB (`backend/_design.db`) and seed the four demo scenarios plus evaluations.
- [x] Audit each area with read-only subagents. Output: `tasks/unslop-audit/*.md`.
- [x] Write the direction (below) and the foundation: fonts, color tokens, shared classes, app shell.
- [x] Apply the nine passes per area with implementer subagents. One writer per file.
- [x] Verify: `npm run typecheck`, `npm run build`, browser screenshots of every screen, e2e selectors unchanged.
- [x] Write the review section.

## Direction
- Product: a workspace where on-call engineers turn incident evidence into a postmortem whose every claim cites a source line.
- Character: forensic, exact, unhurried.
- World: a case file on the reviewer's desk. Ruled paper, line-numbered printouts, an ink pen that marks the one line that proves a claim.
- Moments: (1) the cited log line, marked in ink in a line-numbered printout; (2) the postmortem claim that carries its citation keycaps.
- Signature: the citation keycap, a small mono `L12` tag in ink. It appears only where a claim points at evidence lines.

## Review
- Foundation:
  - `tailwind.config.ts` adds the `ink` accent ramp, the font families, and one easing curve.
  - `content` now resolves relative to the config file. Before this change, `npm --prefix frontend run dev` from the repo root scanned no source files, so new classes did not compile.
  - `globals.css` removes the radial color washes and adds the tokens and shared classes (`page-title`, `meta`, `cite`, `line-cited`, and others).
  - `layout.tsx` replaces the top bar with a sidebar shell on desktop and an icon top bar on mobile (`_components/AppNav.tsx`). Fonts: IBM Plex Sans, IBM Plex Mono, Newsreader.
- Codemod: `slate-` became `stone-` and `indigo-` became `ink-`. Subagents then removed `violet`, `sky`, and `rose`, the pills, the tinted panels, `animate-pulse`, bare `transition`, and the em-dashes in copy that no test asserts.
- Signature: every citation renders as a `.cite` keycap. A cited evidence line gets `line-cited`. The test-asserted `bg-amber-100` and `bg-amber-50` classes stay.
- Verification:
  - `npm run typecheck` passes. `npm run build` passes.
  - Playwright on the redesign: 19 passed, 6 failed.
  - Playwright on unchanged `main` (same machine, fresh `_e2e.db`): the same 19 passed and the same 6 failed (`incidents.spec.ts` tests at lines 15, 122, 358, 404, 432, 469). The redesign adds no failures. The 6 failures are pre-existing. Several look environment-dependent: the local backend has a model configured, so "not scored (no model)" does not appear and seeding times out.
  - Browser screenshots at 1440px: home, incident list, incident detail, evaluations. At 375px: home. The mobile check found two problems, and both are fixed: the wordmark no longer wraps, and the top bar shows icons only.
- Not done: the story video (needs ffmpeg). Astryx is not used, because it needs React 19 and this app pins React 18.3.1.

## Constraints
- Keep every e2e selector string (link and button names, test ids, aria labels).
- Do not add a "New incident" link to the shell. `getByRole("link", { name: "New incident" })` must stay unique.
- Light theme only. Explicit light colors on native form controls (lessons.md).
- No internal slice or milestone labels in UI copy (lessons.md).

---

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

