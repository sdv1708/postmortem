from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status

from .config import Settings


@dataclass(frozen=True)
class Principal:
    """Authenticated reviewer identity recorded with human decisions."""

    id: str
    display: str | None = None


class _SettingsHolder:
    settings: Settings | None = None


def configure_auth(settings: Settings) -> None:
    _SettingsHolder.settings = settings


def get_settings() -> Settings:
    if _SettingsHolder.settings is None:
        _SettingsHolder.settings = Settings.from_env()
    return _SettingsHolder.settings


def require_user(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """Require the configured bearer token unless the local development bypass is enabled."""
    if settings.dev_bypass:
        return

    if not settings.api_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="single-user gate not configured: set POSTMORTEM_API_TOKEN",
        )

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    presented = authorization.split(" ", 1)[1].strip()
    if presented != settings.api_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_principal(
    _: None = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> Principal:
    """Return the configured reviewer identity after bearer authentication."""
    return Principal(id=settings.principal_id, display=settings.principal_display)
