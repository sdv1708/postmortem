"""Read-only endpoints for recorded Investigations. One Trajectory file holds one Investigation."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..auth import require_user
from ..investigation import Failed, Hypothesis, Inconclusive, Trajectory
from ..schemas import InvestigationList, InvestigationRead, InvestigationSummary

_STATUSES = {Hypothesis: "concluded", Inconclusive: "inconclusive", Failed: "failed"}

router = APIRouter(
    prefix="/api/investigations", tags=["investigations"], dependencies=[Depends(require_user)]
)


def _files(request: Request) -> dict[str, Path]:
    # The lookup never puts an id in a path, so an id cannot name a file outside the folder.
    return {path.stem: path for path in request.app.state.settings.trajectory_dir.glob("*.json")}


def _summary(path: Path, trajectory: Trajectory) -> dict[str, Any]:
    return {
        "id": path.stem,
        "saved_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc),
        "status": _STATUSES[type(trajectory.result)],
        "result": trajectory.result,
        "step_count": len(trajectory.steps),
        "tool_call_count": trajectory.tool_call_count,
        "duration_s": trajectory.duration_s,
    }


@router.get("", response_model=InvestigationList)
def list_investigations(files: dict[str, Path] = Depends(_files)) -> InvestigationList:
    """Return the recorded Investigations, newest first, and the names of unreadable files."""
    investigations, unreadable = [], []
    for path in files.values():
        try:
            summary = InvestigationSummary(**_summary(path, Trajectory.load(path)))
            investigations.append(summary)
        except (OSError, ValueError):
            unreadable.append(path.name)
    investigations.sort(key=lambda item: item.saved_at, reverse=True)
    return InvestigationList(investigations=investigations, unreadable=sorted(unreadable))


@router.get("/{investigation_id}", response_model=InvestigationRead)
def get_investigation(
    investigation_id: str, files: dict[str, Path] = Depends(_files)
) -> InvestigationRead:
    path = files.get(investigation_id)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "investigation not found")
    try:
        trajectory = Trajectory.load(path)
        summary = _summary(path, trajectory)
    except (OSError, ValueError):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"{path.name} is not a valid Trajectory file"
        ) from None
    return InvestigationRead(
        **summary,
        limits=trajectory.limits,
        steps=trajectory.steps,
        findings=trajectory.findings,
    )
