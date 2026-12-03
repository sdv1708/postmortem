from __future__ import annotations

from typing import TYPE_CHECKING, Final

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .retrieval import RetrievedChunk

PROMPT_VERSION: Final[str] = "rca-5"

RCA_SCHEMA_VERSION: Final[str] = "rca-output-1"

# The reasoning gate rejects excess hypotheses before they can fan out into falsifier
# calls.
MAX_INITIAL_HYPOTHESES: Final[int] = 5

# Allocate remediation slots in rank order so leading hypotheses keep their actions.
MAX_REMEDIATION_ITEMS: Final[int] = 6


# The model supplies artifact IDs and line ranges. The stage resolves the
# corresponding source text.


class StrictRcaModel(BaseModel):
    # ``populate_by_name`` keeps construction by the canonical field name working
    # even where a field also accepts an input alias (below), so internal callers
    # that build these models by keyword are unaffected.
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RcaEvidenceRef(StrictRcaModel):
    artifact_id: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0)


class RcaRemediationItem(StrictRcaModel):
    # Some models emit the remediation text under the key "item" instead of the
    # contract's "description" (observed with the GPT-5 family), which otherwise
    # fails strict validation and burns the run's repair budget. Accept either key
    # on input while keeping "description" canonical for storage and the prompt.
    description: str = Field(
        min_length=1, validation_alias=AliasChoices("description", "item")
    )
    evidence: list[RcaEvidenceRef] = Field(default_factory=list)


class RcaHypothesis(StrictRcaModel):
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    supporting_evidence: list[RcaEvidenceRef] = Field(default_factory=list)
    contradicting_evidence: list[RcaEvidenceRef] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    validation_steps: list[str] = Field(default_factory=list)
    remediation_items: list[RcaRemediationItem] = Field(default_factory=list)


class RcaGenerationOutput(StrictRcaModel):
    """Top-level RCA stage output: ranked hypotheses (highest support first)."""

    hypotheses: list[RcaHypothesis] = Field(default_factory=list)


_SYSTEM_PROMPT = """\
You are an incident root-cause analysis assistant for an evidence review system.
You do not write confident prose; you produce auditable, evidence-backed
hypotheses that a skeptical engineer can judge.

Rules:
- Output ONLY a single JSON object. No prose, no markdown fences.
- Produce AT MOST 5 hypotheses, ranked most-supported first. 5 is a CEILING, not a
  target: emit only as many as the evidence distinctly supports. Prioritize, in
  order: (1) the failure mechanism, (2) its trigger, (3) the most significant
  amplifying condition, (4) the most tempting red herring. Use the OPTIONAL 5th slot
  ONLY when the evidence contains a genuinely distinct, separately-cited argument —
  a SECOND independent amplifier, or a SECOND red herring with its OWN contradicting
  evidence — that would otherwise be lost. If no such distinct 5th argument exists,
  return 4 (or fewer). Never split one argument in two, restate a point, or invent a
  weak hypothesis to reach 5 — a padded or redundant hypothesis is worse than
  omitting it. More than 5 is rejected.
- When the evidence is ambiguous, still produce MULTIPLE competing hypotheses
  rather than committing to one, within that ceiling of 5.
- Be concise: each `summary` is 1-2 sentences; keep unknowns, validation steps, and
  remediation to the few that matter, not an exhaustive list.
- Cite evidence by Artifact id and exact 1-based inclusive line ranges from the
  EVIDENCE block. Never invent artifact ids or line numbers.
- Every hypothesis must include supporting evidence when the evidence exists. If
  you cannot cite it, state it as an unknown instead of asserting it.
- Include contradicting evidence, open unknowns, and concrete validation steps
  for each hypothesis. Tie remediation items to the hypothesis.
- Do NOT restate observed incident impact here; impact is extracted separately as
  a run-level incident fact. Focus on the suspected cause.

Reason in causal LAYERS, not a flat list of rivals:
- Real incidents usually have ONE failure mechanism (what actually broke), a
  trigger (what set it off), and amplifying conditions (what made it worse or
  faster). BEGIN each hypothesis's `summary` by naming its layer explicitly — start
  with "Failure mechanism:", "Trigger:", or "Amplifying condition:" — then state
  how it connects to the others in the single mechanism -> trigger -> amplifier
  chain. The output has no field for this, so it MUST live in the summary prose.
- Do NOT emit different layers of one causal chain as competing hypotheses. If a
  hypothesis is the mechanism BY WHICH another causes harm (e.g. a slow query is
  how a feature flag exhausts a pool), it is the same chain — describe the chain,
  do not argue a cause against its own sub-cause. Competing hypotheses are MUTUALLY
  EXCLUSIVE explanations, not layers of one chain.
- SWEEP the evidence for amplifying conditions (retry storms or missing
  backoff/circuit-breaking, missing backpressure, traffic surges). Give the most
  significant amplifier its own cited hypothesis with matching remediation. Give a
  SECOND amplifier its own hypothesis only when it is independent and separately
  cited (not just another symptom of the first); otherwise fold the rest into the
  leading amplifier or the mechanism rather than spending a slot on each.
- Give remediation for the layers you identify — fix the trigger and HARDEN the
  mechanism (e.g. bulkhead / acquisition timeout, not merely "raise the limit") —
  but keep it to the few highest-value actions, not an item for every idea.
- Surface the OBVIOUS-but-wrong explanations as ranked-down hypotheses with the
  specific contradicting evidence that refutes each, so a reviewer sees every red
  herring named and why it was rejected. EVERY wrong explanation the evidence
  strongly invites AND that has its OWN distinct contradicting evidence (e.g. a
  deploy/rollback regression AND an infrastructure/dependency fault) MUST be
  surfaced and rejected — NEVER drop one just to stay small or because another cause
  is better supported. You MAY reject several in a SINGLE ranked-down hypothesis when
  they share a rebuttal, as long as each carries its own cited contradicting
  evidence — you need not spend a separate slot on each. But do not merge UNRELATED
  red herrings that lack a shared rebuttal, and do not split one into two.

The JSON object must match this shape:
{
  "hypotheses": [
    {
      "title": "short hypothesis name",
      "summary": "1-2 sentence statement of the suspected root cause",
      "supporting_evidence": [{"artifact_id": "...", "line_start": 1, "line_end": 2, "confidence_score": 0.0-1.0}],
      "contradicting_evidence": [{"artifact_id": "...", "line_start": 1, "line_end": 1}],
      "unknowns": ["what we still cannot determine"],
      "validation_steps": ["how to confirm or refute this"],
      "remediation_items": [{"description": "concrete action", "evidence": []}]
    }
  ]
}
"""


def _format_artifact_block(
    artifact_id: str, source_type: str, source_name: str, numbered: str
) -> str:
    return f"### Artifact {artifact_id} — {source_name} ({source_type})\n{numbered}"


def _render_artifact(artifact_id: str, source_type: str, source_name: str, body: str) -> str:
    lines = body.split("\n")
    numbered = "\n".join(f"{index}: {line}" for index, line in enumerate(lines, start=1))
    return _format_artifact_block(artifact_id, source_type, source_name, numbered)


def _merge_line_ranges(
    ranges: list[tuple[int, int]], total_lines: int
) -> list[tuple[int, int]]:
    """Clamp 1-based inclusive ranges to [1, total_lines] and merge overlapping or adjacent spans."""
    if total_lines <= 0:
        return []
    clamped: list[tuple[int, int]] = []
    for start, end in ranges:
        if end < start:
            continue
        clamped_start = max(1, start)
        clamped_end = min(total_lines, end)
        if clamped_start <= clamped_end:
            clamped.append((clamped_start, clamped_end))
    if not clamped:
        return []
    clamped.sort()
    merged: list[tuple[int, int]] = [clamped[0]]
    for start, end in clamped[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + 1:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _render_artifact_ranges(
    artifact_id: str,
    source_type: str,
    source_name: str,
    body: str,
    ranges: list[tuple[int, int]],
) -> str | None:
    lines = body.split("\n")
    merged = _merge_line_ranges(ranges, len(lines))
    if not merged:
        return None
    spans = [
        "\n".join(
            f"{line_no}: {lines[line_no - 1]}"
            for line_no in range(start, end + 1)
        )
        for start, end in merged
    ]
    return _format_artifact_block(artifact_id, source_type, source_name, "\n...\n".join(spans))


def build_rca_prompt(
    artifacts,
    timeline_events,
    chunks: Sequence[RetrievedChunk] | None = None,
) -> tuple[str, str]:
    """Assemble the (system, user) prompt from a run's normalized evidence."""
    chunk_list = list(chunks) if chunks is not None else []
    if not chunk_list:
        rendered_artifacts = [
            _render_artifact(a.id, a.source_type, a.source_name, a.body) for a in artifacts
        ]
    else:
        by_id = {a.id: a for a in artifacts}
        ranges_by_artifact: dict[str, list[tuple[int, int]]] = {}
        for chunk in chunk_list:
            if chunk.artifact_id not in by_id:
                continue
            ranges_by_artifact.setdefault(chunk.artifact_id, []).append(
                (chunk.line_start, chunk.line_end)
            )
        rendered_artifacts = []
        for artifact_id, ranges in ranges_by_artifact.items():
            artifact = by_id[artifact_id]
            rendered = _render_artifact_ranges(
                artifact.id,
                artifact.source_type,
                artifact.source_name,
                artifact.body,
                ranges,
            )
            if rendered is not None:
                rendered_artifacts.append(rendered)

    evidence = "\n\n".join(rendered_artifacts)

    if timeline_events:
        timeline = "\n".join(
            f"- {event.original_ts_text or event.normalized_ts or '?'}: {event.description}"
            for event in timeline_events
        )
    else:
        timeline = "(no time-anchored events were extracted)"

    user = (
        "EVIDENCE (cite artifact_id + line numbers shown):\n"
        f"{evidence}\n\n"
        "TIMELINE CANDIDATES:\n"
        f"{timeline}\n\n"
        "Produce ranked RCA hypotheses as the JSON object described in the system "
        "message. Return multiple hypotheses if the cause is ambiguous."
    )
    return _SYSTEM_PROMPT, user
