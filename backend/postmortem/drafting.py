from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Protocol

# Bump when the template changes so stored drafts identify their composer.
POSTMORTEM_COMPOSER_VERSION: Final[str] = "postmortem-template-2"

# Show gaps and tests in rank order. The full lists stay on the individual challenges.
MAX_POSTMORTEM_EVIDENCE_GAPS: Final[int] = 5


@dataclass(frozen=True)
class HypothesisDigest:
    """Persisted hypothesis fields available to the deterministic composer."""

    rank: int
    title: str
    assumption: bool
    unknowns: tuple[str, ...]
    # Carry existing challenge gaps and tests into the draft without introducing
    # factual claims.
    challenge_evidence_gaps: tuple[str, ...] = ()
    challenge_falsification_tests: tuple[str, ...] = ()


@dataclass(frozen=True)
class PostmortemComposerContext:
    """Persisted facts and hypotheses available to the template."""

    incident_title: str
    incident_severity: str | None
    artifact_count: int
    timeline_event_count: int
    earliest_ts_text: str | None
    latest_ts_text: str | None
    hypotheses: tuple[HypothesisDigest, ...]
    # Distinct Artifact source types included in the run (e.g. "logs",
    # "deployment_notes"), used to name which evidence categories are missing when
    # the analysis must refuse. Empty tuple is treated as "unknown".
    present_source_types: tuple[str, ...] = ()


@dataclass(frozen=True)
class PostmortemDraft:
    """The composed sections that are not already structured claims."""

    summary: str
    lessons_learned: tuple[str, ...]
    # On refusal these fields explain the missing evidence. Otherwise they retain open
    # questions and tests from the challenges.
    evidence_sufficiency: str = "sufficient"
    evidence_gaps: tuple[str, ...] = ()
    next_validation_steps: tuple[str, ...] = ()


class PostmortemComposer(Protocol):
    """Compose a review draft from previously recorded facts and findings."""

    @property
    def version(self) -> str: ...

    def compose(self, context: PostmortemComposerContext) -> PostmortemDraft: ...


class DeterministicPostmortemComposer:
    """Compose the narrative from recorded run data without generating new facts."""

    version: Final[str] = POSTMORTEM_COMPOSER_VERSION

    def compose(self, context: PostmortemComposerContext) -> PostmortemDraft:
        sufficiency = self._sufficiency(context)
        insufficient = sufficiency == "insufficient"
        if insufficient:
            evidence_gaps = self._evidence_gaps(context)
            next_validation_steps = self._validation_steps(context)
        else:
            evidence_gaps = self._challenge_evidence_gaps(context)
            next_validation_steps = self._challenge_validation_steps(context)
        return PostmortemDraft(
            summary=self._summary(context, insufficient),
            lessons_learned=self._lessons(context),
            evidence_sufficiency=sufficiency,
            evidence_gaps=evidence_gaps,
            next_validation_steps=next_validation_steps,
        )

    def _sufficiency(self, context: PostmortemComposerContext) -> str:
        """Require a cited, evidence-backed hypothesis before drafting a causal account."""
        supported_basis = any(not h.assumption for h in context.hypotheses)
        return "sufficient" if supported_basis else "insufficient"

    def _summary(self, context: PostmortemComposerContext, insufficient: bool) -> str:
        artifacts = _count(context.artifact_count, "evidence artifact")
        parts = [f'Incident "{context.incident_title}" was analyzed from {artifacts}.']

        if insufficient:
            parts.append(
                "There is not enough evidence to write a confident postmortem; the "
                "system is withholding a root-cause conclusion rather than asserting "
                "an unsupported one."
            )

        if context.timeline_event_count == 0:
            parts.append("No timeline events were extracted from the available evidence.")
        else:
            events = _count(context.timeline_event_count, "event")
            parts.append(f"The reconstructed timeline contains {events}{_span(context)}.")

        if not context.hypotheses:
            parts.append("The analysis produced no root-cause hypotheses for this evidence.")
        else:
            hyps = _count(len(context.hypotheses), "root-cause hypothesis", "root-cause hypotheses")
            verb = "was" if len(context.hypotheses) == 1 else "were"
            parts.append(f"{hyps} {verb} generated for evidence review.")
            if all(h.assumption for h in context.hypotheses):
                parts.append(
                    "Every hypothesis is currently an assumption pending supporting evidence."
                )

        return " ".join(parts)

    def _evidence_gaps(self, context: PostmortemComposerContext) -> tuple[str, ...]:
        """Name what is missing, from structural signals only."""
        gaps: list[str] = []
        if context.timeline_event_count == 0:
            gaps.append("No time-anchored events could be extracted; the evidence has no timestamps.")
        if not context.hypotheses:
            gaps.append("No root-cause hypothesis could be formed from the available evidence.")
        elif all(h.assumption for h in context.hypotheses):
            gaps.append("Every proposed hypothesis is an unsupported assumption with no cited evidence.")
        present = set(context.present_source_types)
        if present and "logs" not in present:
            gaps.append("No application, gateway, or database logs were provided.")
        if present and "deployment_notes" not in present:
            gaps.append("No deployment or configuration-change history was provided.")
        return tuple(gaps)

    def _validation_steps(self, context: PostmortemComposerContext) -> tuple[str, ...]:
        """Concrete next evidence to collect so the analysis could proceed."""
        present = set(context.present_source_types)
        steps: list[str] = []
        if context.timeline_event_count == 0:
            steps.append("Collect timestamped logs spanning the incident window to anchor a timeline.")
        if present and "logs" not in present:
            steps.append("Attach application, gateway, or database logs from the affected service.")
        if present and "deployment_notes" not in present:
            steps.append("Attach the deploy and configuration-change history around the incident time.")
        steps.append(
            "Confirm the incident's start, detection, and resolution times with corroborating evidence."
        )
        return tuple(steps)

    def _challenge_evidence_gaps(
        self, context: PostmortemComposerContext
    ) -> tuple[str, ...]:
        """Collect open evidence gaps from persisted challenges in rank order."""
        return _dedupe_in_order(
            (gap for h in context.hypotheses for gap in h.challenge_evidence_gaps),
            limit=MAX_POSTMORTEM_EVIDENCE_GAPS,
        )

    def _challenge_validation_steps(
        self, context: PostmortemComposerContext
    ) -> tuple[str, ...]:
        """Falsification Tests proposed for the ranked hypotheses, deduplicated."""
        return _dedupe_in_order(
            (test for h in context.hypotheses for test in h.challenge_falsification_tests),
            limit=MAX_POSTMORTEM_EVIDENCE_GAPS,
        )

    def _lessons(self, context: PostmortemComposerContext) -> tuple[str, ...]:
        # Deduplicate open questions in hypothesis-rank order.
        seen: set[str] = set()
        lessons: list[str] = []
        for hypothesis in context.hypotheses:
            for unknown in hypothesis.unknowns:
                if unknown not in seen:
                    seen.add(unknown)
                    lessons.append(unknown)
        return tuple(lessons)


def _dedupe_in_order(values, *, limit: int | None = None) -> tuple[str, ...]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
            if limit is not None and len(ordered) >= limit:
                break
    return tuple(ordered)


def _span(context: PostmortemComposerContext) -> str:
    earliest, latest = context.earliest_ts_text, context.latest_ts_text
    if not earliest or not latest:
        return ""
    if earliest == latest:
        return f" at {earliest}"
    return f" from {earliest} to {latest}"


def _count(value: int, singular: str, plural: str | None = None) -> str:
    noun = singular if value == 1 else (plural or f"{singular}s")
    return f"{value} {noun}"
