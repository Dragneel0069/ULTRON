"""ULTRON security controls: auth, RBAC, rate limiting, CORS, sanitization, integrity."""

from ultron_security.cors import build_cors_config
from ultron_security.integrity import compute_sha256, verify_sha256
from ultron_security.passwords import hash_password, verify_password
from ultron_security.rate_limit import SlidingWindowRateLimiter
from ultron_security.rbac import (
    ROLE_PERMISSIONS,
    ROLE_RANK,
    Permission,
    can_enter_mode,
    can_transition_registry,
    has_permission,
    has_role,
    require_permission,
    require_role,
)
from ultron_security.sanitization import strip_prompt_injection, validate_safe_identifier
from ultron_security.tokens import SessionClaims, create_session_token, verify_session_token

__all__ = [
    "ROLE_PERMISSIONS",
    "ROLE_RANK",
    "Permission",
    "SessionClaims",
    "SlidingWindowRateLimiter",
    "build_cors_config",
    "can_enter_mode",
    "can_transition_registry",
    "compute_sha256",
    "create_session_token",
    "has_permission",
    "has_role",
    "hash_password",
    "require_permission",
    "require_role",
    "strip_prompt_injection",
    "validate_safe_identifier",
    "verify_password",
    "verify_session_token",
    "verify_sha256",
]
