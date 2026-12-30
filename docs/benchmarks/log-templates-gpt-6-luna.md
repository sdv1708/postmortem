# Sweep with Log Templates (#90): `gpt-6-luna`

**Result on long logs: the strict match rose from 40.7% to 92.6%, and the mean cost fell by 52%.** At 1,000,000 lines, it rose from 0 of 9 to 8 of 9.

**Result on RE3: the strict match did not change (20.6% before, 19.0% after), and the mean cost rose by 51%.** The correct component rose from 49.2% to 69.8%. The Fault Category is still wrong in most of these answers.

## What we ran

- **Version:** `versions/gpt-6-luna-templates.json` on commit `62329e8`, on 2026-12-29. It adds the tool `templates_list` and the template filter of `lines_search`.
- **Scenarios:** the 63 development cases of RE3 with 1 repeat, and the long-evidence set with 3 repeats (27 Investigations). The held-out split did not run.
- **Before:** the Sweeps of [#89](re3-gpt-6-luna-after-89.md) and [#98](long-evidence-gpt-6-luna.md), on the same scenarios with the same number of repeats.
- **Cost:** USD 0.54, with a test of 3 cases. The estimate was USD 0.50 to 0.85. We did not change the code after the test.

## Long logs

| Lines | Strict match before | After | Mean Steps before | After | Mean input tokens before | After |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 8 of 9 | 8 of 9 | 5.1 | 6.8 | 58,281 | 70,807 |
| 100,000 | 3 of 9 | 9 of 9 | 7.9 | 4.4 | 122,545 | 44,316 |
| 1,000,000 | 0 of 9 | 8 of 9 | 9.9 | 5.2 | 211,531 | 50,765 |

```text
metric            before       after        difference    95% interval
strict match      40.7%        92.6%        +51.9%        +33.3% to +66.7%
component@1       66.7%        92.6%        +25.9%        +0.0% to +44.4%
consistency       33.3%        77.8%        +44.4%        +33.3% to +66.7%
gold line recall  13.0%        28.7%        +15.7%        +11.1% to +19.4%
cost              USD 0.00438  USD 0.00209  USD -0.00229  USD -0.00264 to USD -0.00189
latency           14.4 s       9.6 s        -4.9 s        -7.0 s to -2.2 s
```

- **The length no longer decides the result.** A long log has almost the same number of templates as a short one, so the first tool output shows the full hour.
- **Both wrong answers are the old error.** The model blames the payment provider for timeouts that occur during the full hour. #92 (window comparison) can show that they are constant.

## RE3

| System | Strict match before | After | Correct component before | After | Mean Steps before | After |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RE3-OB | 13 of 21 | 12 of 21 | 18 of 21 | 20 of 21 | 5.7 | 7.5 |
| RE3-SS | 0 of 21 | 0 of 21 | 2 of 21 | 9 of 21 | 9.3 | 11.1 |
| RE3-TT | 0 of 21 | 0 of 21 | 11 of 21 | 15 of 21 | 9.8 | 14.3 |
| All | 13 of 63 | 12 of 63 | 31 of 63 | 44 of 63 | 8.3 | 11.0 |

```text
metric            before       after        difference    95% interval
strict match      20.6%        19.0%        -1.6%         -5.1% to +0.0%
component@1       49.2%        69.8%        +20.6%        +5.6% to +37.9%
inconclusive      0.0%         3.2%         +3.2%         +0.0% to +7.4%
cost              USD 0.00498  USD 0.00749  USD +0.00252  USD +0.00069 to USD +0.00420
latency           15.3 s       19.2 s       +4.0 s        +0.4 s to +7.5 s
```

- **15 cases gained the correct component, and 2 lost it.** Many gains are cases where the model blamed `queue-master` or `ts-order-service` before.
- **The Fault Category prevents the strict match.** Of the 44 answers with the correct component, 36 also have a correct Onset Time. Only 12 of these 36 have the category `code_defect`, which is the category of each RE3 case. Before, 29 answers had the correct component and Onset Time, and 13 had the category too.
- **2 Investigations are inconclusive.** Both reached the limit of 40 tool calls. Before, no Investigation did.
- **The cost rose because the model reads more.** The mean input went from 166,651 to 318,715 tokens. RE3-TT has 206 to 478 templates in a case, so one page of 50 does not show them all.

## How to read it

- **The long logs are a best case for templates.** They are synthetic, and one log has 58 or 59 templates. A real log of this length can have many more.
- **There are only 3 long incidents, and 18 clusters in RE3.** The real intervals are probably wider. RE3 has 1 repeat.
- **We built the rules while we looked at the templates of these same development cases.** We did not look at a model result until the rules were complete.
- **A part of the RE3 component gain needs little diagnosis.** We tested 6 rules that use no model. The best one takes the newest template with 10 or more lines. It names the correct component in 37 of 63 RE3 cases, against 44 for the model. On the long logs with 10,000 and 100,000 lines, no rule solves more than 3 of 6 scenarios.

## What this means for the next tickets

1. **#92 (window comparison)** has a clear target: the constant provider timeouts, which caused both wrong answers on long logs.
2. **#91 (Signals)** can select the few unusual templates, so that the model does not read page after page on RE3-TT.
3. **The Fault Category is now the largest loss on RE3.** 24 answers have the correct component and Onset Time but a wrong category.

To run it again, from `backend/` (this costs about USD 0.53):

```sh
python -m postmortem.benchmark sweep versions/gpt-6-luna-templates.json --set scenario_sets/re3-dev.json \
    --parallel 2 --scenarios D:/postmortem-data/scenarios --out D:/postmortem-data/sweeps/90-gpt-6-luna-templates/dev
python -m postmortem.benchmark sweep versions/gpt-6-luna-templates.json --set scenario_sets/long-evidence.json \
    --repeats 3 --parallel 1 --scenarios D:/postmortem-data/scenarios --out D:/postmortem-data/sweeps/90-gpt-6-luna-templates/long
```
