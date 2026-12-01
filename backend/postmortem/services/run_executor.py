from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Callable, Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..logging import log_event
from ..models import AnalysisRun, RunStageEvent
from ..pipeline import RUN_STAGES
from ..reasoning import CausalAnalysisError


logger = logging.getLogger("postmortem.pipeline")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class StageFailedError(RuntimeError):
    """A stage failed. Controlled causal failures also identify the failed substep and code."""

    def __init__(
        self,
        stage: str,
        error: str,
        *,
        failure_code: str | None = None,
        failed_substep: str | None = None,
    ) -> None:
        self.stage = stage
        self.error = error
        self.failure_code = failure_code
        self.failed_substep = failed_substep
        super().__init__(f"stage '{stage}' failed: {error}")


class StageRecorder:
    """Persist ordered stage attempts. Background runs commit each transition so HTTP
    clients can poll progress.
    """

    def __init__(
        self, session: Session, run: AnalysisRun, *, commit_on_change: bool = False
    ) -> None:
        self._session = session
        self._run = run
        self._commit_on_change = commit_on_change
        existing = session.scalar(
            select(func.count())
            .select_from(RunStageEvent)
            .where(RunStageEvent.run_id == run.id)
        )
        self._sequence = int(existing or 0)

    def begin(self, stage: str, attempt: int) -> RunStageEvent:
        self._sequence += 1
        log_event(
            logger,
            logging.INFO,
            "pipeline_stage_started",
            run_id=self._run.id,
            incident_id=self._run.incident_id,
            stage=stage,
            attempt=attempt,
            sequence=self._sequence,
        )
        event = RunStageEvent(
            run_id=self._run.id,
            sequence=self._sequence,
            stage=stage,
            status="running",
            attempt=attempt,
            started_at=_utcnow(),
            warning_codes=[],
        )
        self._session.add(event)
        self._persist()
        return event

    def succeed(
        self,
        event: RunStageEvent,
        warning_codes: list[str] | None = None,
        usage: dict | None = None,
    ) -> None:
        event.status = "succeeded"
        event.completed_at = _utcnow()
        event.duration_ms = _elapsed_ms(event.started_at, event.completed_at)
        event.warning_codes = warning_codes or []
        event.usage = usage
        self._persist()
        log_event(
            logger,
            logging.INFO,
            "pipeline_stage_succeeded",
            run_id=self._run.id,
            incident_id=self._run.incident_id,
            stage=event.stage,
            attempt=event.attempt,
            duration_ms=event.duration_ms,
            warning_codes=",".join(event.warning_codes) if event.warning_codes else None,
            usage_keys=",".join(sorted(usage.keys())) if usage else None,
        )

    def fail(self, event: RunStageEvent, error: str) -> None:
        event.status = "failed"
        event.completed_at = _utcnow()
        event.duration_ms = _elapsed_ms(event.started_at, event.completed_at)
        event.error = error
        self._persist()
        log_event(
            logger,
            logging.WARNING,
            "pipeline_stage_failed",
            run_id=self._run.id,
            incident_id=self._run.incident_id,
            stage=event.stage,
            attempt=event.attempt,
            duration_ms=event.duration_ms,
            error=error,
        )

    def _persist(self) -> None:
        self._session.flush()
        if self._commit_on_change:
            self._session.commit()


def _elapsed_ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds() * 1000))


# Runners may return warning codes and usage. An exception signals a failed attempt.
StageRunner = Callable[[str, int, AnalysisRun], dict | None]


def _normalize_outcome(result: object) -> dict:
    """Treat a missing outcome as empty and reject malformed results inside the stage
    retry path.
    """
    if result is None:
        return {}
    if not isinstance(result, dict):
        raise TypeError(f"stage runner returned {type(result).__name__}, expected dict or None")
    return result


def _noop_stage_runner(stage: str, attempt: int, run: AnalysisRun) -> dict | None:
    """No-op used when the executor has no stage runner."""
    return None


class RunExecutor(Protocol):
    """Execute a run and record each stage attempt."""

    def execute(self, run: AnalysisRun, recorder: StageRecorder) -> None: ...


class StagedRunExecutor:
    """Execute stages in order with at most one retry each. Controlled causal failures
    have already used their own recovery path.
    """

    def __init__(self, stage_runner: StageRunner | None = None) -> None:
        self._stage_runner = stage_runner or _noop_stage_runner

    def execute(self, run: AnalysisRun, recorder: StageRecorder) -> None:
        for stage in RUN_STAGES:
            self._run_stage(stage, run, recorder)

    def _run_stage(self, stage: str, run: AnalysisRun, recorder: StageRecorder) -> None:
        last_error = "unknown error"
        for attempt in (1, 2):
            event = recorder.begin(stage, attempt)
            try:
                result = self._stage_runner(stage, attempt, run)
                outcome = _normalize_outcome(result)
            except CausalAnalysisError as exc:
                # A controlled causal failure is terminal. Replaying the stage would repeat
                # successful roles and spend their budgets again.
                last_error = str(exc)
                recorder.fail(event, last_error)
                log_event(
                    logger,
                    logging.ERROR,
                    "pipeline_stage_causal_failure",
                    run_id=run.id,
                    incident_id=run.incident_id,
                    stage=stage,
                    failure_code=exc.code,
                    failed_substep=exc.substep,
                    gate_code=exc.gate_code,
                )
                raise StageFailedError(
                    stage,
                    last_error,
                    failure_code=exc.code,
                    failed_substep=exc.substep,
                ) from exc
            except Exception as exc:
                last_error = str(exc) or exc.__class__.__name__
                recorder.fail(event, last_error)
                continue
            recorder.succeed(
                event,
                warning_codes=outcome.get("warning_codes"),
                usage=outcome.get("usage"),
            )
            return
        log_event(
            logger,
            logging.ERROR,
            "pipeline_stage_exhausted",
            run_id=run.id,
            incident_id=run.incident_id,
            stage=stage,
            error=last_error,
        )
        raise StageFailedError(stage, last_error)


class PlaceholderRunExecutor:
    """Test executor that completes a run without recording stages."""

    def execute(self, run: AnalysisRun, recorder: StageRecorder) -> None:
        return None
