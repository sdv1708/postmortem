# A bounded investigator loop replaces the fixed prompt chain

Decided 2026-12-23.

The **Baseline Chain** sends all evidence inline to each role in a fixed order of static prompts, so it cannot read a long log and cannot look for evidence that it was not given. We replace it with a bounded **Investigation**: the **Investigator** selects each **Step**, reads evidence through typed tools, and records **Findings** that must pass the **Finding Gate**. An independent **Falsifier** then tries to refute each RCA Hypothesis.

## Evidence for the change

Measured on commit `bb978a6`, recorded in `tasks/architecture-review.md`:

- One run makes 2 + 2N + K model calls in sequence, for N hypotheses and K impact claims. No role uses a tool.
- The largest log that a run accepts is 6,806 lines. At that size each prompt is about 338,000 tokens (at 4 characters for each token), which is 2.6 times a 128,000-token window.
- A 100,000-line log is rejected at run creation with HTTP 422.
- No retrieval exists. The only reference to chunk text in the backend is the line that writes it.

## The decision

- The model selects its next Step. It has no fixed stage order.
- The Investigator reads evidence only through tools. Evidence text does not go into the prompt in full.
- A Finding is recorded only when it passes 3 checks: its citations exist, its stated order of events agrees with the evidence times, and a model from a second family judges that the cited lines support it.
- The Falsifier runs on a model family that the Investigator does not use, with a fresh context and its own tool access.
- One Investigation has a limit of 40 tool calls and 10 minutes. At a limit, the result is an **Inconclusive Investigation** with the best-supported hypotheses and the Evidence Gaps. The system does not force an answer.
- A **Failed Investigation** is a different end: the model calls failed, or the model made 5 malformed tool calls. It says nothing about the evidence, so a score must not count it as inconclusive.
- Each Investigation records its full **Trajectory**.

## Considered options

- **Harden the fixed chain** (parallel calls, strict output schemas, a temporal check in code). Rejected as the end state, because all evidence stays inline and long logs stay rejected. Its parts are not lost: the new model client, the temporal check, and the typed causal fields are all needed by the loop too.
- **Many cooperating agents**, each with one signal type. Rejected. Teams that built this design report that prose handoffs between agents are ambiguous and that parts can pass while the whole fails. One Investigator plus one Falsifier keeps one handoff.
- **Keep the constraint of the client brief**, which asked for "a deterministic orchestration pattern, not as a free-form agent chat". Rejected with the brief. The project is now an engineering showcase, and the brief no longer binds.

## Consequences

- Cost and stop behavior vary more between Investigations than between chain runs. The limits bound the worst case. Each **Sweep** runs each scenario several times and reports the spread.
- A test with a live model is not repeatable. CI replays recorded Trajectories with no API key.
- The Baseline Chain stays runnable until the comparison Sweep is published. Then its code goes, together with the ADRs that describe only the chain (0026, 0033, 0034, 0036, 0043).
- The independent Falsifier rests on published measurements from other teams with small samples. Our own Sweeps must show that it helps here.
