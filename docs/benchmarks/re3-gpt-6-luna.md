# First full Sweep of RE3: `gpt-6-luna`

This is the first measured score of the Investigator on all 90 cases of RCAEval RE3 (#87). It is the "before" number for the engine tickets that follow.

**Result: the Investigator gets a strict match on 15.2% of the Investigations (95% interval 4.4% to 28.7%). A rule with no model gets 72.2% (54.9% to 88.4%).** The rule is better on both splits, and no interval of the strict-match difference contains 0.

| | `gpt-6-luna` | `restart-rule`, no model |
| --- | --- | --- |
| Strict match | 15.2% (4.4% to 28.7%) | 72.2% (54.9% to 88.4%) |
| Correct component at rank 1 | 47.8% (31.9% to 64.9%) | 94.4% (86.2% to 100.0%) |
| Inconclusive Investigations | 1 of 270 | 0 of 270 |
| Failed Investigations | 34 of 270 | 0 of 270 |
| Mean cost of one Investigation | USD 0.00463 | USD 0 |
| Mean latency of one Investigation | 14.4 s | 0.1 s |
| Total cost | USD 1.25 | USD 0 |

The rule names the first service that restarts. RE3 injects each fault with a new deployment, so a restart gives the answer away ([details](../benchmark.md#known-limit-the-restart-shortcut)). The rule is thus not a diagnosis, but it shows how easy the component is to find in this data.

## What we ran

- **Selection rule:** RE3, logs only, all 90 cases, 3 repeats. No case was removed.
- **Evidence:** the raw logs of each container. No metrics, no traces, and no written note.
- **Version:** `versions/gpt-6-luna.json` with `reasoning_effort` set to `none`, on commit `2df1e7e`. It has 3 tools: search lines, fetch lines, and propose a hypothesis.
- **Splits:** 63 development cases and 27 held-out cases. We fixed them in Git before the Sweep ([rule](../benchmark.md#the-2-splits-of-re3)). We read the held-out split as totals only.
- **Fault Categories:** `code_defect`, `configuration_error`, `resource_exhaustion`, `network_fault`, and `dependency_failure`. All RE3 cases have the category `code_defect`.

## Scores of `gpt-6-luna`

`dev` is the development split.

```text
metric        dev          95% interval                held-out     95% interval                all          95% interval
strict match  19.0%        4.6% to 37.8%               6.2%         0.0% to 14.8%               15.2%        4.4% to 28.7%
component@1   44.4%        25.9% to 63.3%              55.6%        22.2% to 88.9%              47.8%        31.9% to 64.9%
consistency   17.5%        3.4% to 35.5%               0.0%         0.0% to 29.9%               12.2%        2.2% to 25.3%
inconclusive  0.5%         0.0% to 1.6%                0.0%         0.0% to 29.9%               0.4%         0.0% to 1.1%
failed        15.9%        8.7% to 22.9%               4.9%         1.2% to 9.9%                12.6%        7.1% to 18.4%
cost          USD 0.00464  USD 0.00347 to USD 0.00572  USD 0.00460  USD 0.00336 to USD 0.00595  USD 0.00463  USD 0.00372 to USD 0.00550
latency       14.6 s       11.8 s to 17.3 s            14.0 s       11.7 s to 16.6 s            14.4 s       12.4 s to 16.5 s
```

## Scores of `restart-rule`

```text
metric        dev          95% interval                held-out     95% interval                all          95% interval
strict match  71.4%        49.2% to 90.5%              74.1%        44.4% to 96.3%              72.2%        54.9% to 88.4%
component@1   98.4%        95.1% to 100.0%             85.2%        63.0% to 100.0%             94.4%        86.2% to 100.0%
consistency   71.4%        49.2% to 90.5%              74.1%        44.4% to 96.3%              72.2%        54.9% to 88.4%
inconclusive  0.0%         0.0% to 17.6%               0.0%         0.0% to 29.9%               0.0%         0.0% to 12.5%
failed        0.0%         0.0% to 17.6%               0.0%         0.0% to 29.9%               0.0%         0.0% to 12.5%
cost          USD 0.00000  USD 0.00000 to USD 0.00000  USD 0.00000  USD 0.00000 to USD 0.00000  USD 0.00000  USD 0.00000 to USD 0.00000
latency       0.0 s        0.0 s to 0.1 s              0.1 s        0.0 s to 0.1 s              0.1 s        0.0 s to 0.1 s
```

## Paired difference: `gpt-6-luna` minus `restart-rule`

Development split:

```text
metric        before       after        difference    95% interval
strict match  71.4%        19.0%        -52.4%        -74.9% to -29.0%
component@1   98.4%        44.4%        -54.0%        -72.0% to -35.6%
consistency   71.4%        17.5%        -54.0%        -76.3% to -30.6%
inconclusive  0.0%         0.5%         +0.5%         +0.0% to +1.6%
failed        0.0%         15.9%        +15.9%        +8.7% to +22.9%
cost          USD 0.00000  USD 0.00464  USD +0.00464  USD +0.00347 to USD +0.00572
latency       0.0 s        14.6 s       +14.5 s       +11.8 s to +17.2 s
```

Held-out split:

```text
metric        before       after        difference    95% interval
strict match  74.1%        6.2%         -67.9%        -90.1% to -40.7%
component@1   85.2%        55.6%        -29.6%        -59.3% to -7.4%
consistency   74.1%        0.0%         -74.1%        -96.3% to -44.4%
inconclusive  0.0%         0.0%         +0.0%         +0.0% to +0.0%
failed        0.0%         4.9%         +4.9%         +1.2% to +9.9%
cost          USD 0.00000  USD 0.00460  USD +0.00460  USD +0.00336 to USD +0.00595
latency       0.1 s        14.0 s       +13.9 s       +11.6 s to +16.5 s
```

## Why the score is low

These facts come from the 189 Investigations of the development split only.

| System | Strict match | Correct component | Failed |
| --- | ---: | ---: | ---: |
| RE3-OB | 36 of 63 | 55 of 63 | 1 |
| RE3-SS | 0 of 63 | 3 of 63 | 19 |
| RE3-TT | 0 of 63 | 26 of 63 | 10 |

1. **An error that is always there looks like the cause (RE3-SS).** `queue-master` cannot reach `docker.sock` in all 21 cases, before and after the injection (median 644 lines before and 575 after). The model blamed `queue-master` in 24 of its 44 answers. No tool compares the time before with the time after. #91 (Signals) and #92 (window comparison) add this.
2. **The service with the visible error is not the faulty one (RE3-TT).** In the 36 Investigations of `ts-auth-service`, the model blamed an order service 26 times. That service fails because it receives an empty user id.
3. **The category is wrong when the component is right.** The model found the component 84 times, and 48 of these answers have a wrong Fault Category. Often the logs show only a restart, and the model then selects `configuration_error` or `resource_exhaustion`.

## Limits of this Sweep

**Rate limits.** 34 Investigations (30 development, 4 held-out) failed with `rate_limited`, and they count as not correct.

- The account limit is 2,000,000 tokens for each minute, and 4 parallel Investigations need more. We ran the last 38 with `--parallel 1`.
- The provider asked for waits of about 0.5 s. The loop obeys that time exactly, so its 5 attempts ended after a median of 2.5 s.
- This does not change the conclusion. Without the failures, the strict match is 17.4% (41 of 236). If all 34 were correct, it would be 27.8%.

**Stops.** The Sweep stopped 2 times and resumed. The cost of the Investigations in progress at those times, 8 at most, is not in the total. The latency includes the waits before retries, and the number of parallel Investigations was not constant.

**Labels of RE3.**

- In 2024-12 the maintainer wrote that the RE3 labels were still in work.
- One `root_cause.txt` file is a copy of the file of another case. We do not read these files.
- Only 8 cases name a gold evidence line, so this Sweep does not score citations.
- All cases have one Fault Category. It lowers the strict match here, but it cannot show that the model separates categories.
- The Onset Time is the injection time, with a tolerance of 60 s.

**Data.** RE3 is fault injection on 3 demonstration systems, not a record of production incidents. The 90 cases come from 27 faults of 9 services. The intervals use the faults as clusters. The 2 splits have fewer than 20 clusters each, so their real intervals are probably wider.

## Repeat the result

Run the `sweep` command of [Benchmark scenarios](../benchmark.md#commands) with each split, then `report` and `compare`. A finished Sweep prints its table again with no call. A new Sweep gives other numbers, because the model is not deterministic.
