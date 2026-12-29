# The headline metric is three typed fields that code scores

Decided 2026-12-23.

Each RCA Hypothesis carries 3 typed fields: the **Root-Cause Component**, the **Fault Category**, and the **Onset Time**. Code compares them with the ground truth of the scenario. No judge model takes part in the headline number. We chose this because the earlier evaluation could not detect a wrong root cause, and because a judge model needs human labels that one person cannot supply at scale.

## Evidence for the change

Measured on commit `bb978a6`, recorded in `tasks/architecture-review.md`:

- A replay with the lead hypothesis "Solar flare bit flips corrupted the load balancer" passed 13 of 13 evaluation checks.
- No check read the ground truth. The ground-truth file reached only the input of a judge that never ran with a stored result.
- The comparison "multi-pass 4 of 4, builder-only 1 of 4" was true by construction: the baseline failed only the checks that count rows written by the step that it skips.

## The decision

- The Root-Cause Component is selected from the components present in the evidence of the scenario.
- The Fault Category is selected from a short fixed list. The list is coarser than the 5 code-fault types of RCAEval RE3, because logs cannot separate those types.
- The Onset Time must be within a tolerance of the true time. The scenario schema sets the tolerance.
- Two numbers are reported for each **Sweep**:
  - **Strict match**: the top-ranked hypothesis has all 3 fields correct. This is the headline.
  - **Component match at rank 1**: the top-ranked hypothesis names the correct component. This is the number that compares with published RCAEval scores (AC@1).
- A scorer test must fail a wrong-cause answer and an empty-challenge answer. The scorer is tested like product code.
- Each Sweep reports a confidence interval. Two versions are compared with paired differences on the same scenarios.

## Considered options

- **A judge model scores free text against a reference postmortem.** Rejected as the headline. A judge is trustworthy only after calibration against human labels, and the project has one rater. One team that measured this reports that a judge with no reference answer scored below chance. A judge still scores 2 text dimensions later (counterclaim validity and remediation quality), after a calibration on labeled outputs.
- **Keep the 13 structural checks as the score.** Rejected. They prove that sections and rows exist. They stay as smoke tests only.
- **Text match on a free-text root cause.** Rejected. It fails a correct answer for its wording.

## Consequences

- Exception (#88): the Baseline Chain has no typed fields. Code searches for one component name in the title of its lead hypothesis, or in the summary if the title names none, and its rows report component match at rank 1 only.
- The output contract is stricter: a hypothesis with no component, category, or time is invalid.
- Honest scores will be low at first. Published strict scores for strong models on hard public RCA benchmarks are 10% to 35%.
- Citation quality needs gold evidence lines, and RCAEval supplies almost none. The owner approves gold lines for 15 cases. Until then, the real-data proxy is the share of cited lines that come from the faulty component after the fault time. Synthetic scenarios have gold lines by construction.
- The fixed Fault Category list is a design choice that affects the score. The results page states the list.
