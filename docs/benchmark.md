# Benchmark scenarios

A scenario is one failure case with its evidence and its ground truth. The Investigator reads the evidence. Only the scorer reads the ground truth. Code scores each answer, and no model takes part in the score. The decisions are in [ADR 0050](adr/0050-headline-metric-typed-fields-scored-by-code.md) (the gold fields) and [ADR 0051](adr/0051-first-scope-logs-only-on-rcaeval-re3.md) (the data).

Results: [the first full Sweep of RE3](benchmarks/re3-gpt-6-luna.md), [the Sweep after intake](benchmarks/re3-gpt-6-luna-after-89.md), [the Baseline Chain](benchmarks/re3-baseline-chain.md), [the long-evidence set](benchmarks/long-evidence-gpt-6-luna.md), [the Sweep with Log Templates](benchmarks/log-templates-gpt-6-luna.md), and [the Sweep with Findings](benchmarks/findings-gpt-6-luna.md).

## Get the data

The source is [RCAEval on Zenodo](https://zenodo.org/records/14590730) (CC BY 4.0). Download `RE3-OB.zip` (191 MB), `RE3-SS.zip` (101 MB), and `RE3-TT.zip` (242 MB), and keep their file names. The converted logs of all 90 cases need 1.2 GB. Git ignores the archives and the default output folder.

The copies on Hugging Face and Figshare have no pod name and only whole seconds, so the commands do not read them.

## Commands

Run each command from `backend/`.

```sh
python -m postmortem.benchmark cases D:/postmortem-data/rcaeval/RE3-OB.zip
python -m postmortem.benchmark convert D:/postmortem-data/rcaeval/RE3-OB.zip \
    --out D:/postmortem-data/scenarios
python -m postmortem.benchmark generate --set scenario_sets/long-evidence.json \
    --out D:/postmortem-data/scenarios
python -m postmortem.benchmark intake --id ID --scenarios D:/postmortem-data/scenarios
python -m postmortem.benchmark templates ID --scenarios D:/postmortem-data/scenarios
python -m postmortem.benchmark investigate ID --scenarios D:/postmortem-data/scenarios
python -m postmortem.benchmark score D:/postmortem-data/scenarios/ground_truth/ID.json \
    answer-1.json answer-2.json --out D:/postmortem-data/score.json
python -m postmortem.benchmark sweep versions/restart-rule.json --set scenario_sets/re3-dev.json \
    --repeats 3 --scenarios D:/postmortem-data/scenarios --out D:/postmortem-data/sweeps/rule/dev
python -m postmortem.benchmark report D:/postmortem-data/sweeps/rule/dev \
    D:/postmortem-data/sweeps/rule/held-out
python -m postmortem.benchmark compare D:/postmortem-data/sweeps/rule/dev \
    D:/postmortem-data/sweeps/luna/dev
python -m postmortem.benchmark table D:/postmortem-data/sweeps/luna/dev \
    D:/postmortem-data/sweeps/chain/dev D:/postmortem-data/sweeps/chain-cut/dev
```

- `cases` and `convert` compare the md5 of the archive with the md5 that Zenodo publishes, and stop if they differ.
- `cases` prints the scenario id and the original name of each case. The original name holds the answer.
- `convert` converts each case of the archive. To select cases, give `--set FILE`, or `--id ID` one or more times. A set file can name cases of all 3 archives: run the command one time for each archive. The default output folder is `.benchmark`. A second conversion keeps the gold lines of a scenario.
- `generate` makes the scenarios of [the long-evidence set](#the-long-evidence-set). With `--set FILE`, it compares each one with its checksum and stops if they differ. With `--id long-SEED-LINES`, it makes one scenario from a seed and a size of 10,000 lines or more, such as `--id long-7-50000`.
- `intake` prints the Intake Report of scenarios: the formats, the time range, the components, the number of Log Templates, the parse rate, and the warnings. One case has a row for each source, and a set has a row for each case. It calls no model. See [Intake](evidence-store.md#intake).
- `templates` prints the [Log Templates](evidence-store.md#log-templates) of one scenario, then its line count and its template count. `--order` is `count`, `rarity`, or `first_time`. `--component` and `--limit` (50) make the table shorter. It calls no model.
- `investigate` runs a live model on one scenario. It costs money. See [Investigate a scenario](#investigate-a-scenario).
- `score` compares one or more answers with one scenario. It prints a table and writes a JSON file (default `.benchmark/score.json`). See [Score an answer](#score-an-answer).
- `sweep` runs one version on a set of scenarios and prints its scores with intervals. A version with a live model costs money. See [Run a Sweep](#run-a-sweep).
- `report` shows the Sweeps of the splits apart and together. It calls no model. See [Report the 2 splits](#report-the-2-splits).
- `compare` compares 2 Sweeps. It calls no model. See [Compare 2 Sweeps](#compare-2-sweeps).
- `table` shows one row for each version on the same scenarios. It calls no model. See [Compare versions in one table](#compare-versions-in-one-table).

## Files of a scenario

| Path | Content | Reader |
| --- | --- | --- |
| `evidence/ID/CONTAINER.log` | The log of one container | The Investigator |
| `ground_truth/ID.json` | The gold fields and the provenance | The scorer |

- **The id** is `re3-` and 10 digits from a hash of the original case name. The same case always gets the same id.
- **A log line** is the collection time in UTC, a space, and the original message. The time is necessary, because many messages have no time of their own.
- **A message of several lines** has the time on its first line only. A newline at the end of a message does not make a blank line.
- **The converter skips** each file that is not part of a case. Metrics and traces are out of scope. It also skips each `root_cause.txt` file: RE3-SS has 8 of them, and one is a copy of the file of another case. It also skips the pod name and the node name of each line.
- **A second batch** of `ts-route-service_f3` is in the folder `ts-route-service_f3_1` of RE3-TT. It has the same component and the same fault type.
- **No leak:** a search of the messages of all 90 cases found no case name. It found a fault type such as `f4` only by chance, inside the random text of 2 login tokens. The RE3-OB cases have the same 10 file names. In RE3-SS and RE3-TT the file names differ between cases, because a container with no message has no log.

## Gold fields

| Field | Value for RE3 |
| --- | --- |
| `root_cause_component` | The service in the case name. It must be one of the components. |
| `fault_category` | See the next table |
| `onset_time` | The injection time |
| `onset_tolerance_s` | 60. In 26 of the 30 RE3-OB cases a new error message appears, 7 to 42 s after the injection. The other 4 show none. In each of the 42 development cases of RE3-SS and RE3-TT, a new error message appears 4 to 24 s after the injection. |
| `components` | Each container that has a log |
| `gold_lines` | Null until a person selects them (#100) |
| `line_count`, `evidence_sha256` | Null. Only a generator writes them. |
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

## Investigate a scenario

`investigate` runs one [Investigation](investigation.md) with the [configured model](investigation.md#live-model) on the evidence of a scenario. It prints each Step with its model call, the result, the total cost, and the score table. The printed total cost is the exact sum of the printed records.

- `--scenarios` is the folder that `convert` wrote. The default is `.benchmark`.
- The command saves the Trajectory as `ID-TIME.json` in the Trajectory folder, so it opens on the trace page. A new Investigation does not replace an earlier one.
- The Investigator gets the evidence files only. The command gives the ground truth to the scorer.
- A missing log, a wrong setting, or a Trajectory folder that cannot exist stops the command before the first call.
- A Failed Investigation has no Answer, so the command prints no score. It saves the Trajectory and ends with exit code 1.
- A saved Trajectory replays with no API key: `python -m postmortem.investigation replay TRAJECTORY LOG...`

## Score an answer

An answer file holds what one system concludes about one scenario. The best hypothesis is first.

```json
{
  "scenario_id": "re3-0123456789",
  "hypotheses": [
    {
      "component": "cartservice",
      "fault_category": "code_defect",
      "onset_time": "2024-01-15T21:24:20Z",
      "statement": "What failed, and why.",
      "cited_lines": [{ "source": "cartservice.log", "line": 7 }]
    }
  ],
  "inconclusive": null
}
```

For an Inconclusive Investigation, `inconclusive` is `{"reason": "..."}`. The list can then hold its best-supported hypotheses. Each hypothesis needs all 5 fields. It can also have a [`causal_chain`](investigation.md#findings). The matches do not use `statement` or `cited_lines`. The gold line recall uses `cited_lines`.

| Column | Name in the JSON file | An answer counts when |
| --- | --- | --- |
| `strict` | `strict_match` | The first hypothesis has the correct component, the correct Fault Category, and an Onset Time within the tolerance, limits included |
| `component@1` | `component_match_at_1` | The first hypothesis has the correct component |
| `component@3` | `component_match_at_3` | One of the first 3 hypotheses has the correct component |
| `empty` | `empty` | It has no hypothesis |
| `inconclusive` | `inconclusive` | It is an Inconclusive Investigation, also when its best hypothesis is correct |
| `invalid` | `invalid` | A hypothesis at any rank names a component that is not in the scenario, or the file does not have the format above |

- In the JSON file, `totals` holds each count. Each entry of `scores` holds the 3 matches, the `gold_line_recall`, and an `outcome`: `answered`, `empty`, `inconclusive`, or `invalid`.
- An answer in one of the last 3 columns is not correct, and it stays in the total. If more than one applies, the command uses the first one in this order: invalid, inconclusive, empty.
- The output gives the reason for each invalid answer.
- The output for an RE3 scenario states that the Fault Category does not separate answers.
- A wrong answer is a normal result, so the exit code is 0.

The exit code is 2 in these cases, and the command writes no score file:

- A file does not exist, or the ground-truth file is not valid.
- An answer is for another scenario.
- The command names a file more than one time, or `--out` names an input.

## Run a Sweep

A version file names a configuration: the model of each role, and the feature switches.

```json
{ "name": "gpt-6-luna", "models": { "investigator": "gpt-6-luna" } }
```

- `versions/` holds the version files. Each model needs an entry in `backend/models.json`. The endpoint and the key come from the [settings](investigation.md#live-model).
- `features` holds the [switches of the Investigator](investigation.md#optional-tools), such as `{ "log_templates": true }` in `versions/gpt-6-luna-templates.json`. `versions/gpt-6-luna-findings.json` also has `findings`. A switch that is absent is off. The restart rule and the Baseline Chain have no switches.
- `versions/restart-rule.json` is a baseline with no model. See [the restart shortcut](#known-limit-the-restart-shortcut).
- `versions/baseline-chain.json` and `versions/baseline-chain-cut.json` run the old chain. See [The Baseline Chain](#the-baseline-chain).
- The scenarios come from `--set FILE`, or from `--id ID` one or more times. `--repeats` is the number of Investigations for each scenario (default 1).
- `--parallel` limits the number of Investigations that run at one time (default 4). On `gpt-6-luna` with an account limit of 2,000,000 tokens for each minute, use 1 or 2: with 4, the provider rejected calls and 34 Investigations of the first full Sweep failed.
- Each Investigation gets a new evidence store and an empty conversation. The provider cache is outside our control: a repeat can cost less because an earlier one filled it.
- A wrong version, a missing log, or a missing key stops the command before the first call.

### Files of a Sweep

| Path below `--out` | Content |
| --- | --- |
| `sweep.json` | The plan: the version, the repeats, and the scenarios with their ground truth |
| `results/ID-REPEAT.json` | One result: the version, the scenario id, the repeat, the score fields, the outcome, the cost, the latency, the Step count, the git commit, and `uncommitted_changes`. For the Baseline Chain, `steps` is the number of model calls that gave a reply. |
| `chain_runs/ID-REPEAT.json` | For the Baseline Chain, in place of a Trajectory: the hypotheses, the size of the cut, and each model call |
| `trajectories/ID-REPEAT.json` | The Trajectory. To open them on the trace page, set `POSTMORTEM_TRAJECTORY_DIR` to this folder. |

- `uncommitted_changes` is true if a file in `backend/` differs from the commit. A new file also counts, but not a file that Git ignores.
- The outcome is `answered`, `empty`, `inconclusive`, `invalid`, `failed`, or `rejected`. Only `answered` can be correct, and the others stay in the total. Only the Baseline Chain can reject a scenario.

### Resume a Sweep

Run the same command again. It keeps each stored result and runs only the Investigations that have none. If all results exist, it prints the table with no call and no key.

- The command refuses a folder that holds another plan, and a folder that another process uses.
- After an error or Ctrl+C, no other Investigation starts. The command waits for those in progress, stores them, and then ends.
- An Investigation in progress at a hard stop has no result, so it runs again. The total cost does not include its first calls.
- An account with no credit stops the Sweep. So does a provider that never answers an Investigation, for example because of a wrong key. That Investigation gets no result, because the error says nothing about the version.
- Each other Failed Investigation is a result, so it does not run again. To run it again, delete its file in `results/`.
- If a Sweep has results from more than one commit, the report says so. It does not find a change of the endpoint or of converted evidence, so do not change them during a Sweep. It finds a change of generated evidence.

### Read the table

| Row | Meaning |
| --- | --- |
| `strict match` | The share of Investigations with a strict match. This is the headline. |
| `component@1` | The share with the correct component in the first hypothesis |
| `consistency` | The share of scenarios where all repeats are a strict match |
| `gold line recall` | The share of the gold lines that the first hypothesis cites. An Investigation with no hypothesis counts as 0%. The cell says `not scored` if a scenario has no gold lines, and for the Baseline Chain. |
| `inconclusive`, `failed` | The share of Inconclusive and of Failed Investigations |
| `rejected` | The share that the Baseline Chain did not accept, because the evidence is above its limit |
| `cost` | The mean cost of one Investigation. The line below the table has the total. |
| `latency` | The mean time of one Investigation. It includes the waits before retries, so a high `--parallel` can increase it. |

If each scenario has a `line_count`, the table of one Sweep has 2 columns for each size. With 2 sizes or more, 2 more columns show all sizes together.

**How the interval works.** Cases of one service with one fault type repeat the same fault, so they are not independent. A cluster is all cases with the same component and the same fault type. The command draws clusters with replacement 10,000 times, calculates the mean each time, and takes the limits of the middle 95%. The random seed is fixed, so the same results give the same interval.

- If a share is equal in all clusters, for example 100%, the draws have no spread. The command then uses the Wilson interval, with each cluster as 1 trial. So 3 correct clusters of 3 give 43.9% to 100.0%, not a false certainty.
- Cost and latency have no interval if there is only 1 cluster.
- With fewer than 20 clusters, a bootstrap interval is usually too narrow. The report says so. RE3-OB has 10 clusters.
- Known limit: 2 fault types of one service are 2 clusters, although they share a service.

## Compare 2 Sweeps

`compare BEFORE AFTER` needs 2 complete Sweeps with the same scenarios and the same repeats. It calculates the difference for each scenario, then the mean of the differences. So a difficult scenario has no effect on the difference between the versions. The interval uses the same clusters. If it contains 0, the data does not show a difference.

A difference with no spread has an interval of zero width, for example when both versions are always correct. That does not prove that the versions are equal.

## Compare versions in one table

`table FOLDER...` shows one row for each Sweep. All Sweeps must be complete and have the same scenarios. The repeats can differ, and the table shows them. The interval is for one version. To learn if 2 versions differ, use `compare`, because it pairs the scenarios.

## The Baseline Chain

The old six-stage chain is the "before" row of each Sweep. `baseline_chain` in the version file selects it, and `investigator` names the model for all its roles.

| Version | `baseline_chain` | Evidence |
| --- | --- | --- |
| `baseline-chain` | `{}` | Complete. The chain rejects a scenario above its limit of 200 chunks, about 6,800 lines. |
| `baseline-chain-cut` | `{"cut_to_chars": N}` | Cut to the limit of the chain and to N characters |

**The cut rule.** Keep the latest lines of each container. Each container has the same share of lines, and a shorter log stays complete. The share is the largest one that gives at most 200 chunks and at most N characters. The rule does not read the ground truth, and the output states it.

**Why there are 2 limits.** The chain counts lines and not tokens, and it sends the evidence twice in a prompt: as numbered lines and as a timeline. With 200 chunks, many RE3 prompts are larger than the 922,000 input tokens that `gpt-6-luna` accepts. The version file has 300,000 characters. Then no RE3 prompt is above 272,000 tokens, where the price of a request is 2 times higher.

**The score.** The chain writes free text, with no Fault Category and no Onset Time. So its rows have the component match at rank 1 only, and the other score cells say `not scored`. Code searches for a component name in the lead hypothesis:

- Code reads the title first. It reads the summary only if the title names no component.
- Capitals and spaces have no effect, so "Ad service" names `adservice`. A hyphen is part of a name, so `carts-db` does not name `carts`.
- A title or a summary that names more than one component is `invalid`. So is a hypothesis that names none.
- The first rule was an exact match in the title and the summary together. We changed it after a test of 3 cases, before the other cases ran. The change helps the chain and not the Investigator.
- Known limit: some Sock Shop components are common words, such as `user` and `orders`. A text can name such a component by chance.

**What we did not change.** Each run uses the services of the product, in a new database in memory that ends with the run. The prompts, the output limits, and the one retry of a stage stay the same. The chain gets the model client of the Investigator. So both have the same model settings, the same retries of provider errors, and the same cost records. There are 3 differences:

- A reply that stopped at its token limit goes to the chain as it is, because the old client did that. The chain then makes its one repair call.
- An attempt has 300 s and not 60 s, because the prompts are very long.
- A run that ends on a rate limit has no result, and the Sweep stops. One run can use the token quota of some minutes. Use `--parallel 1`, then run the same command again to resume. The total cost does not include the calls of the stopped run.

A prompt that is too long for the model gives the outcome `failed` for that scenario only.

**In the files of `results/`,** `strict_match` and `component_match_at_3` are always false for the chain. They are not scores.

## Report the 2 splits

`report DEV HELD_OUT` needs complete Sweeps of one version with the same repeats, and with no scenario in common. Each folder needs its own name, because the name is the title of its columns. The name `all` is not permitted. The table has 2 columns for each Sweep and 2 columns for all scenarios together. The lines below the table show the size, the outcomes, and the total cost of each part. With 1 folder, the table is the same as the table of `sweep`.

## The 2 splits of RE3

We fixed the split on 2026-12-26, before a model ran on RE3-SS or RE3-TT.

| Set file | Cases | Clusters | Use |
| --- | ---: | ---: | --- |
| `scenario_sets/re3-dev.json` | 63 | 18 | Find and correct weak points. You can read each result. |
| `scenario_sets/re3-held-out.json` | 27 (9 for each system) | 9 | Show that the corrections also work on faults that we did not read |

**The rule** reads only the case names. For each system:

1. Take each fault (a component with a fault type) that has exactly 3 cases.
2. Remove the faults of the 5 cases in `re3-ob-dev.json`, because a model already ran on some of them.
3. Sort the faults by the SHA-256 of `SYSTEM/FAULT`, such as `RE3-OB/adservice_f3`.
4. Hold out all cases of the first 3 faults.

A split of single cases would put repeats of one fault on both sides, and tuning on one repeat also fits the others. The cost of our rule is a wide interval: 9 clusters. The faults of `carts` have 4 cases each, so `carts` is not in the held-out split.

**Read no result of one held-out case.** Later tickets read the total of the held-out split only. For a set file with `"held_out": true`, `sweep` prints the number of finished Investigations and not their results. The result files and the Trajectories still exist, so do not open them. `investigate ID` and `sweep --id ID` do not know the split, so do not use them on a held-out case.

**Known limit:** we selected the 60 s tolerance and the RE3-OB pattern of the restart rule from all 30 RE3-OB cases, before the split existed.

## First Development Scenario Set

`scenario_sets/re3-ob-dev.json` names 5 cases. We selected them before any score existed. They are the first repetition of `cartservice_f1`, `currencyservice_f1`, `emailservice_f2`, `adservice_f4`, and `emailservice_f5`. This set has all 4 faulty services of RE3-OB. It has 4 of the 5 fault types: `f3` is absent. The held-out split does not contain these cases.

## The long-evidence set

`scenario_sets/long-evidence.json` measures one system at 10,000, 100,000, and 1,000,000 lines. The longest RE3 case has 141,575 lines. The logs are generated, so we know each gold line by construction.

| Seed | Faulty component | Fault Category | What happens | Onset |
| --- | --- | --- | --- | --- |
| 1 | `inventory-service` | `configuration_error` | A new setting lowers the timeout of the stock queries from 2,000 to 20 ms | Early, near 20% of the hour |
| 2 | `order-db` | `resource_exhaustion` | The disk of one tablespace is full | Middle, near 50% |
| 3 | `payment-service` | `code_defect` | A release has a rounding function that fails for one currency | Late, near 80% |

- **The size changes only the amount of traffic.** The seed selects the incident, its onset, and the other events of the hour. So 2 sizes of one seed are the same incident with more lines around it.
- **6 components, 5 log formats.** Each component has its own log and writes its own format. After the onset, 8% of the requests and background messages fail.
- **4 gold lines in 3 logs:** the cause, a warning of the faulty component, a warning of `order-service`, and an alert of `api-gateway`. The Onset Time is the time of the cause, and the tolerance is 60 s.
- **More incidents.** Seeds 1 to 9 give each incident at each of the 3 positions.
- **Files.** The 9 scenarios need about 380 MB, and Git does not hold them. The set file holds one checksum for each scenario. It covers the ground truth, and the ground truth holds the checksum of the logs. `generate --set` and `sweep --set` compare both. `intake`, `investigate`, and `sweep --id` compare the logs with the ground truth.

**Decoys.** RE3 showed that a rule with no diagnosis can win ([the restart shortcut](#known-limit-the-restart-shortcut)). So the healthy traffic has the same kinds of lines as the incident: errors, stack traces, failed requests, warnings, alerts, restarts, releases, and changes of the settings. Tests make sure that none of these simple rules names the cause:

- The component that restarts. The restart rule gets the correct component in 0 of the 9 scenarios (2026-12-29).
- The component with the most errors.
- The only warning of a component, or the first failed request.
- The lines whose text occurs only one time.

**Known limits:**

- The logs are synthetic. A score on this set shows the effect of the size, not the quality on real incidents.
- There are only 3 incidents, so 3 clusters. The intervals are very wide. Each incident has one position, so the set cannot show the effect of the position.
- The gold line recall is not an absolute grade. An answer can cite the cause and a failed request, which is good evidence, and get 25%. Use the recall to compare sizes or versions.
- The gold line recall does not decrease when an answer cites many lines. #100 adds precision.
- An Investigation on 1,000,000 lines first stores them, which takes 20 to 30 s on the development machine. The latency does not include that time.

**To change the generator:** generate each scenario with `--id`, and copy the printed checksums to the set file. A Sweep on the old evidence is then not comparable, and the commands refuse to mix or compare them.

## Known limit: the restart shortcut

In all 30 RE3-OB cases, the faulty service is the only one that logs a start or a shutdown, and only after the injection. In each development case of RE3-SS and RE3-TT, the faulty service also starts again after the injection, but in RE3-SS other services can restart too. The probable reason is that RCAEval injects a fault with a new deployment of that service. An answer that names the restarted service gets the component right with no diagnosis.

The version `versions/restart-rule.json` is this rule. It searches for start and shutdown messages, and proposes the component and the time of the earliest one. Measured on 2026-12-26: **a strict match on all 30 RE3-OB cases** (interval 72.2% to 100.0%, 10 clusters), with no model and no cost. The Fault Category is always `code_defect`, and the restart comes 8 to 20 s after the injection, so the rule also gets the category and the time right. A score on RE3-OB alone thus does not show a diagnosis. Compare each Sweep on RE3-OB with this version.

We wrote the search pattern for RE3-OB from the messages of these same 30 cases. For RE3-SS and RE3-TT we used the development split only. On that split, the rule gets a strict match on 71.4% (interval 49.2% to 90.5%) and the correct component on 98.4% (95.1% to 100.0%). All 18 cases with no strict match are in RE3-SS. In 14 of them, the logs start with an earlier restart of the same service, about 11 minutes before the injection. In 3, the first start message comes 73 to 155 s after the injection. In 1, the rule names another service.

For RE3-OB, we measured this limit and the error delays on the Hugging Face copy, which has the same messages with times rounded to the second.
