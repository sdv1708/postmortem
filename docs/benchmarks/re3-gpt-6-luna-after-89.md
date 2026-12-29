# Sweep after intake (#89): `gpt-6-luna`

**Result: intake (#89) made no measurable change to the score.** The strict match went from 19.0% to 20.6%. The interval of the difference, -1.1% to +5.6%, contains 0.

## What we ran

- **Scenarios:** the 63 development cases of RE3, 1 repeat, on commit `f9d84e2`. The held-out split did not run.
- **Cost:** USD 0.31. The estimate was USD 0.29.
- **Before:** the 3 repeats of [#87](re3-gpt-6-luna.md) on the same cases. For each case, we compare the new result with the mean of its 3 old results.

```text
metric        #87          #89          difference    95% interval
strict match  19.0%        20.6%        +1.6%         -1.1% to +5.6%
component@1   44.4%        49.2%        +4.8%         -2.8% to +12.4%
inconclusive  0.5%         0.0%         -0.5%         -1.6% to +0.0%
failed        15.9%        0.0%         -15.9%        -22.9% to -8.7%
cost          USD 0.00464  USD 0.00498  USD +0.00033  USD -0.00039 to USD +0.00111
latency       14.6 s       15.3 s       +0.7 s        -1.7 s to +3.2 s
```

## How to read it

- **The failures went away because of the load, not because of #89.** All 30 failures of #87 were `rate_limited`. This Sweep ran 2 Investigations at one time, and most of #87 ran 4.
- **The small gains can come from those failures.** Without the failed Investigations, the strict match is 22.6% in #87 and 20.6% here.
- **There are only 18 clusters**, so the real intervals are probably wider. One repeat cannot show a small change.

## What stays wrong

| System | Strict match | Correct component |
| --- | ---: | ---: |
| RE3-OB | 13 of 21 | 18 of 21 |
| RE3-SS | 0 of 21 | 2 of 21 |
| RE3-TT | 0 of 21 | 11 of 21 |

1. **RE3-SS: the model names the wrong component in 19 of 21 cases.** It blames `queue-master` in 12 of them. That service has the same error before the incident. #91 and #92 let the model see this.
2. **The category is wrong when the component is right.** The model found the component 31 times, and 17 of these answers have a wrong Fault Category. It selects `configuration_error` or `resource_exhaustion` for a defect in the code.
