"""Restricted CORS configuration builder."""

from typing import Any


def build_cors_config(allowed_origins: list[str] | None = None) -> dict[str, Any]:
    """Return strict FastAPI CORSMiddleware kwargs with wildcard disallowed when credentials enabled."""
    origins = [
        o.strip()
        for o in (allowed_origins or ["http://localhost:5173", "http://localhost:5174"])
        if o.strip() and o.strip() != "*"
    ]
    if not origins:
        origins = ["http://localhost:5173", "http://localhost:5174"]
    return {
        "allow_origins": origins,
        "allow_credentials": True,
        "allow_methods": ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        "allow_headers": ["Authorization", "Content-Type", "X-Request-ID"],
        "max_age": 600,
    }
