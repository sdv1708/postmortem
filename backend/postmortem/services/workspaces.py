from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import DEFAULT_WORKSPACE_NAME, DEFAULT_WORKSPACE_SLUG
from ..models import Workspace


def ensure_default_workspace(session: Session) -> Workspace:
    """Get or create the shared default workspace for calls without a visitor session."""
    workspace = session.scalar(select(Workspace).where(Workspace.slug == DEFAULT_WORKSPACE_SLUG))
    if workspace is None:
        workspace = Workspace(slug=DEFAULT_WORKSPACE_SLUG, name=DEFAULT_WORKSPACE_NAME)
        session.add(workspace)
        session.flush()
    return workspace


def ensure_workspace_for_session(session: Session, session_id: str | None) -> Workspace:
    """Get or create the visitor's workspace. A blank session ID uses the default workspace."""
    session_id = (session_id or "").strip()
    if not session_id:
        return ensure_default_workspace(session)
    slug = f"sess-{session_id}"[:64]
    workspace = session.scalar(select(Workspace).where(Workspace.slug == slug))
    if workspace is None:
        workspace = Workspace(slug=slug, name=f"Session {session_id[:8]}")
        session.add(workspace)
        session.flush()
    return workspace
