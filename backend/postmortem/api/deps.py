from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Incident
from ..services.workspaces import ensure_workspace_for_session


# The frontend proxy derives this header from the visitor's session cookie.
SESSION_HEADER = "X-Postmortem-Session"


def get_db(request: Request) -> Iterator[Session]:
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_workspace_id(
    x_postmortem_session: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> str:
    """Resolve the visitor's workspace in the same database session as the route."""
    return ensure_workspace_for_session(db, x_postmortem_session).id


def require_owned_incident(
    incident_id: str,
    db: Session = Depends(get_db),
    workspace_id: str = Depends(get_workspace_id),
) -> None:
    """Return 404 for both missing incidents and incidents in another workspace."""
    owner = db.scalar(select(Incident.workspace_id).where(Incident.id == incident_id))
    if owner != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="incident not found")
