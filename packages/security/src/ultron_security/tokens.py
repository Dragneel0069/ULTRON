"""JWT session token creation and verification using PyJWT."""

from datetime import timedelta
from uuid import uuid4

import jwt
from pydantic import BaseModel

from ultron_common.enums import UserRole
from ultron_common.errors import AuthorizationError
from ultron_common.time_utils import now_utc


class SessionClaims(BaseModel):
    sub: str
    username: str
    role: UserRole
    jti: str
    iat: int
    exp: int


def create_session_token(
    *,
    user_id: str,
    username: str,
    role: UserRole,
    secret_key: str,
    ttl_minutes: int = 480,
    jti: str | None = None,
) -> tuple[str, SessionClaims]:
    """Mint a signed HS256 JWT session token."""
    if len(secret_key) < 16:
        raise ValueError("JWT signing secret must be at least 16 characters")
    issued = now_utc()
    expires = issued + timedelta(minutes=ttl_minutes)
    token_id = jti or str(uuid4())
    iat_ts = int(issued.timestamp())
    exp_ts = int(expires.timestamp())
    payload = {
        "sub": user_id,
        "username": username,
        "role": role.value,
        "jti": token_id,
        "iat": iat_ts,
        "exp": exp_ts,
    }
    encoded = jwt.encode(payload, secret_key, algorithm="HS256")
    claims = SessionClaims(
        sub=user_id,
        username=username,
        role=role,
        jti=token_id,
        iat=iat_ts,
        exp=exp_ts,
    )
    return encoded, claims


def verify_session_token(token: str, *, secret_key: str) -> SessionClaims:
    """Decode and verify a signed HS256 JWT session token."""
    if not token:
        raise AuthorizationError("Missing authentication token")
    try:
        decoded = jwt.decode(token, secret_key, algorithms=["HS256"])
        return SessionClaims(
            sub=str(decoded["sub"]),
            username=str(decoded["username"]),
            role=UserRole(decoded["role"]),
            jti=str(decoded["jti"]),
            iat=int(decoded["iat"]),
            exp=int(decoded["exp"]),
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthorizationError("Session token has expired") from exc
    except (jwt.InvalidTokenError, KeyError, ValueError) as exc:
        raise AuthorizationError("Invalid session token") from exc
