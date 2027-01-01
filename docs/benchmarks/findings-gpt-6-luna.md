# Sweep with Findings (#93): `gpt-6-luna`

**The scores did not change in a way that this Sweep can prove.** The strict match went from 12 to 14 of 63 cases, and the correct component from 44 to 42 of 63.

**An Investigation takes more Steps: 11.0 before, 14.5 after.** The mean cost rose by 7%, and the mean time by 7.2 seconds (37%).

**The order check had a gap, and a later change closes a part of it.** It rejected 14 hypotheses. In 6 of these cases the next answer passed with no mark, and none of the 6 added an earlier sign of the cause.

## What we ran

- **Version:** `versions/gpt-6-luna-findings.json` on commit `66b5021`, on 2026-12-30. It adds the tool `finding_record` and the causal chain. Log Templates are on, as before.
- **Scenarios:** the 63 development cases of RE3 with 1 repeat. The held-out split did not run.
- **Before:** the Sweep of [#90](log-templates-gpt-6-luna.md) on the same cases.
- **Cost:** USD 0.505 for the Sweep, and USD 0.623 with 3 tests of 3 cases. The estimate for the Sweep was USD 0.59 to 1.17. The run had a stop below USD 1.00, which did not act.
- We changed the order check after the first test and after the second test. Those 3 cases are also in this Sweep.

## Results

| System | Strict match before | After | Correct component before | After | Mean Steps before | After | USD before | After |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RE3-OB | 12 of 21 | 13 of 21 | 20 of 21 | 19 of 21 | 7.5 | 11.9 | 0.058 | 0.077 |
| RE3-SS | 0 of 21 | 0 of 21 | 9 of 21 | 6 of 21 | 11.1 | 15.7 | 0.168 | 0.211 |
| RE3-TT | 0 of 21 | 1 of 21 | 15 of 21 | 17 of 21 | 14.3 | 16.0 | 0.246 | 0.217 |
| All | 12 of 63 | 14 of 63 | 44 of 63 | 42 of 63 | 11.0 | 14.5 | 0.472 | 0.505 |

```text
metric            before       after        difference    95% interval
strict match      19.0%        22.2%        +3.2%         +0.0% to +7.9%
component@1       69.8%        66.7%        -3.2%         -14.3% to +7.5%
inconclusive      3.2%         1.6%         -1.6%         -4.5% to +0.0%
cost              USD 0.00749  USD 0.00801  USD +0.00052  USD -0.00141 to USD +0.00251
latency           19.2 s       26.4 s       +7.2 s        +3.0 s to +11.6 s
```

- **Strict match:** 2 cases gained it, and none lost it. One of them is the first strict match on RE3-TT.
- **Correct component:** 5 cases gained it, and 7 lost it.
- **Steps:** 48 cases took more Steps, 12 took fewer, and 3 took the same number. A mean of 4.0 Steps in each case sent a Finding.

## What the gate did

| Check | Rejections | What followed |
| --- | ---: | --- |
| Citation check | 0 | |
| Time check | 26 | |
| Finding check | 0 | |
| Order check | 14, one in each of 14 cases | 8 answers have the mark `late_cause`, and 6 passed with no mark |

2 other calls failed because the model used the id of a recorded Finding again.

- **The mark `late_cause`:** of the 8 marked answers, 4 have the correct component and 3 are strict matches. Of the 54 other answers, 38 have the correct component and 11 are strict matches. A rule that always rejects a late cause would block 3 of the 14 strict matches, unless the model found another answer.
- **The 6 answers that passed with no mark:** we read each one.
  - 4 used healthy requests, or the symptom itself, as evidence of the cause.
  - 2 changed only the symptoms.
- **One Finding as cause and symptom:** 18 of the 62 answers do this. The order check of this Sweep then compared a time with itself and passed. In this Sweep, 10 of the 18 have the correct component.

## How to read it

- **A Finding makes an answer easier to check, not proven to be better.** Each answer now names the lines, the time, and the role of its evidence.
- **An answer with no mark is not proof of a correct order.** The mark shows only a part of the late causes.
- **There are 18 clusters and 1 repeat.** The real intervals are probably wider. One case took 4 Steps in one run before Findings and 20 in another.

## What this means for the next tickets

1. **#94 (entailment)** must reject a healthy line as evidence of a cause. It must also see the role of a Finding, because a true statement can have the wrong role.
2. **The order check** now ignores a Finding that is also a symptom if another cause Finding has a comparable time. We made this change after the Sweep, so the numbers on this page do not include it.

We sent the recorded Findings and hypotheses of this Sweep to the new check, with no model call. 3 of the 62 answers get another outcome:

| Case | Outcome in the Sweep | Outcome now | Correct component |
| --- | --- | --- | --- |
| `re3-3812715354` | Passed after a rejection | Mark `late_cause` | Yes |
| `re3-2702681058` | Passed | First rejection | No |
| `re3-4129820402` | Passed | First rejection | No |

No strict match gets another outcome. This does not show what the model would do after the 2 new rejections. 5 of the 6 answers that passed after a rejection still pass. They use a healthy line, use another Finding of the same symptom, or change the symptoms. In 3 answers each cause Finding is also a symptom. They still pass with no mark, and all 3 have the wrong component.

To run it again, from `backend/` (this costs about USD 0.50):

```sh
python -m postmortem.benchmark sweep versions/gpt-6-luna-findings.json --set scenario_sets/re3-dev.json \
    --parallel 2 --scenarios D:/postmortem-data/scenarios --out D:/postmortem-data/sweeps/93-gpt-6-luna-findings/dev
python -m postmortem.benchmark compare D:/postmortem-data/sweeps/90-gpt-6-luna-templates/dev \
    D:/postmortem-data/sweeps/93-gpt-6-luna-findings/dev
```
