"""Authentication and session management routes (/api/v1/auth)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, get_current_claims
from ultron_common.enums import UserRole
from ultron_common.time_utils import now_utc
from ultron_security import (
    ROLE_PERMISSIONS,
    SessionClaims,
    create_session_token,
    verify_password,
)
from ultron_storage import UserRoleORM, UserSessionORM

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@router.post("/login")
def login(
    payload: LoginRequest,
    response: Response,
    state: Annotated[AppState, Depends(get_app_state)],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        user = (
            session.query(UserRoleORM)
            .filter(UserRoleORM.username == payload.username.strip())
            .first()
        )
        if user is None or not user.is_active or not verify_password(
            payload.password, user.password_hash
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password",
            )
        role = UserRole(user.role)
        token, claims = create_session_token(
            user_id=user.user_id,
            username=user.username,
            role=role,
            secret_key=state.settings.jwt_secret,
            ttl_minutes=state.settings.jwt_ttl_minutes,
        )
        issued_dt = datetime.fromtimestamp(claims.iat, tz=UTC)
        expires_dt = datetime.fromtimestamp(claims.exp, tz=UTC)
        session.add(
            UserSessionORM(
                jti=claims.jti,
                user_id=user.user_id,
                issued_at_utc=issued_dt,
                expires_at_utc=expires_dt,
                revoked=False,
            )
        )

    state.audit.record(
        actor=payload.username,
        role=role.value,
        action="AUTH_LOGIN",
        resource="auth:session",
        outcome="OK",
    )
    response.set_cookie(
        key="ultron_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=state.settings.jwt_ttl_minutes * 60,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at_utc": expires_dt.isoformat(),
        "user": {
            "user_id": claims.sub,
            "username": claims.username,
            "role": role.value,
            "permissions": sorted(p.value for p in ROLE_PERMISSIONS[role]),
        },
    }


@router.post("/logout")
def logout(
    response: Response,
    claims: Annotated[SessionClaims, Depends(get_current_claims)],
    state: Annotated[AppState, Depends(get_app_state)],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        row = session.get(UserSessionORM, claims.jti)
        if row is not None:
            row.revoked = True
    response.delete_cookie("ultron_session")
    state.audit.record(
        actor=claims.username,
        role=claims.role.value,
        action="AUTH_LOGOUT",
        resource=f"session:{claims.jti}",
        outcome="OK",
    )
    return {"status": "logged_out", "jti": claims.jti, "ts_utc": now_utc().isoformat()}


@router.get("/me")
def get_me(
    claims: Annotated[SessionClaims, Depends(get_current_claims)],
) -> dict[str, Any]:
    return {
        "user_id": claims.sub,
        "username": claims.username,
        "role": claims.role.value,
        "jti": claims.jti,
        "permissions": sorted(p.value for p in ROLE_PERMISSIONS[claims.role]),
    }


@router.get("/sessions")
def list_sessions(
    claims: Annotated[SessionClaims, Depends(get_current_claims)],
    state: Annotated[AppState, Depends(get_app_state)],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        q = session.query(UserSessionORM)
        if claims.role != UserRole.ADMIN:
            q = q.filter(UserSessionORM.user_id == claims.sub)
        rows = q.order_by(UserSessionORM.issued_at_utc.desc()).limit(50).all()
        items = [
            {
                "jti": r.jti,
                "user_id": r.user_id,
                "issued_at_utc": r.issued_at_utc.isoformat(),
                "expires_at_utc": r.expires_at_utc.isoformat(),
                "revoked": r.revoked,
            }
            for r in rows
        ]
    return {"sessions": items, "count": len(items)}
