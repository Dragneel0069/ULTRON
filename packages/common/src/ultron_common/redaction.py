"""Secret, credential, API-key, and password redaction utilities."""

import logging
import re
from collections.abc import Mapping
from typing import Any

REDACTED = "[REDACTED]"

SENSITIVE_KEY_MARKERS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "api_token",
    "password",
    "passwd",
    "secret",
    "authorization",
    "auth_header",
    "jwt",
    "private_key",
    "hmac",
    "credential",
)

NON_SENSITIVE_TOKEN_KEYS: frozenset[str] = frozenset(
    {
        "token_usage",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "tokens_used",
        "estimated_tokens",
        "input_tokens",
        "output_tokens",
        "cached_tokens",
        "reasoning_tokens",
        "llm_max_tokens_per_run",
        "max_tokens_per_run",
        "max_daily_tokens",
        "run_tokens_used",
        "daily_tokens_used",
        "token_count",
        "token_limit",
    }
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Bearer / Basic headers
    re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s,;\"']+"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"),
    # Common API key prefixes (OpenAI, Anthropic, Google, GitHub, Slack, etc.)
    re.compile(r"\b(sk-[A-Za-z0-9_-]{12,})\b"),
    re.compile(r"\b(AIza[0-9A-Za-z\-_]{20,})\b"),
    re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{16,})\b"),
    # Key=value or key: value inline secrets
    re.compile(
        r"(?i)\b([a-z0-9_]*(?:api_key|api_token|password|secret|jwt|token|hmac_secret)[a-z0-9_]*)"
        r"(\s*[:=]\s*['\"]?)([^'\"\s,;}{]+)(['\"]?)"
    ),
    # Database or Redis URL passwords: scheme://user:password@host
    re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s]+:)([^@/\s]+)(@)"),
)


def redact_text(text: str) -> str:
    """Redact credentials, tokens, passwords, and API keys from arbitrary text."""
    if not text:
        return text
    result = text
    result = _SECRET_PATTERNS[0].sub(rf"\1{REDACTED}", result)
    result = _SECRET_PATTERNS[1].sub(rf"\1{REDACTED}", result)
    result = _SECRET_PATTERNS[2].sub(REDACTED, result)
    result = _SECRET_PATTERNS[3].sub(REDACTED, result)
    result = _SECRET_PATTERNS[4].sub(REDACTED, result)
    result = _SECRET_PATTERNS[5].sub(rf"\1\2{REDACTED}\4", result)
    result = _SECRET_PATTERNS[6].sub(rf"\1{REDACTED}\3", result)
    return result


def is_sensitive_key(key: str) -> bool:
    """Return True if a dictionary/config key name indicates a secret field."""
    lowered = key.lower().strip()
    if any(marker in lowered for marker in SENSITIVE_KEY_MARKERS):
        return True
    if (
        lowered in NON_SENSITIVE_TOKEN_KEYS
        or lowered.startswith("max_tokens")
        or lowered.endswith(
            ("_token_usage", "_token_count", "_token_limit", "_tokens_used", "_tokens_per_run")
        )
    ):
        return False
    return "token" in lowered


def redact_mapping(data: Any) -> Any:
    """Recursively redact sensitive keys and secret string patterns in nested structures."""
    if isinstance(data, Mapping):
        sanitized: dict[Any, Any] = {}
        for k, v in data.items():
            if isinstance(k, str) and is_sensitive_key(k):
                sanitized[k] = REDACTED if v not in (None, "") else v
            else:
                sanitized[k] = redact_mapping(v)
        return sanitized
    if isinstance(data, list):
        return [redact_mapping(item) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_mapping(item) for item in data)
    if isinstance(data, str):
        return redact_text(data)
    return data


class SecretRedactingFilter(logging.Filter):
    """Stdlib logging filter that scrubs secrets from log messages and args."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, Mapping):
                record.args = redact_mapping(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_text(a) if isinstance(a, str) else redact_mapping(a)
                    for a in record.args
                )
        return True
