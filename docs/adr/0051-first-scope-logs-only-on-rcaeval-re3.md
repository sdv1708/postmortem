# The first scope is logs only, measured on RCAEval RE3

Decided 2026-12-23.

The first version reads uploaded text files only: service logs, change notes, and on-call notes. It has no live connector, no metrics, and no traces. The headline benchmark is all 90 cases of RCAEval RE3, with logs only and no written notes. We chose this because RE3 is the public data whose root cause shows in logs, and because a benchmark on the other suites would measure a missing evidence type, not the system.

## Facts about the data, read from the primary sources on 2026-12-23

| Suite | Cases | Fault kind | Log lines for each case | Where the root cause shows |
| --- | ---: | --- | --- | --- |
| RE1 | 375 | Resource and network | 0 | Metrics only |
| RE2 | 270 | Resource and network | 53,507 to 314,211 | Metrics. Published log-only methods score 12% to 20% at rank 1 |
| RE3 | 90 | Code-level (5 types) | 17,025 to 87,396 | Logs. The paper says the root cause "is determined using the stack traces in logs" |

- The data comes from fault injection on 3 demonstration systems: Online Boutique, Sock Shop, and Train Ticket. It is not a record of production incidents at a company.
- Each case covers 12 to 15 minutes before the injection and the same time after it, so each case holds its own normal period.
- Licenses: MIT in the repository and CC BY 4.0 on Zenodo.

## The decision

- Headline: all 90 RE3 cases. No case is removed after its result is known.
- The input is the raw logs, written as one text file for each container. The case folder name holds the answer, so each case gets an anonymous id.
- No written deploy note is added. A note at the fault time that names the faulty service would give the answer away.
- The source is the Zenodo copy (3 archives, 534 MB compressed). The Hugging Face copy drops the pod name and rounds each timestamp to the second. RE3-OB has no log level in either copy.
- The evidence store holds tables from the start (ADR 0047), so metrics can follow as a second evidence type. RE2 enters the benchmark at that time.

## Considered options

- **All of RCAEval, with logs only.** Rejected. On RE1 and RE2 the result would show that metrics are absent.
- **Logs and metrics in the first version.** Rejected for order, not on merit. It doubles the first tool set before one path works end to end.
- **OpenRCA.** Not rejected, but later. Its license is non-commercial, so the data must be fetched at test time and never committed. It is 68 GB.
- **A written note and distractor notes for each case.** Rejected for the headline: it risks leaking the answer and needs manual work for each case. Notes are tested in the adversarial scenario set, where each scenario is written for that purpose.
- **A live connector to a log platform.** Rejected. The product acts after an incident, on files.

## Consequences

- The results page states the selection rule: RE3, logs only, all 90 cases.
- Known label limits must be stated with the results. In 2024-12 the maintainer wrote that RE3 labels were still in work. One `root_cause.txt` file is a copy of the file of another case. Only 8 cases name a gold evidence line.
- Found on 2026-12-26 (#80): in all 30 RE3-OB cases, the faulty service is the only one that logs a start or a shutdown, and only after the injection. A rule with no diagnosis can name the component, so a Sweep needs that rule as a baseline (`docs/benchmark.md`). Measured on 2026-12-26 (#86): the rule gets a strict match on all 30 cases.
- The 90 cases come from 9 services with repeats, so cases are not independent. Confidence intervals are clustered by service and fault type.
- Fixed on 2026-12-26 (#87): 27 cases are held out, 9 for each system. The split holds out all cases of a fault, and its rule reads only the case names (`docs/benchmark.md`). Tuning reads the other 63 cases.
- Measured on 2026-12-28 (#87): the first Investigator gets a strict match on 15.2% of the Investigations (interval 4.4% to 28.7%), and the restart rule gets 72.2% (`docs/benchmarks/re3-gpt-6-luna.md`).
- Synthetic scenario sets cover what RE3 cannot: logs of 1,000,000 lines, and adversarial evidence. Added on 2026-12-29 (#98): 3 incidents at 3 sizes, generated from a seed (`docs/benchmark.md`). The strict match of the first Investigator falls from 88.9% at 10,000 lines to 0.0% at 1,000,000 (`docs/benchmarks/long-evidence-gpt-6-luna.md`). With Log Templates (#90), it is 88.9% at both sizes (`docs/benchmarks/log-templates-gpt-6-luna.md`).
