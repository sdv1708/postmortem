# Prompt tuning — deepen RCA reasoning (handoff)

**You are picking this up cold. This file is your brief. Follow it end to end.**

Goal: make the agent's causal reasoning **deeper** — specifically, fix the gaps a
live run of the `search-pool-cascade` tutorial scenario exposed. This is a
**prompt-only** change to two Reasoning Roles. Do not weaken the deterministic
trust floor, the strict JSON schemas, or the token behavior.

---

## 1. Context you need

- App: an evidence-grounded incident-analysis pipeline (FastAPI backend under
  `backend/postmortem/`). Reasoning roles each own a system prompt and a strict
  JSON output schema. Relevant roles here: the **builder** (`rca.py`) and the
  **falsifier** (`falsification.py`).
- A purpose-built test scenario lives at **`tutorial/`**. Read these first — they
  are the spec:
  - `tutorial/EXPECTED_REASONING.md` — the depth bar + grading checklist. **This is
    the acceptance criteria for your change.**
  - `tutorial/scenario/` — the runnable scenario (manifest + 7 evidence files +
    golden `replay/` outputs + `ground_truth_postmortem.md`).
- The scenario is a **layered cascade**: failure **mechanism** = connection-pool
  exhaustion; **trigger** = a feature flag adding an unindexed facet query;
  **amplifiers** = a no-backoff retry storm + flash-sale traffic. The obvious
  answers (deploy, traffic, Elasticsearch fault) are red herrings with explicit
  counter-evidence.

## 2. What a live run got wrong (the findings to remediate)

A real run produced cited, falsified, ranked hypotheses (the pipeline works), but
missed the depth in four concrete ways:

1. **Treated causal layers as rival hypotheses.** It emitted "Feature Flag",
   "Increased Traffic", and "Slow Query" as *competing* explanations. "Slow Query"
   is not a rival to "Feature Flag" — it is the *mechanism by which the flag causes
   harm*. The run never synthesized a single **mechanism → trigger → amplifier**
   chain.
2. **Missed an entire amplifier: the retry storm.** `search-api.log:6` and
   `traffic-metrics.log:3` show `retry_rate=3.1x` with duplicate queries. No
   hypothesis mentioned it, so remediation lacked backoff/circuit-breaker.
3. **Red herrings appeared only as counterclaims, not as explicit rejected
   hypotheses.** The deploy and ES-fault framings were used defensively but not
   surfaced-then-rejected as their own ranked-down hypotheses.
4. **Falsifier fabricated a temporal counterclaim.** It challenged the correct
   hypothesis with "the pool was already at 20/20 **before the flag was enabled**",
   citing `traffic-metrics.log:2` — timestamped **14:05**, which is *after* the flag
   at **14:02** (baseline `pool_active=6/20` at 13:30). It misread event ordering to
   manufacture a challenge.

## 3. What to change (prompt-only)

### A. Builder — `backend/postmortem/rca.py`, `_SYSTEM_PROMPT` (around line 72)
Revise the system prompt so a sound answer must:
- **Distinguish causal layers in each hypothesis's reasoning**: state whether the
  hypothesis is the **failure mechanism** (what actually broke), the **trigger**
  (what set it off), or an **amplifying condition** (what made it worse/faster), and
  how it relates to the others. The schema has no role field, so express this in the
  `summary` prose — do NOT invent new JSON keys (see §4).
- **Not argue a hypothesis against its own sub-cause.** Layers of one chain are not
  competing hypotheses; competing hypotheses are mutually exclusive explanations.
- **Enumerate amplifying conditions explicitly** (e.g. retry storms, traffic,
  missing backpressure), each cited — so amplifiers like the retry storm are not
  dropped.
- **Surface the obvious wrong answers as explicit hypotheses and rank them down**
  with cited contradicting evidence (rather than only rebutting them inside another
  hypothesis's challenge).

### B. Falsifier — `backend/postmortem/falsification.py`, `_system_prompt(...)` (line 167; both the PROPOSALS_ALLOWED and PROPOSALS_FORBIDDEN variants)
Revise so the falsifier must:
- **Verify timeline/event ordering against the cited evidence before asserting any
  temporal counterclaim.** A counterclaim that an event preceded another must cite
  timestamps that actually support it. (Directly kills finding #4.)
- **Distinguish "a rival cause" from "a different layer of the same cause."** A
  counterclaim should attack the hypothesis's *causal role*, not restate a
  co-occurring amplifier as if it refutes the mechanism.

### C. (Optional, minor) Incident facts — `incident_facts.py`, `_SYSTEM_PROMPT`
Only if impact claims read vaguely: reinforce concrete, cited, quantified impact.
Not the priority.

## 4. Guardrails — do NOT

- **Do not touch `drafting.py`.** It is a **deterministic template**
  (`DeterministicPostmortemComposer`), not an LLM — there is no drafting prompt. The
  reviewed depth comes from builder + falsifier output.
- **Do not change the JSON output schemas** (`RcaHypothesis`/`RcaGenerationOutput`
  in `rca.py`; the falsifier challenge model). A strict-schema break fails runs.
  Causal-role *labels* (failure_mechanism/trigger/amplifying_condition) are a
  conclusion-stage concept (ADR 0039) assigned by a human — keep the layering in
  prose. (A structured `causal_layer` enum on hypotheses is a larger, separate
  change; only do it if explicitly asked.)
- **Do not move quality gating into the model.** The deterministic floor and
  citation verification remain the trust authority (ADR 0010).
- **Do not re-tighten the output-token caps** in `provenance.py`
  (`ROLE_OUTPUT_TOKEN_CAPS`) — they were loosened on purpose; tightening them
  truncates valid JSON.
- **Bump the prompt version** for any role whose prompt you change, so runs remain
  comparable in Experiment Metadata (ADR 0025). Find the constant with
  `grep -rn "rca-1\|prompt_version\|PROMPT_VERSION" backend/postmortem` and increment
  it (e.g. `rca-1` → `rca-2`); update any test that asserts the old value.

## 5. Verify

1. **Run the tutorial scenario against a real provider** and grade the output
   against the checklist in `tutorial/EXPECTED_REASONING.md`. Acceptance = all four
   findings in §2 are fixed:
   - a single mechanism → trigger → amplifier chain is articulated (not flat rivals);
   - the retry storm appears as an amplifier with remediation (backoff/circuit-breaker);
   - the deploy and ES-fault red herrings appear as explicit rejected hypotheses;
   - no fabricated temporal counterclaim (ordering matches cited timestamps).
   - Real-run recipe: see the in-process harness pattern in project memory
     (`token-measurement-harness`) — fresh sqlite, `expire_on_commit=False`,
     `AnalysisService(...).execute_run(...)`, then read the hypotheses/challenges.
     Provider key is in the repo-root `.env`.
2. **Backend suite green**: `cd backend && .venv/Scripts/python.exe -m pytest -q`.
   Update any test that pinned a prompt-version string.
3. **Watch the schema-invalid / Targeted-Repair rate** — a longer prompt must not
   push the builder into truncation/repair. If it does, the caps in `provenance.py`
   already have headroom; investigate the output, do not re-cap.
4. Compare the run against the golden outputs in `tutorial/scenario/replay/` and
   `tutorial/scenario/ground_truth_postmortem.md`.

## 6. Deliver

Small, focused branch: the two prompt edits (+ optional incident-facts), the
prompt-version bump, any test updates. Commit message + PR should show a
before/after of the tutorial run against the four findings. Keep the diff to prompts
+ versions; no schema, no floor, no caps.

## 7. File map

- Builder prompt: `backend/postmortem/rca.py` (`_SYSTEM_PROMPT`, ~line 72)
- Falsifier prompt: `backend/postmortem/falsification.py` (`_system_prompt`, ~line 167)
- Incident-facts prompt: `backend/postmortem/incident_facts.py` (`_SYSTEM_PROMPT`)
- Deterministic composer (DO NOT prompt-tune): `backend/postmortem/drafting.py`
- Output caps (DO NOT tighten): `backend/postmortem/provenance.py`
- Depth bar / acceptance criteria: `tutorial/EXPECTED_REASONING.md`
- Scenario + golden outputs: `tutorial/scenario/`
