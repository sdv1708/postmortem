from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AnalysisRun, Artifact, EvidenceChunk, TimelineEvent


RETRIEVAL_STRATEGY_VERSION: Final[str] = "deterministic-chunk-artifact-1"


@dataclass(frozen=True)
class RetrievedChunk:
    """A retrieved chunk's source address, without the underlying evidence text."""

    chunk_id: str
    artifact_id: str
    sequence: int
    line_start: int
    line_end: int


@dataclass(frozen=True)
class RetrievalResult:
    """Artifacts offered to the model and the ordered chunk references examined during
    selection.
    """

    artifacts: tuple[Artifact, ...]
    chunks: tuple[RetrievedChunk, ...] = ()
    query: str = ""


class RetrievalStrategy(Protocol):
    """Select evidence for causal analysis from the run's persisted artifacts and chunks."""

    @property
    def version(self) -> str: ...

    def select_for_rca(
        self,
        *,
        session: Session,
        run: AnalysisRun,
        artifacts: Sequence[Artifact],
        timeline_events: Sequence[TimelineEvent],
    ) -> RetrievalResult: ...


class DeterministicChunkArtifactRetrievalStrategy:
    """Select artifacts in chunk order. Legacy runs without chunks fall back to the
    original artifacts.
    """

    version: Final[str] = RETRIEVAL_STRATEGY_VERSION

    def select_for_rca(
        self,
        *,
        session: Session,
        run: AnalysisRun,
        artifacts: Sequence[Artifact],
        timeline_events: Sequence[TimelineEvent],
    ) -> RetrievalResult:
        by_id = {artifact.id: artifact for artifact in artifacts}
        ordered_ids: list[str] = []
        retrieved: list[RetrievedChunk] = []
        for chunk in session.scalars(
            select(EvidenceChunk)
            .where(EvidenceChunk.run_id == run.id)
            .order_by(EvidenceChunk.sequence.asc())
        ):
            if chunk.artifact_id not in by_id:
                continue
            retrieved.append(
                RetrievedChunk(
                    chunk_id=chunk.id,
                    artifact_id=chunk.artifact_id,
                    sequence=chunk.sequence,
                    line_start=chunk.line_start,
                    line_end=chunk.line_end,
                )
            )
            if chunk.artifact_id not in ordered_ids:
                ordered_ids.append(chunk.artifact_id)
        selected = tuple(by_id[artifact_id] for artifact_id in ordered_ids)
        query = (
            f"RCA candidate selection over {len(retrieved)} run chunks "
            f"across {len(ordered_ids) or len(artifacts)} artifacts"
        )
        return RetrievalResult(
            artifacts=selected or tuple(artifacts),
            chunks=tuple(retrieved),
            query=query,
        )
