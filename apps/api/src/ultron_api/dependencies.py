"""Shared FastAPI application state, RBAC auth dependencies, and dev user bootstrap."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from ultron_api.ws import WebSocketHub
from ultron_common.config import UltronSettings, get_settings
from ultron_common.enums import UserRole
from ultron_common.errors import AuthorizationError
from ultron_common.time_utils import now_utc
from ultron_core import CoreRuntime, OperatingModeStateMachine
from ultron_lab import LabRunner
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_security import (
    SessionClaims,
    SlidingWindowRateLimiter,
    has_role,
    hash_password,
    verify_session_token,
)
from ultron_storage import (
    CachePubSub,
    StorageEngines,
    UserRoleORM,
    UserSessionORM,
    build_cache_pubsub,
    build_storage_engines,
)
from ultron_universe import UniverseRegistry, default_universe


def bootstrap_dev_users(storage: StorageEngines) -> None:
    """Seed local dev RBAC accounts only when the users_roles table is empty."""
    with storage.core_session() as session:
        existing_any = session.query(UserRoleORM.user_id).first()
        if existing_any is not None:
            return
        defaults = [
            ("usr-viewer", "viewer", UserRole.VIEWER, "ultron-viewer-dev"),
            ("usr-researcher", "researcher", UserRole.RESEARCHER, "ultron-researcher-dev"),
            ("usr-operator", "operator", UserRole.OPERATOR, "ultron-operator-dev"),
            ("usr-admin", "admin", UserRole.ADMIN, "ultron-admin-dev"),
        ]
        for uid, uname, role, raw_pw in defaults:
            session.add(
                UserRoleORM(
                    user_id=uid,
                    username=uname,
                    password_hash=hash_password(raw_pw, iterations=100_000),
                    role=role.value,
                    is_active=True,
                )
            )


class AppState:
    """Container holding isolated Core/Lab runtimes, storage, cache, security, and telemetry."""

    def __init__(
        self,
        *,
        settings: UltronSettings | None = None,
        storage: StorageEngines | None = None,
        core: CoreRuntime | None = None,
        lab: LabRunner | None = None,
        lab_use_subprocess: bool = True,
    ) -> None:
        self.local_desktop_access = False
        self.settings = settings or get_settings()
        self.storage = storage or build_storage_engines(self.settings)
        self.storage.create_all_tables()
        if self.settings.ultron_env.lower() in ("development", "dev", "test"):
            bootstrap_dev_users(self.storage)

        self.universe: UniverseRegistry = default_universe()
        self.cache: CachePubSub = build_cache_pubsub(
            backend=self.settings.cache_backend,
            redis_url=self.settings.redis_url,
        )
        self.metrics: MetricsRegistry = DEFAULT_METRICS
        self.audit: AuditLogger = AuditLogger()
        self.ws_hub: WebSocketHub = WebSocketHub()
        self.rate_limiter: SlidingWindowRateLimiter = SlidingWindowRateLimiter(
            max_requests=180, window_seconds=60.0
        )
        self.display_timezone: str = self.settings.display_timezone
        self.lab_use_subprocess: bool = lab_use_subprocess

        self.core: CoreRuntime = core or CoreRuntime(
            settings=self.settings,
            storage=self.storage,
            universe=self.universe,
            audit_logger=self.audit,
            metrics=self.metrics,
        )
        self.lab: LabRunner = lab or LabRunner(
            settings=self.settings,
            storage=self.storage,
            universe=self.universe,
            audit_logger=self.audit,
            metrics=self.metrics,
        )

    @property
    def mode_machine(self) -> OperatingModeStateMachine:
        return self.core.mode_machine


def get_app_state(request: Request) -> AppState:
    state: AppState = request.app.state.ultron
    return state


def _extract_token(request: Request) -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get("ultron_session")
    if cookie_token:
        return cookie_token.strip()
    return None


def _is_local_auth_bypass(state: AppState) -> bool:
    return (
        os.getenv("ULTRON_AUTH_BYPASS", "false").lower() == "true"
        and state.settings.ultron_env.lower() in ("development", "dev", "test")
    )


def get_current_claims(
    request: Request,
    state: Annotated[AppState, Depends(get_app_state)],
) -> SessionClaims:
    if state.local_desktop_access:
        now_ts = int(now_utc().timestamp())
        return SessionClaims(
            sub="usr-admin",
            username="local-desktop",
            role=UserRole.ADMIN,
            jti="local-desktop-access",
            iat=now_ts,
            exp=now_ts + 86400,
        )
    token = _extract_token(request)
    if not token:
        if _is_local_auth_bypass(state):
            now_ts = int(now_utc().timestamp())
            return SessionClaims(
                sub="usr-admin",
                username="admin",
                role=UserRole.ADMIN,
                jti="local-dev-bypass",
                iat=now_ts,
                exp=now_ts + 86400,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = verify_session_token(token, secret_key=state.settings.jwt_secret)
    except AuthorizationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    with state.storage.core_session() as session:
        sess_row = session.get(UserSessionORM, claims.jti)
        if sess_row is None or sess_row.revoked or sess_row.expires_at_utc.replace(
            tzinfo=now_utc().tzinfo
        ) < now_utc():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session is revoked or expired",
            )
        user_row = session.get(UserRoleORM, claims.sub)
        if user_row is None or not user_row.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is inactive",
            )
    return claims


def require_min_role(min_role: UserRole) -> Callable[..., SessionClaims]:
    """Build a FastAPI dependency enforcing minimum RBAC role."""

    def _dependency(
        claims: Annotated[SessionClaims, Depends(get_current_claims)],
    ) -> SessionClaims:
        if not has_role(claims.role, min_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{claims.role.value}' lacks required role '{min_role.value}'",
            )
        return claims

    return _dependency
