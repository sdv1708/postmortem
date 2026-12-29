# Long evidence: `gpt-6-luna` at 10,000, 100,000, and 1,000,000 lines

This is the first score of the Investigator by evidence length (#98), on 2026-12-29. It is the "before" number for the tools and the context work that follow.

**Result: the strict match falls from 88.9% at 10,000 lines to 33.3% at 100,000 and 0.0% at 1,000,000.** The gold line recall falls from 30.6% to 8.3% and 0.0%. The incidents are the same at each size. Only the amount of traffic around them differs.

| Lines | Strict match | Correct component | Gold line recall | Mean cost | Mean latency |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 8 of 9 | 8 of 9 | 30.6% | USD 0.0028 | 10.0 s |
| 100,000 | 3 of 9 | 6 of 9 | 8.3% | USD 0.0043 | 14.3 s |
| 1,000,000 | 0 of 9 | 4 of 9 | 0.0% | USD 0.0061 | 19.0 s |

## What we ran

- **Scenarios:** [the long-evidence set](../benchmark.md#the-long-evidence-set), 3 incidents at 3 sizes, with 3 repeats. That is 27 Investigations, and none failed.
- **Version:** `versions/gpt-6-luna.json` on commit `f56c04a`. It has 3 tools: search lines, fetch lines, and propose a hypothesis.
- **Cost:** USD 0.118. The estimate was USD 0.09 to 0.13. A test of 3 scenarios before it cost USD 0.009, and its results are not in this table. We did not change the data after the test.
- **Baseline:** the restart rule, which uses no model, gets 0 of 9 for the strict match and for the component.

## Strict match for each incident

| Incident | Onset | 10,000 | 100,000 | 1,000,000 |
| --- | --- | ---: | ---: | ---: |
| 1: a setting lowers a timeout | 09:10:41 | 3 of 3 | 3 of 3 | 0 of 3 |
| 2: a tablespace is full | 09:31:38 | 2 of 3 | 0 of 3 | 0 of 3 |
| 3: a release has a defect | 09:47:03 | 3 of 3 | 0 of 3 | 0 of 3 |

## Why the score falls

**The Investigator does not reach the incident.** It starts with a broad search, such as `(?i)error|fail|timeout`. A page has 50 matches, from the start of the first log. As the log grows, these 50 matches cover less time.

| Lines | Matches of a first search | The first page ends at | The cause line appeared in a tool output | Strict match |
| ---: | ---: | --- | ---: | ---: |
| 10,000 | 248 to 1,524 | 09:19 to 09:54 | 9 of 9 | 8 |
| 100,000 | 5,585 to 15,612 | 09:10:59 to 09:19 | 3 of 9 | 3 |
| 1,000,000 | 6,978 to 153,501 | 09:00 to 09:02 | 1 of 9 | 0 |

**The first page predicts the result.** In 4 of the 9 scenarios, the first page ends after the onset: the 3 scenarios with 10,000 lines, and incident 1 at 100,000 lines. There, 11 of 12 Investigations have a strict match. In the other 5 scenarios, 0 of 15 have one. We saw this after the run, so it is an explanation to test with #91 and #92, and not a proof.

**It then takes the background errors for the incident.** In 15 of the 16 wrong answers, it blames the payment provider for a timeout. All 16 wrong answers have an Onset Time before 09:02, near the start of the logs. But these timeouts occur during the full hour. In each of the 9 scenarios, about 1% of the orders fail with a 5xx status before the onset, and 25% to 29% after it. The model did not compare the two periods.

**The cost does not explain it.** The largest prompt has 37,309 tokens. The model did not run out of context, and no Investigation reached its limit of 40 tool calls.

## How to read it

- **The component match is too kind here.** 7 of the 18 answers with the correct component give a wrong cause. For example, incident 3 is a defect in `payment-service`, and the model blames the provider that `payment-service` calls. Use the strict match.
- **There are only 3 incidents.** The intervals are very wide: 0.0% to 100.0% at 100,000 lines. The direction is the same for each incident: its score at 1,000,000 lines is lower than at 10,000.
- **Each incident has one onset.** Incident 1 is the earliest one. So the set cannot show if the model solves it at 100,000 lines because of its position or its kind. The first pages support the position.
- **The background errors have one main source,** the provider timeouts, and the wrong answers follow it. Another kind of noise can give other wrong answers.
- **The logs are synthetic.** The numbers show the effect of the length, not the quality on real incidents.

## What this means for the next tickets

1. **#91 (Signals and the overview)** can show an error burst before the first Step, so that the model does not start at line 1.
2. **#92 (window comparison and histogram)** can show that the timeouts are constant and that the failed orders increase at the onset.
3. **#90 (Log Templates)** can turn 100,000 matches into a short list with counts and first times.
4. **#96 (bounded context)** is not the first need for this model. The prompts are small, and the model stops before it reads the correct part.

Compare each of them with this Sweep.

## All scores

```text
metric            10,000 lines  95% interval                100,000 lines  95% interval                1,000,000 lines  95% interval
strict match      88.9%         66.7% to 100.0%             33.3%          0.0% to 100.0%              0.0%             0.0% to 56.1%
component@1       88.9%         66.7% to 100.0%             66.7%          0.0% to 100.0%              44.4%            0.0% to 100.0%
consistency       66.7%         0.0% to 100.0%              33.3%          0.0% to 100.0%              0.0%             0.0% to 56.1%
gold line recall  30.6%         25.0% to 41.7%              8.3%           0.0% to 25.0%               0.0%             0.0% to 56.1%
cost              USD 0.00275   USD 0.00187 to USD 0.00361  USD 0.00428    USD 0.00234 to USD 0.00577  USD 0.00611      USD 0.00425 to USD 0.00905
latency           10.0 s        6.5 s to 12.7 s             14.3 s         7.3 s to 22.5 s             19.0 s           12.4 s to 28.8 s
```

To run it again:

```sh
python -m postmortem.benchmark generate --set scenario_sets/long-evidence.json --out D:/postmortem-data/scenarios
python -m postmortem.benchmark sweep versions/gpt-6-luna.json --set scenario_sets/long-evidence.json \
    --repeats 3 --parallel 2 --scenarios D:/postmortem-data/scenarios --out D:/postmortem-data/sweeps/98-gpt-6-luna
```
