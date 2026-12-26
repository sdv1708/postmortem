# Benchmark scenarios

A scenario is one failure case with its evidence and its ground truth. The Investigator reads the evidence. Only the scorer reads the ground truth. The decisions are in [ADR 0050](adr/0050-headline-metric-typed-fields-scored-by-code.md) (the gold fields) and [ADR 0051](adr/0051-first-scope-logs-only-on-rcaeval-re3.md) (the data).

## Get the data

The source is [RCAEval on Zenodo](https://zenodo.org/records/14590730) (CC BY 4.0). Download `RE3-OB.zip` (191 MB) and keep its file name. Git ignores the archive and the default output folder.

The copies on Hugging Face and Figshare have no pod name and only whole seconds, so the commands do not read them.

## Commands

Run each command from `backend/`.

```sh
python -m postmortem.benchmark cases D:/postmortem-data/rcaeval/RE3-OB.zip
python -m postmortem.benchmark convert D:/postmortem-data/rcaeval/RE3-OB.zip \
    --set scenario_sets/re3-ob-dev.json --out D:/postmortem-data/scenarios
```

- Each command compares the md5 of the archive with the md5 that Zenodo publishes, and stops if they differ.
- `cases` prints the scenario id and the original name of each case. The original name holds the answer.
- `convert` takes `--set FILE`, or `--id ID` one or more times. The default output folder is `.benchmark`. A second conversion keeps the gold lines of a scenario.

## Files of a scenario

| Path | Content | Reader |
| --- | --- | --- |
| `evidence/ID/CONTAINER.log` | The log of one container | The Investigator |
| `ground_truth/ID.json` | The gold fields and the provenance | The scorer |

- **The id** is `re3-` and 10 digits from a hash of the original case name. The same case always gets the same id.
- **A log line** is the collection time in UTC, a space, and the original message. The time is necessary: no message in RE3-OB starts with its own ISO time.
- **A message of several lines** has the time on its first line only. A newline at the end of a message does not make a blank line.
- **The converter skips** each file that is not part of a case. Metrics and traces are out of scope. It also leaves out the pod name and the node name of each line.
- **No leak:** all 30 RE3-OB cases have the same 10 file names. A search of all 300 logs found no case name and no fault type.

## Gold fields

| Field | Value for RE3 |
| --- | --- |
| `root_cause_component` | The service in the case name. It must be one of the components. |
| `fault_category` | See the next table |
| `onset_time` | The injection time |
| `onset_tolerance_s` | 60. In 26 of the 30 RE3-OB cases a new error message appears, 7 to 42 s after the injection. The other 4 show none. |
| `components` | Each container that has a log |
| `gold_lines` | Null until a person selects them (#100) |
| `tier` | `real_telemetry` |
| `provenance` | The dataset, the archive, the original case name, and the RE3 fault type |

| RE3 fault type | Meaning in the RCAEval paper | Fault Category |
| --- | --- | --- |
| `f1` | Incorrect parameter values | `code_defect` |
| `f2` | Missing parameters | `code_defect` |
| `f3` | Missing function call | `code_defect` |
| `f4` | Incorrect return values | `code_defect` |
| `f5` | Missing exception handlers | `code_defect` |

All 5 types are faults in the source code, and logs cannot separate them. So the Fault Category does not separate answers on RE3.

## Development Scenario Set

`scenario_sets/re3-ob-dev.json` names 5 cases. We selected them before any score existed. They are the first repetition of `cartservice_f1`, `currencyservice_f1`, `emailservice_f2`, `adservice_f4`, and `emailservice_f5`. This set has all 4 faulty services of RE3-OB. It has 4 of the 5 fault types: `f3` is absent. The held-out split (#87) must not contain these cases.

## Known limit: the restart shortcut

In all 30 RE3-OB cases, the faulty service is the only one that logs a start or a shutdown, and only after the injection. The probable reason is that RCAEval injects a fault with a new deployment of that service. An answer that names the restarted service gets the component right with no diagnosis. A Sweep on RE3-OB needs this rule as a baseline row, or component match says too little.

We measured this limit and the error delays on the Hugging Face copy, which has the same messages with times rounded to the second.
