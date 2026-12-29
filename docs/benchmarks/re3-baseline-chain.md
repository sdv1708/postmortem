# The Baseline Chain on RE3 (#88)

**Result: as it is, the old six-stage chain rejects all 90 cases of RE3. With cut evidence, it names the correct component in 31.7% of the 63 development cases, and the Investigator in 49.2%.** The interval of the difference, -5.0% to +41.0%, contains 0. So this Sweep does not prove that the Investigator finds the component more often. It does show that one Investigation costs 34 times less and takes less than a third of the time.

```text
version             repeats  component@1  95% interval     strict match  invalid   rejected   cost         latency
gpt-6-luna (#89)    1        49.2%        28.1% to 70.5%   20.6%         0 of 63   0 of 63    USD 0.00498  15.3 s
baseline-chain      1        0.0%         0.0% to 17.6%    not scored    0 of 63   63 of 63   USD 0.00000  0.5 s
baseline-chain-cut  1        31.7%        15.6% to 50.0%   not scored    31 of 63  0 of 63    USD 0.16852  52.3 s
restart-rule (#87)  3        98.4%        95.1% to 100.0%  71.4%         0 of 189  0 of 189   USD 0.00000  0.0 s
```

The chain has no Onset Time and no Fault Category, so its rows report component match at rank 1 only. The restart rule uses a [shortcut of the data](../benchmark.md#known-limit-the-restart-shortcut), and it is not a diagnosis.

## What we ran

- **Scenarios:** "as it is" on all 90 cases. The cut on the 63 development cases, 1 repeat, on commit `0bdc95c`. The cut did not run on the held-out split.
- **Model:** `gpt-6-luna` with the same settings for the chain and for the Investigator.
- **Cut rule:** the latest lines of each container, in equal shares, up to 200 chunks and 300,000 characters. It does not read the ground truth.
- **Score:** Code finds the component name in the title of the lead hypothesis, or in its summary if the title names none. Capitals and spaces have no effect.
- **Cost:** USD 10.62 for the 63 cases, and USD 0.53 for a test of 3 cases. The estimate was USD 11. No run failed.

## Correct component for each system

| System | Baseline Chain, cut | Investigator |
| --- | ---: | ---: |
| RE3-OB | 13 of 21 | 18 of 21 |
| RE3-SS | 7 of 21 | 2 of 21 |
| RE3-TT | 0 of 21 | 11 of 21 |
| All | 20 of 63 | 31 of 63 |

The chain is better on RE3-SS. There the Investigator blames `queue-master` most of the time, for an error that is always present. #91 and #92 are for that problem.

## Why the chain is wrong

1. **It reads what the cut gives it.** In RE3-TT, about 45 containers share the 300,000 characters, so each one keeps 14 to 23 lines. The chain cannot ask for more.
2. **It puts a side effect first.** In 14 of the 63 cases, the text of the lead hypothesis calls itself an amplifying condition and not the cause.

## How much the scoring rule matters

31 answers of the chain are `invalid`: 28 name no component, and 3 name more than one. As a check, we counted each lead hypothesis that contains the name of the faulty component in any form, for example "cart" for `carts`. This is an upper limit, because "cart" is also a common word.

| System | Our rule | Upper limit |
| --- | ---: | ---: |
| RE3-OB | 13 | 15 |
| RE3-SS | 7 | 16 |
| RE3-TT | 0 | 0 |
| All | 20 of 63 | 31 of 63 |

At the upper limit, the chain is equal to the Investigator. So the gap in the component score depends on the rule, and mostly on RE3-SS. The result on RE3-TT does not depend on it.

## Limits

- **The cut often starts after the fault.** The log of the faulty component goes back to the fault time in 12 of the 63 cases. With a limit of 950,000 characters it is 15 cases, and the cost is almost 6 times higher.
- We changed the name match after the test of 3 cases, before the other 60 cases ran. The 3 cases are part of the 63. The change helps the chain.
- There is 1 repeat and there are 18 clusters, so the real intervals are probably wider.
