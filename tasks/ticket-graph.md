# Ticket graph (2026-12-23)

Status: **published to GitHub on 2026-12-23 as issues #78 to #112.** Ticket NN in this file is issue #(NN + 77): ticket 01 is #78 and ticket 35 is #112. Each issue has the label `ready-for-agent`, and the 59 "blocked by" edges are set as native GitHub dependencies. GitHub is now the source of truth for each ticket body; this file keeps the graph and the order.

Source: the grilling of 2026-12-23. Decisions are in `tasks/todo.md`, ADRs 0046 to 0051, and the "Investigation language" section of `context.md`.

Each ticket is one narrow path that can be run and observed. The "Proof" column says how. Tickets marked **Owner** need a step from the owner: an approval for a download or a paid run, an API key, or labeling.

## Preconditions

- Done: PR 77 (the CI pipeline) merged on 2026-12-23, so each ticket has CI.
- Done: `CLAUDE.md` holds the check commands.
- Open: the design documents (this file, the ADRs, the glossary section, `CLAUDE.md`) must be on `main` before a ticket starts, because the tickets cite them.
- Done: the integration branch `integration/rearchitecture`, made from `main` on 2026-12-23. Each ticket branch starts from it, and each ticket PR targets it. `main` and the hosted demo do not change until ticket 35.

## Graph

```mermaid
flowchart TD
    T01[01 App import opens no database] --> T24[24 Backend on Postgres]
    T02[02 Evidence store prototype] --> T05[05 Scripted Investigation]
    T02 --> T12[12 Intake parses RE3 formats]
    T03[03 RCAEval case to scenario] --> T04[04 Scorer fails a wrong answer]
    T03 --> T12
    T03 --> T07[07 Live model on one case]
    T04 --> T07
    T05 --> T06[06 Trace page]
    T05 --> T07
    T05 --> T13[13 Log Templates]
    T07 --> T08[08 Provider errors]
    T07 --> T09[09 Sweep command]
    T08 --> T09
    T07 --> T16[16 Findings and gate checks]
    T09 --> T10[10 First full Sweep]
    T09 --> T11[11 Baseline Chain rows]
    T09 --> T21[21 Long-evidence set]
    T03 --> T21
    T12 --> T13
    T12 --> T25[25 Upload and intake report]
    T12 --> T28[28 Secrets masked]
    T12 --> T20[20 Change Events and Evidence Requests]
    T13 --> T14[14 Signals and overview]
    T13 --> T15[15 Window and histogram tools]
    T16 --> T17[17 Second family and entailment]
    T16 --> T20
    T17 --> T18[18 Falsifier]
    T14 --> T19[19 Bounded context at 1,000,000 lines]
    T16 --> T19
    T21 --> T19
    T20 --> T22[22 Adversarial set]
    T09 --> T22
    T06 --> T23[23 Gold lines for 15 cases]
    T10 --> T23
    T24 --> T25
    T25 --> T26[26 Investigation from the UI]
    T06 --> T26
    T07 --> T26
    T26 --> T27[27 Survives a worker restart]
    T25 --> T29[29 Evidence explorer]
    T14 --> T29
    T15 --> T29
    T26 --> T30[30 Case file]
    T18 --> T30
    T30 --> T31[31 Decide and export]
    T30 --> T32[32 Follow-up Investigation]
    T20 --> T32
    T26 --> T33[33 Operations dashboard]
    T09 --> T33
    T10 --> T34[34 Release Sweep and results]
    T11 --> T34
    T18 --> T34
    T19 --> T34
    T21 --> T34
    T22 --> T34
    T23 --> T34
    T28 --> T34
    T34 --> T35[35 Remove the Baseline Chain]
    T31 --> T35
```

## Tickets

### A. Foundations

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 01 | Importing the app opens no database | None | The app is built by a factory. A test run or a script that imports the app does not touch the configured database. | A test imports the app module with a database URL that cannot connect, and the import succeeds. |
| 02 | The evidence store meets its three limits | None | A log file goes into the evidence store. A command searches lines by pattern and time, and fetches a range of lines by number. | A command prints the 3 timings on a generated 1,000,000-line log: ingest, pattern search, line fetch. ADR 0047 becomes final or falls back. |
| 03 | One RCAEval case becomes a scenario with hidden ground truth | None | A command converts one RE3 case into a scenario: one text log for each container, an anonymous id, and a ground-truth file that the Investigator cannot read. The scenario schema has the gold fields. **Owner**: approve the download of 1 archive (191 MB). | A command lists the cases of the archive and converts one. Tests run on a small fixture. |
| 04 | The scorer fails a wrong answer | 03 | A command scores an answer file against a scenario: strict match and component match at rank 1. | A correct answer passes. A wrong-cause answer and an empty answer fail. |

### B. The thin path

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 05 | A scripted model completes an Investigation on real tools | 02 | The loop runs with a scripted model and 3 tools: search lines, fetch lines, and propose a typed hypothesis. It stops at its limits with an Inconclusive Investigation. It records the Trajectory. | A command runs a scripted Investigation on a fixture log and prints each Step. A replay of the saved Trajectory gives the same result. No API key. |
| 06 | The trace page shows an Investigation step by step | 05 | The first screen. A page lists recorded Investigations and shows one: each Step, its tool calls, the tool output, and the result. | Click-through: open a recorded Investigation and expand a Step. |
| 07 | A live small model investigates one RE3 case | 03, 04, 05 | The first provider adapter, with strict tool schemas. One record for each model call: latency, tokens, cached tokens, stop reason, cost. **Owner**: approve the run (measured on 2026-12-26: USD 0.0019 and 5 Steps for 1 case on `gpt-6-luna`). | A command investigates 1 real case and prints the Trajectory, the score, and the cost. The Trajectory shows on the trace page. |
| 08 | Model calls survive provider errors | 07 | A rate-limit error, a timeout, or a truncated output does not end the Investigation. Each attempt is recorded. | Tests inject each error into a fake provider. The Investigation completes. |

### C. Measurement

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 09 | A Sweep command reports scores with intervals | 07, 08 | A command runs a version over a scenario set with repeats, stores each result with the git commit, and prints scores, cost, and latency with confidence intervals. A second command compares 2 Sweeps with paired differences. | A Sweep of 3 cases with 2 repeats prints the table. The comparison of a Sweep with itself shows no difference. |
| 10 | The first full Sweep: 90 RE3 cases on a small model | 09 | All 90 cases converted, and the first honest number for the thin path, recorded in the repository. **Owner**: approve the download of 3 archives (534 MB) and the run (estimate USD 10 to 15). | The results file with scores, intervals, cost, and the count of Inconclusive Investigations. |
| 11 | The Baseline Chain appears in the Sweep | 09 | The old chain runs on the same scenarios, in 2 rows: as it is (it rejects a long log) and with evidence cut to its limit. | The comparison table has both baseline rows. |

### D. Widen the engine

Each ticket in this group ends with a Sweep on a fixed subset of RE3 and reports the change in score, cost, and latency.

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 12 | Intake parses the RE3 log formats with correct times | 02, 03 | Format detection, timestamps with their time zones, multi-line stack traces kept as one record, and an intake report: formats, time range, components, warnings. A time zone that is not known is reported as uncertain. | A command prints the intake report for a case. The parse rate for each format is in the output. |
| 13 | Log Templates and a template tool | 05, 12 | Intake groups lines into Log Templates. The Investigator can list templates by count, rarity, and first time. | A command prints the templates of a case. A scripted Investigation uses the tool. |
| 14 | Signals and the evidence overview | 13 | Detectors find a new template, a rate change, an error burst, and a rare line. The first prompt holds an overview with the top Signals. | The report states how often the faulty component is in the top Signals, and the number of Steps to the first Finding before and after. |
| 15 | Window comparison and histogram tools | 13 | The Investigator can compare the period before a time with the period after it, and count lines in time buckets. | Tool contract tests on a fixed case. Sweep delta. |
| 16 | Findings and the code checks of the Finding Gate | 07 | The Investigator records Findings. Code rejects a Finding whose citation does not exist or whose order of events contradicts the evidence times. A rejection says what to fix. A hypothesis rests on Findings and has typed causal roles. | Tests: a planted wrong order and a missing citation are rejected. Sweep delta. |
| 17 | A second model family and the entailment check | 16 | The second provider adapter. A model from the family that the Investigator does not use judges that the cited lines support each Finding. **Owner**: supply the second API key. | Tests: a planted Finding with unrelated citations is rejected. Sweep delta with cost. |
| 18 | The Falsifier challenges each hypothesis | 17 | The Falsifier runs with a fresh context and its own tools. A counterclaim with no citation has no weight. Hypotheses are ranked by causal chain. | A planted wrong hypothesis is refuted. A Sweep with and without the Falsifier. |
| 19 | Context stays bounded on a 1,000,000-line log | 14, 16, 21 | A cached static prefix, planned clearing of old tool output, and Findings kept as the memory of the Investigation. | An Investigation on the 1,000,000-line scenario stays under a stated context size. The report states the cache hit rate. |
| 20 | Change Events and Evidence Requests | 12, 16 | Intake reads deploys, flag changes, and config changes from notes. The Investigator can list them, and can send an Evidence Request to the Reviewer. | A scenario with notes: the tool lists the changes. An Investigation with a missing log sends a request. |

### E. Scenario sets

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 21 | A long-evidence scenario set with gold lines | 03, 09 | A generator makes one incident at 10,000, 100,000, and 1,000,000 lines, with gold lines at known positions. The Sweep reports recall for each size. | The Sweep table by size. |
| 22 | An adversarial scenario set | 09, 20 | 10 scenarios: a misleading note, an unrelated deploy, a missing log, mixed time zones, 2 faults, conflicting timestamps, and an instruction inside a log line. | The Sweep table by scenario kind, with the false accusation count. |
| 23 | Gold lines for 15 RE3 cases | 06, 10 | A review screen shows proposed gold lines with a reason for each. **Owner**: accept or reject each line, with a written guide (about 1 hour). | The 15 scenarios have gold lines. The Sweep reports citation precision and recall on them. |

### F. Platform

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 24 | The new backend runs on Postgres with migrations | 01 | A local Postgres on `D:`, a CI job with Postgres, and a migration baseline for the first tables. **Owner**: approve the download of the Postgres binaries. | An incident made through the API is stored in Postgres. CI is green on Postgres. |
| 25 | Upload evidence and read the intake report | 12, 24 | A screen takes log files, also gzip files, with size limits. It then shows the intake report. | Click-through: upload a real case and read its report. |
| 26 | Start an Investigation from the UI and watch it live | 06, 07, 25 | A worker takes the Investigation from a queue. The trace page shows each Step as it happens. Steps, Findings, and model call records are stored in Postgres. | Click-through: start an Investigation and watch the Steps arrive. |
| 27 | An Investigation survives a worker restart | 26 | A lease and a heartbeat. A stopped worker loses its lease, and another worker resumes from the last Step. Cancel and a time limit work. | A test stops the worker in the middle of an Investigation. The Investigation completes. |
| 28 | Secrets are masked before a model sees evidence | 12 | Intake masks tokens, keys, and passwords in line text. The original text stays in the store for the Reviewer. | Tests with planted secrets. No planted secret is in any recorded model input. |

### G. Product

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 29 | The evidence explorer | 14, 15, 25 | A screen with the Log Templates, a time histogram, and the Signals. A click on a template shows its lines. | Click-through on a real case. |
| 30 | The case file | 18, 26 | A screen with the ranked hypotheses, their typed fields, the Findings with cited lines, the Falsifier's challenge, and the Evidence Requests. A click on a citation shows the line in its log. | Click-through from a hypothesis to its cited line. |
| 31 | Decide and export from the case file | 30 | The Reviewer accepts, disputes, or finalizes, then exports the postmortem. This reuses the conclusion flow and the composer where they fit. | Click-through to an exported file. |
| 32 | A follow-up Investigation | 20, 30 | The Reviewer asks a question or adds evidence. A new bounded Investigation starts from the recorded Findings. | Click-through: ask a question and read the new result. |
| 33 | The operations dashboard | 09, 26 | A screen with cost, latency percentiles, success rate, and Sweep scores for each version. | Click-through with data from real Investigations and Sweeps. |

### H. Release

| # | Title | Blocked by | What it delivers | Proof |
| --- | --- | --- | --- | --- |
| 34 | The release Sweep and the results page | 10, 11, 18, 19, 21, 22, 23, 28 | The Investigator on both mid models with the Falsifier on the other family, against the Baseline Chain. A results page and a README with measured numbers and intervals only. **Owner**: approve the run. The size comes from a power calculation on the small-model variance. | The results page. |
| 35 | Remove the Baseline Chain | 31, 34 | The old chain, the SQLite code, the old screens, and the ADRs that describe only the chain are deleted. `main` gets the new system. | The checks pass with the old code gone. |

## Order of work

| Wave | Tickets that can start |
| --- | --- |
| 0 | 01, 02, 03 |
| 1 | 04, 05, 12, 24 |
| 2 | 06, 07, 13, 25, 28 |
| 3 | 08, 14, 15, 16, 26 |
| 4 | 09, 17, 20, 27, 29 |
| 5 | 10, 11, 18, 21, 22, 33 |
| 6 | 19, 23, 30 |
| 7 | 31, 32, 34 |
| 8 | 35 |

- First screen: ticket 06, in wave 2.
- First score on a real case: ticket 07, in wave 2.
- First full honest number: ticket 10, in wave 5.

## Not in this graph

- Metrics as a second evidence type, and RCAEval RE2.
- A hosted demo of the new system on paid instances.
- The experiment of a read-only SQL tool against the typed tools.
- Calibration of a judge model for the 2 text dimensions.
- The new product name.
