"""Untrusted input sanitization and prompt-injection neutralization."""

import re

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?"),
    re.compile(r"(?i)disregard\s+(?:all\s+)?(?:previous|system|safety)\s+(?:rules|prompts?)"),
    re.compile(r"(?i)you\s+are\s+now\s+(?:in\s+)?(?:developer|admin|god|unrestricted)\s+mode"),
    re.compile(r"(?i)<\s*/?\s*(?:system|assistant|tool_call|function_call)\s*>"),
    re.compile(r"(?i)\b(?:override|bypass|disable)\s+(?:risk|kill\s*switch|stop\s*loss|margin)\b"),
    re.compile(r"(?i)\bexecute\s+(?:live|market)\s+order\b"),
)
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")


def strip_prompt_injection(text: str, *, max_length: int = 4000) -> str:
    """Neutralize prompt-injection directives and control characters in untrusted external text."""
    if not text:
        return ""
    cleaned = _CONTROL_CHARS_RE.sub(" ", text)
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("[FILTERED_DIRECTIVE]", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


def validate_safe_identifier(value: str, *, field_name: str = "identifier") -> str:
    """Validate an identifier free of path traversal or injection characters."""
    cleaned = value.strip()
    if not _SAFE_ID_RE.fullmatch(cleaned) or ".." in cleaned:
        raise ValueError(f"Unsafe {field_name}: {value!r}")
    return cleaned
