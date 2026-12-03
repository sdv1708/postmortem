from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import DEFAULT_WORKSPACE_NAME, DEFAULT_WORKSPACE_SLUG
from ..models import Workspace


def _ensure_workspace(session: Session, slug: str, name: str) -> Workspace:
    """Get or create a workspace by slug safely under concurrent first requests."""
    workspace = session.scalar(select(Workspace).where(Workspace.slug == slug))
    if workspace is not None:
        return workspace

    dialect_name = session.get_bind().dialect.name
    if dialect_name == "postgresql":
        stmt = (
            pg_insert(Workspace)
            .values(slug=slug, name=name)
            .on_conflict_do_nothing(index_elements=[Workspace.slug])
        )
        session.execute(stmt)
    elif dialect_name == "sqlite":
        stmt = (
            sqlite_insert(Workspace)
            .values(slug=slug, name=name)
            .on_conflict_do_nothing(index_elements=[Workspace.slug])
        )
        session.execute(stmt)
    else:
        try:
            with session.begin_nested():
                session.add(Workspace(slug=slug, name=name))
                session.flush()
        except IntegrityError:
            pass

    workspace = session.scalar(select(Workspace).where(Workspace.slug == slug))
    if workspace is None:
        raise RuntimeError(f"workspace {slug!r} could not be created or loaded")
    return workspace


def ensure_default_workspace(session: Session) -> Workspace:
    """Get or create the shared default workspace for calls without a visitor session."""
    return _ensure_workspace(session, DEFAULT_WORKSPACE_SLUG, DEFAULT_WORKSPACE_NAME)


def ensure_workspace_for_session(session: Session, session_id: str | None) -> Workspace:
    """Get or create the visitor's workspace. A blank session ID uses the default workspace."""
    session_id = (session_id or "").strip()
    if not session_id:
        return ensure_default_workspace(session)
    slug = f"sess-{session_id}"[:64]
    return _ensure_workspace(session, slug, f"Session {session_id[:8]}")
