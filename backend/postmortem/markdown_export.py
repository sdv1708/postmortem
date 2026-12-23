from __future__ import annotations

from enum import Enum

from .schemas import (
    CausalFactorRead,
    EvidenceRefRead,
    HypothesisRead,
    ImpactClaimRead,
    PostmortemRead,
    RootCauseConclusionRead,
    TimelineEventRead,
)


class ExportMode(str, Enum):
    """How a Markdown export treats unsupported and assumption claims."""

    CLEAN = "clean"
    AUDIT = "audit"


# Clean exports include supported and partially supported claims. Other claims appear
# only in audit findings.
_AUTHORITATIVE_SUPPORT = frozenset({"supported", "partial"})

# Keep the provisional label visible in both export modes.
DRAFT_NOT_FINALIZED = "Draft: Root cause not finalized"


def render_markdown(postmortem: PostmortemRead, mode: ExportMode) -> str:
    """Render a stored postmortem in clean or audit mode."""
    authoritative = [h for h in postmortem.hypotheses if _is_authoritative(h.support_status)]
    review_findings = [h for h in postmortem.hypotheses if not _is_authoritative(h.support_status)]

    insufficient = postmortem.evidence_sufficiency == "insufficient"
    provisional = postmortem.conclusion_status == "provisional"
    # Disputing a finalized conclusion reopens review.
    disputed = postmortem.conclusion_status == "disputed"
    # A superseded run points to its successor.
    superseded = postmortem.conclusion_status == "superseded"
    # Both disputed and superseded conclusions are non-authoritative: a clean export
    # withholds the causal account so neither reads as current fact (see
    # `_conclusion_section`, which handles each case).

    title = f"# Postmortem — {postmortem.incident_title}"
    if provisional:
        # Stamp the provisional status into the heading itself so it survives
        # copy/paste of a fragment, not just the metadata block.
        title = f"{title} [{DRAFT_NOT_FINALIZED}]"
    lines: list[str] = [title, ""]
    if provisional:
        lines.append(
            f"> **{DRAFT_NOT_FINALIZED}.** This is an automated provisional "
            "postmortem. It presents hypotheses and uncertainty for review; no "
            "root cause has been established. Only a human reviewer finalizes a "
            "Root Cause Conclusion."
        )
        lines.append("")
    if disputed:
        # Prominent, audit-safe: the conclusion is preserved but not authoritative.
        lines.append(
            "> **Disputed conclusion.** A reviewer has raised an open discrepancy "
            "against the finalized Root Cause Conclusion. It is no longer "
            "authoritative and the incident has returned to unresolved review. The "
            "conclusion and the discrepancies are retained for audit below."
        )
        lines.append("")
    if superseded:
        # A successor can itself be disputed. Only an undisputed successor represents
        # the current conclusion.
        successor = postmortem.conclusion.superseded_by if postmortem.conclusion else None
        if successor is None:
            where = ""
        elif successor.disputed:
            where = (
                " The replacement conclusion is itself disputed, so the incident has no "
                "authoritative conclusion and is under unresolved review."
            )
        else:
            where = (
                f" The authoritative conclusion was finalized in analysis run "
                f"`{successor.run_id}`."
            )
        lines.append(
            "> **Superseded conclusion.** This finalized Root Cause Conclusion has "
            f"been replaced by a newer Superseding Conclusion.{where} The superseded "
            "conclusion is retained for audit below but is no longer authoritative."
        )
        lines.append("")
    lines.append(f"- **Severity:** {postmortem.incident_severity or '—'}")
    lines.append(f"- **Export mode:** {mode.value}")
    lines.append(f"- **Status:** {postmortem.conclusion_status}")
    lines.append(f"- **Evidence sufficiency:** {postmortem.evidence_sufficiency}")
    if insufficient:
        lines.append(
            "- **Refusal:** The evidence is insufficient for a confident postmortem. "
            "No root cause is asserted; see what is missing below."
        )
    if mode is ExportMode.AUDIT:
        lines.append(
            "- **Note:** Audit export — includes unsupported claims and assumptions "
            "flagged for review. These are not verified incident facts."
        )
    lines.append("")

    _section(lines, "Summary", [postmortem.summary] if postmortem.summary else [])

    if insufficient:
        _section(
            lines,
            "What's missing",
            [f"- {gap}" for gap in postmortem.evidence_gaps] or ["_No specific gaps recorded._"],
        )
        _section(
            lines,
            "Suggested next evidence",
            [f"- {step}" for step in postmortem.next_validation_steps]
            or ["_No next steps recorded._"],
        )

    lines.append("## Timeline")
    lines.append("")
    if postmortem.timeline:
        lines.extend(_timeline_line(event) for event in postmortem.timeline)
    else:
        lines.append("_No timeline events were extracted from the evidence._")
    lines.append("")

    _impact_section(lines, postmortem.impact_claims, mode)
    if postmortem.conclusion is not None:
        _conclusion_section(
            lines,
            postmortem.conclusion,
            mode,
            disputed=disputed,
            superseded=superseded,
        )
    _hypotheses_section(lines, authoritative, mode)
    if mode is ExportMode.AUDIT and review_findings:
        _review_findings_section(lines, review_findings)
    _remediation_section(lines, postmortem.hypotheses, mode)

    lines.append("## Open questions")
    lines.append("")
    if postmortem.lessons_learned:
        lines.extend(f"- {lesson}" for lesson in postmortem.lessons_learned)
    else:
        lines.append("_No open questions were recorded._")
    lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _is_authoritative(support_status: str) -> bool:
    return support_status in _AUTHORITATIVE_SUPPORT


def _section(lines: list[str], heading: str, body: list[str]) -> None:
    lines.append(f"## {heading}")
    lines.append("")
    lines.extend(body)
    lines.append("")


def _timeline_line(event: TimelineEventRead) -> str:
    when = (
        event.normalized_ts.isoformat().replace("+00:00", "Z")
        if event.normalized_ts is not None
        else (event.original_ts_text or "—")
    )
    inferred = " _(inferred)_" if event.uncertain else ""
    refs = _refs(event.evidence_refs)
    suffix = f" ({refs})" if refs else ""
    return f"- `{when}`{inferred} — {event.description}{suffix}"


def _impact_section(
    lines: list[str],
    impact_claims: list[ImpactClaimRead],
    mode: ExportMode,
) -> None:
    """Render run-level Impact Claims once."""
    lines.append("## Impact analysis")
    lines.append("")
    rendered = [
        _impact_line(claim, mode)
        for claim in impact_claims
        if mode is ExportMode.AUDIT or _is_authoritative(claim.support_status)
    ]
    if rendered:
        lines.extend(rendered)
    elif mode is ExportMode.CLEAN:
        lines.append("_No evidence-backed impact claims were recorded._")
    else:
        lines.append("_No impact claims were recorded._")
    lines.append("")


def _impact_line(claim: ImpactClaimRead, mode: ExportMode) -> str:
    refs = _refs(claim.evidence_refs)
    suffix = f" ({refs})" if refs else ""
    annotation = _support_annotation(claim.support_status) if mode is ExportMode.AUDIT else ""
    return f"- {claim.description}{annotation}{suffix}"


def _conclusion_section(
    lines: list[str],
    conclusion: RootCauseConclusionRead,
    mode: ExportMode,
    *,
    disputed: bool,
    superseded: bool = False,
) -> None:
    """Render the human conclusion according to its review and supersession state."""
    lines.append("## Root Cause Conclusion")
    lines.append("")
    if disputed and mode is ExportMode.CLEAN:
        lines.append(
            "_This conclusion has an open discrepancy and has returned to unresolved "
            "review, so it is withheld from this clean export. See the audit export "
            "for the disputed conclusion and the recorded discrepancies._"
        )
        lines.append("")
        return
    if superseded and mode is ExportMode.CLEAN:
        lines.append(
            "_This conclusion has been superseded by a newer conclusion, so it is "
            "withheld from this clean export. See the audit export for the superseded "
            "conclusion and the superseding chain._"
        )
        lines.append("")
        return
    who = conclusion.finalized_by_display or conclusion.finalized_by
    when = conclusion.finalized_at.isoformat().replace("+00:00", "Z")
    finalized_note = (
        f"_Finalized by {who} on {when}. This is the human reviewer's conclusion, "
        "not an automated ranking; the hypotheses below are the advisory candidates "
        "it was drawn from._"
    )
    if disputed:
        finalized_note = (
            f"_Disputed — retained for audit, not authoritative. {finalized_note[1:]}"
        )
    elif superseded:
        finalized_note = (
            f"_Superseded — retained for audit, not authoritative. {finalized_note[1:]}"
        )
    lines.append(finalized_note)
    lines.append("")
    if conclusion.supersedes is not None:
        lines.append(
            f"_Supersedes an earlier disputed conclusion finalized in analysis run "
            f"`{conclusion.supersedes.run_id}`._"
        )
        lines.append("")
    lines.append(conclusion.summary)
    lines.append("")
    lines.append("**Failure mechanism:**")
    _emit_causal_factor(lines, conclusion.failure_mechanism)
    if conclusion.triggers:
        lines.append("")
        lines.append("**Triggers:**")
        for factor in conclusion.triggers:
            _emit_causal_factor(lines, factor)
    if conclusion.amplifying_conditions:
        lines.append("")
        lines.append("**Amplifying conditions:**")
        for factor in conclusion.amplifying_conditions:
            _emit_causal_factor(lines, factor)
    if conclusion.human_assumptions:
        # Render reviewer assumptions separately from evidence-backed factors.
        lines.append("")
        lines.append("**Human assumptions (not evidence-backed):**")
        lines.extend(
            f"- {assumption.statement}" for assumption in conclusion.human_assumptions
        )
    if conclusion.discrepancies:
        # Audit-only: preserve the recorded disagreement alongside the conclusion.
        lines.append("")
        lines.append("**Recorded discrepancies:**")
        for discrepancy in conclusion.discrepancies:
            raised_by = discrepancy.raised_by_display or discrepancy.raised_by
            raised_at = discrepancy.created_at.isoformat().replace("+00:00", "Z")
            lines.append(
                f"- {discrepancy.explanation} _(raised by {raised_by} on {raised_at})_"
            )
    # Audit history lists predecessors oldest first and links to the successor, if
    # present.
    if mode is ExportMode.AUDIT and (conclusion.history or conclusion.superseded_by):
        lines.append("")
        lines.append("**Superseding chain:**")
        for predecessor in conclusion.history:
            lines.append(f"- {_chain_line('Earlier conclusion', predecessor)}")
        if conclusion.superseded_by is not None:
            lines.append(
                f"- {_chain_line('Superseded by', conclusion.superseded_by)}"
            )
    lines.append("")


def _chain_line(label: str, link) -> str:
    """One line summarizing another conclusion in a supersession chain."""
    who = link.finalized_by_display or link.finalized_by
    when = link.finalized_at.isoformat().replace("+00:00", "Z")
    state = " _(disputed)_" if link.disputed else ""
    return f"{label}{state}: {link.summary} _(finalized by {who} on {when}, run `{link.run_id}`)_"


def _emit_causal_factor(lines: list[str], factor: CausalFactorRead) -> None:
    """Render a Causal Factor bullet, preserving its qualifications."""
    challenge = factor.challenge
    is_critical = challenge is not None and challenge.severity == "critical"
    refs = _refs(factor.supporting_evidence)
    suffix = f" ({refs})" if refs else ""
    label = " _(critically challenged)_" if is_critical else ""
    lines.append(f"- {factor.title}{label}{suffix}")
    if factor.partial_support_acknowledgment:
        lines.append(
            f"  - _Partial support — {factor.partial_support_acknowledgment}_"
        )
    if is_critical:
        # Preserve the challenge alongside the reviewer's override.
        lines.append(f"  - _Critical challenge: {challenge.challenged_claim}_")
        for counterclaim in challenge.counterclaims:
            crefs = _refs(counterclaim.evidence_refs)
            csuffix = f" ({crefs})" if crefs else ""
            lines.append(f"    - Counterclaim: {counterclaim.statement}{csuffix}")
        for gap in challenge.evidence_gaps:
            lines.append(f"    - Evidence gap: {gap}")
        for test in challenge.falsification_tests:
            lines.append(f"    - Falsification test: {test}")
    if factor.critical_challenge_override:
        lines.append(
            "  - _Included with override (not definitive): "
            f"{factor.critical_challenge_override}_"
        )


def _hypotheses_section(
    lines: list[str], authoritative: list[HypothesisRead], mode: ExportMode
) -> None:
    lines.append("## Root cause hypotheses")
    lines.append("")
    if not authoritative:
        lines.append("_No evidence-backed root-cause hypotheses were recorded._")
        lines.append("")
        return
    for hypothesis in authoritative:
        _hypothesis_body(lines, hypothesis, mode, heading_prefix=f"{_rank_label(hypothesis)}. ")


def _review_findings_section(lines: list[str], findings: list[HypothesisRead]) -> None:
    lines.append("## Review findings (unsupported & assumptions)")
    lines.append("")
    lines.append(
        "_The cited evidence does not support these claims; they are retained for "
        "audit but are not part of the verified narrative._"
    )
    lines.append("")
    for hypothesis in findings:
        _hypothesis_body(
            lines, hypothesis, ExportMode.AUDIT, heading_prefix=f"{_rank_label(hypothesis)}. "
        )


def _hypothesis_body(
    lines: list[str], hypothesis: HypothesisRead, mode: ExportMode, *, heading_prefix: str
) -> None:
    annotation = _support_annotation(hypothesis.support_status) if mode is ExportMode.AUDIT else ""
    label = " _(assumption)_" if hypothesis.assumption and mode is ExportMode.AUDIT else ""
    # A critical challenge stays visible even when the hypothesis ranks first.
    leading = (
        " _(Leading but critically challenged)_"
        if hypothesis.leading_but_critically_challenged
        else ""
    )
    lines.append(f"### {heading_prefix}{hypothesis.title}{annotation}{label}{leading}")
    lines.append("")
    lines.append(hypothesis.summary)
    lines.append("")
    if mode is ExportMode.AUDIT and hypothesis.support_rationale and not _is_authoritative(
        hypothesis.support_status
    ):
        lines.append(f"> {hypothesis.support_rationale}")
        lines.append("")
    supporting = _refs(hypothesis.supporting_evidence)
    lines.append(f"**Supporting evidence:** {supporting or 'none cited'}")
    contradicting = _refs(hypothesis.contradicting_evidence)
    if contradicting:
        lines.append(f"**Contradicting evidence:** {contradicting}")
    lines.append("")


_REMEDIATION_STATE_LABELS = {
    "accepted": "Accepted",
    "deferred": "Deferred",
    "proposed": "Proposed (pending review)",
    "rejected": "Rejected",
}


def _remediation_section(
    lines: list[str], hypotheses: list[HypothesisRead], mode: ExportMode
) -> None:
    """Group proposals by review state and include their decision details in audit mode."""
    lines.append("## Remediation")
    lines.append("")
    proposals = [item for hypothesis in hypotheses for item in hypothesis.action_items]

    if not proposals:
        lines.append("_No remediation items were recorded._")
        lines.append("")
        return

    if mode is ExportMode.CLEAN:
        accepted = [p for p in proposals if p.review_status == "accepted"]
        if accepted:
            lines.extend(_remediation_line(item, mode) for item in accepted)
        else:
            lines.append("_No accepted remediation. Generated proposals await review._")
        pending = sum(1 for p in proposals if p.review_status in ("proposed", "deferred"))
        if pending:
            lines.append("")
            lines.append(
                f"_{pending} generated proposal(s) are still pending review and are "
                "not yet committed work._"
            )
        lines.append("")
        return

    # Audit export: every proposal grouped by state with link and rationale.
    by_state = {state: [p for p in proposals if p.review_status == state] for state in _REMEDIATION_STATE_LABELS}
    for state, label in _REMEDIATION_STATE_LABELS.items():
        items = by_state[state]
        if not items:
            continue
        lines.append(f"**{label}:**")
        lines.extend(_remediation_line(item, mode) for item in items)
        lines.append("")


def _remediation_line(item, mode: ExportMode) -> str:
    refs = _refs(item.evidence_refs)
    parts = [f"- {item.description}"]
    if refs:
        parts.append(f" ({refs})")
    if item.link is not None:
        parts.append(f" — _{item.link.label}_")
    if mode is ExportMode.AUDIT and item.decision_rationale:
        parts.append(f" — {item.decision_rationale}")
    return "".join(parts)


def _rank_label(hypothesis: HypothesisRead) -> str:
    """Display number for a hypothesis heading."""
    return str(hypothesis.advisory_rank if hypothesis.advisory_rank is not None else hypothesis.rank)


def _support_annotation(support_status: str) -> str:
    if support_status == "unevaluated":
        return ""
    return f" _(support: {support_status})_"


def _refs(refs: list[EvidenceRefRead]) -> str:
    return ", ".join(_ref(ref) for ref in refs)


def _ref(ref: EvidenceRefRead) -> str:
    span = (
        f"{ref.line_start}"
        if ref.line_end == ref.line_start
        else f"{ref.line_start}-{ref.line_end}"
    )
    return f"{ref.source_name}:{span}"
