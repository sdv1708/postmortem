"""Runs the Baseline Chain on a Scenario, as the "before" row of a Sweep (ADR 0046)."""

from __future__ import annotations

import re
import time
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from pydantic import Field
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from ..chunking import SourceAwareLineWindowChunker
from ..db import Base, make_session_factory
from ..investigation import FileRecord, ModelCall, Record
from ..investigation.model_client import call_model
from ..investigation.openai_model import OpenAIModel
from ..llm import LLMError, LLMResponse
from ..reasoning import DEFAULT_REASONING_BUDGET
from ..schemas import AnalysisRunCreate, ArtifactCreate, IncidentCreate
from ..services.analysis import AnalysisService, RetrievalBudgetExceededError
from ..services.artifacts import ArtifactService
from ..services.incidents import IncidentService
from .scenario import Scenario
from .scorer import Outcome, Score

MAX_CHUNKS = DEFAULT_REASONING_BUDGET.max_retrieval_chunks_per_role
_SOURCE_TYPE = "logs"
# After this time in one run, an error has no retry. A run can use the token quota of 3 minutes.
_RETRY_LIMIT_S = 3_600


class ChainOptions(Record):
    # None runs the chain as it is, so it rejects evidence above its limit. A number cuts the
    # evidence to the limit of the chain and to these characters, which the model must accept.
    cut_to_chars: int | None = Field(default=None, gt=0)

    @property
    def notes(self) -> tuple[str, ...]:
        """What a reader must know about the scores of this version."""
        fields = (
            "The Baseline Chain has no Onset Time and no Fault Category, so its rows report"
            " component match at rank 1 only. Code finds the component name in the title of the lead"
            " hypothesis, or in its summary if the title names none."
        )
        if self.cut_to_chars is None:
            return (fields,)
        return (
            fields,
            "The cut keeps the latest lines of each container, in equal shares, up to"
            f" {MAX_CHUNKS} chunks (the limit of the chain) and {self.cut_to_chars:,} characters"
            " (so that a prompt fits the model). It does not read the ground truth.",
        )


class ChainStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"


class ChainHypothesis(Record):
    title: str
    summary: str


class ChainRun(FileRecord):
    """One run of the chain, with its lead hypothesis first."""

    status: ChainStatus
    reason: str = ""
    # The equal share of the cut. None if the evidence is complete.
    lines_per_container: int | None
    hypotheses: tuple[ChainHypothesis, ...] = ()
    model_calls: tuple[ModelCall, ...] = ()
    duration_s: float

    @property
    def cost_usd(self) -> Decimal:
        return sum((call.cost_usd for call in self.model_calls), Decimal(0))

    @property
    def steps(self) -> tuple[ModelCall, ...]:
        """The calls that gave a reply."""
        return tuple(call for call in self.model_calls if not call.error_code)


def run_chain(model: OpenAIModel, logs: Sequence[Path], options: ChainOptions) -> ChainRun:
    """Run the chain on the logs in a database in memory, which ends with the run."""
    client = _ChainClient(model)
    evidence = {
        log.name: log.read_text(encoding="utf-8", errors="replace").removesuffix("\n").split("\n")
        for log in logs
    }
    share = None
    if options.cut_to_chars:
        share = _largest_share(evidence, options.cut_to_chars)
        evidence = _latest(evidence, share)
    # One connection for all sessions, because each connection has its own database in memory.
    engine = create_engine("sqlite://", poolclass=StaticPool)
    try:
        Base.metadata.create_all(engine)
        with make_session_factory(engine)() as session:
            status, reason, hypotheses = _analyze(session, client, evidence)
    finally:
        engine.dispose()
    return ChainRun(
        status=status,
        reason=reason,
        hypotheses=hypotheses,
        lines_per_container=share,
        model_calls=tuple(client.calls),
        duration_s=client.elapsed_s(),
    )


def score_run(run: ChainRun, scenario: Scenario) -> Score:
    """Score the lead hypothesis: it must name one component, and it must be the correct one."""
    if run.status is not ChainStatus.SUCCEEDED:
        return Score(outcome=Outcome(run.status), problem=run.reason)
    if not run.hypotheses:
        return Score(outcome=Outcome.EMPTY)
    lead = run.hypotheses[0]
    named = _named(lead.title, scenario.components) or _named(lead.summary, scenario.components)
    if len(named) != 1:
        found = f"{len(named)} components: {', '.join(named)}" if named else "no component"
        return Score(outcome=Outcome.INVALID, problem=f"The lead hypothesis names {found}.")
    return Score(
        outcome=Outcome.ANSWERED,
        component_match_at_1=named[0] == scenario.root_cause_component,
    )


def _named(text: str, components: Sequence[str]) -> list[str]:
    """Return the components that a text names. Capitals and spaces have no effect."""

    def is_named(component: str) -> bool:
        name = r"\s*".join(map(re.escape, component))
        # A hyphen is part of a name: "carts-db" does not name "carts".
        return re.search(rf"(?<![\w-]){name}(?![\w-])", text, re.IGNORECASE) is not None

    return list(filter(is_named, components))


def _latest(evidence: Mapping[str, list[str]], share: int) -> dict[str, list[str]]:
    return {name: lines[-share:] for name, lines in evidence.items()}


def _largest_share(evidence: Mapping[str, list[str]], max_chars: int) -> int:
    """Return the most lines of each log that the chain and the model accept."""
    chunker = SourceAwareLineWindowChunker()

    def is_too_large(share: int) -> bool:
        bodies = {name: "\n".join(lines) for name, lines in _latest(evidence, share).items()}
        if sum(map(len, bodies.values())) > max_chars:
            return True
        chunks = (len(chunker.chunk(_SOURCE_TYPE, *item)) for item in bodies.items())
        return sum(chunks) > MAX_CHUNKS

    shares = range(1, max(map(len, evidence.values())) + 1)
    # If also 1 line of each log is too large, the chain or the model rejects it.
    return bisect_right(shares, False, key=is_too_large) or 1


def _analyze(
    session: Session, client: _ChainClient, evidence: Mapping[str, list[str]]
) -> tuple[ChainStatus, str, tuple[ChainHypothesis, ...]]:
    """Send the evidence through the services of the product. Return the status and its reason."""
    incident = IncidentService(session).create(IncidentCreate(title="Benchmark scenario"))
    artifacts = ArtifactService(session)
    for name, lines in evidence.items():
        # An artifact cannot be empty.
        if body := "\n".join(lines):
            artifacts.create(
                incident.id, ArtifactCreate(source_type=_SOURCE_TYPE, source_name=name, body=body)
            )
    chain = AnalysisService(session, llm_client=client)
    try:
        run = chain.start_run(incident.id, AnalysisRunCreate())
    except RetrievalBudgetExceededError as error:
        return ChainStatus.REJECTED, str(error), ()
    hypotheses = tuple(
        ChainHypothesis(title=each.title, summary=each.summary)
        for each in chain.list_hypotheses(incident.id, run.id)
    )
    return ChainStatus(run.status), run.error or "", hypotheses


class _ChainClient:
    """Gives the chain the client of the Investigator: the same settings, retries, and records."""

    label = "benchmark"

    def __init__(self, model: OpenAIModel) -> None:
        self._model = model
        self._started = time.monotonic()
        self.calls: list[ModelCall] = []

    def elapsed_s(self) -> float:
        return round(time.monotonic() - self._started, 3)

    def complete(
        self, *, system: str, user: str, max_output_tokens: int | None = None
    ) -> LLMResponse:
        turn = call_model(
            lambda: self._model.json_reply(system, user, max_output_tokens),
            lambda: _RETRY_LIMIT_S - self.elapsed_s(),
            time.sleep,
        )
        self.calls += turn.model_calls
        last = turn.model_calls[-1]
        if last.error_code:
            raise LLMError(last.error_message)
        usage = {"prompt_tokens": last.input_tokens, "completion_tokens": last.output_tokens}
        return LLMResponse(text=turn.text, usage=usage)
