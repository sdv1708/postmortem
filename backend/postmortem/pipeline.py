from __future__ import annotations

from typing import Final

# Stages 1–3 may introduce factual claims. Later stages can only verify, compose or
# annotate them. The executor, API and evaluation harness share this order.
RUN_STAGES: Final[tuple[str, ...]] = (
    "normalizing_evidence",
    "extracting_incident_facts",
    "analyzing_causal_hypotheses",
    "verifying_citations",
    "drafting_postmortem",
    "flagging_unsupported_claims",
)
