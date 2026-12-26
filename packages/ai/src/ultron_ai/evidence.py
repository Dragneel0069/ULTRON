"""Content-addressed/ID-cited EvidenceStore and untrusted input sanitization."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from ultron_common.redaction import redact_mapping, redact_text
from ultron_common.time_utils import ensure_utc, now_utc
from ultron_security.sanitization import strip_prompt_injection

_CITED_ID_RE = re.compile(r"\[?(e\d+)\]?")


def sanitize_untrusted_text(text: str, *, max_length: int = 4000) -> str:
    """Sanitize untrusted external news, calendar, or LLM text against prompt injection and secret leaks."""
    if not text:
        return ""
    # First strip prompt-injection directives and control characters
    cleaned = strip_prompt_injection(text, max_length=max_length)
    # Neutralize embedded code-fence role spoofing or JSON escape tricks
    cleaned = cleaned.replace("```", "'''")
    # Redact any accidental credential/API-key patterns
    cleaned = redact_text(cleaned)
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned


def sanitize_untrusted_payload(data: Any, *, max_length: int = 4000) -> Any:
    """Recursively sanitize untrusted strings in nested payloads (news, calendar, LLM JSON)."""
    if isinstance(data, str):
        return sanitize_untrusted_text(data, max_length=max_length)
    if isinstance(data, Mapping):
        sanitized: dict[Any, Any] = {}
        for k, v in data.items():
            safe_k = sanitize_untrusted_text(k, max_length=128) if isinstance(k, str) else k
            sanitized[safe_k] = sanitize_untrusted_payload(v, max_length=max_length)
        return redact_mapping(sanitized)
    if isinstance(data, list):
        return [sanitize_untrusted_payload(item, max_length=max_length) for item in data]
    if isinstance(data, tuple):
        return tuple(sanitize_untrusted_payload(item, max_length=max_length) for item in data)
    return data


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, default=str, ensure_ascii=True, separators=(",", ":"))


def compute_content_sha256(payload: Any) -> str:
    """Return deterministic SHA-256 hex digest of any JSON-serializable payload."""
    encoded = _canonical_json(payload).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def bounded_ai_run_pk(run_id: str, agent_id: str) -> str:
    """Build a deterministic AiRunORM primary key (<= 64 chars) unique per (run_id, agent_id)."""
    raw = f"{run_id}:{agent_id}"
    if len(raw) <= 64:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    prefix = run_id[: 64 - 1 - len(digest)]
    return f"{prefix}:{digest}"


def bounded_ai_evidence_pk(run_id: str, evidence_id: str) -> str:
    """Build a deterministic AiEvidenceORM primary key (<= 28 chars, well under String(64))."""
    raw = f"{run_id}:{evidence_id}"
    if len(raw) <= 28:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"ev-{digest}-{evidence_id[:8]}"[:28]


class EvidenceRecord(BaseModel):
    """Immutable evidence item referenced by agents via sequential IDs (e1, e2, ...)."""

    evidence_id: str
    run_id: str
    source_type: str
    source_name: str
    content_sha256: str
    excerpt: str
    payload: Any = None
    as_of_utc: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    ai_run_pk: str | None = Field(default=None, exclude=True)
    created_at_utc: datetime = Field(default_factory=now_utc)

    def to_ai_evidence_payload(self, run_id: str | None = None) -> dict[str, Any]:
        """Convert to payload matching `ultron_storage.models.AiEvidenceORM` columns."""
        resolved_run_id = (run_id or self.ai_run_pk or self.run_id)[:64]
        return {
            "evidence_id": bounded_ai_evidence_pk(self.run_id, self.evidence_id),
            "run_id": resolved_run_id,
            "source_type": self.source_type,
            "content_sha256": self.content_sha256,
            "excerpt": self.excerpt,
            "metadata_json": {
                "local_evidence_id": self.evidence_id,
                "source_name": self.source_name,
                "as_of_utc": self.as_of_utc.isoformat() if self.as_of_utc else None,
                **self.metadata,
            },
            "created_at_utc": self.created_at_utc,
        }


class CitationResult(BaseModel):
    """Resolved citations and missing IDs extracted from an agent report or answer."""

    sources: list[dict[str, Any]] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    cited_ids: list[str] = Field(default_factory=list)


class EvidenceStore:
    """Content-addressed / ID-cited evidence store (`e1`, `e2`, ...) scoped per analysis session."""

    def __init__(self, *, deduplicate_by_hash: bool = True) -> None:
        self._deduplicate_by_hash = deduplicate_by_hash
        self._records: dict[str, EvidenceRecord] = {}
        self._by_hash: dict[str, str] = {}
        self._next_num: int = 1
        self._active_ai_run_pk: str | None = None

    def publish(
        self,
        *,
        run_id: str,
        source_type: str,
        source_name: str,
        payload: Any,
        excerpt: str | None = None,
        as_of_utc: datetime | None = None,
        metadata: dict[str, Any] | None = None,
        untrusted: bool = False,
    ) -> EvidenceRecord:
        """Store evidence (sanitizing if untrusted) and assign or reuse an ID `eN`."""
        safe_payload = sanitize_untrusted_payload(payload) if untrusted else redact_mapping(payload)
        safe_meta = sanitize_untrusted_payload(metadata or {}) if untrusted else dict(redact_mapping(metadata or {}))
        raw_excerpt = excerpt if excerpt is not None else _canonical_json(safe_payload)[:280]
        safe_excerpt = (
            sanitize_untrusted_text(raw_excerpt, max_length=500)
            if untrusted
            else redact_text(raw_excerpt)[:500]
        )

        digest = compute_content_sha256({"source_type": source_type, "payload": safe_payload})
        if self._deduplicate_by_hash and digest in self._by_hash:
            existing_id = self._by_hash[digest]
            return self._records[existing_id]

        evidence_id = f"e{self._next_num}"
        self._next_num += 1
        record = EvidenceRecord(
            evidence_id=evidence_id,
            run_id=run_id,
            source_type=source_type,
            source_name=source_name,
            content_sha256=digest,
            excerpt=safe_excerpt,
            payload=safe_payload,
            as_of_utc=ensure_utc(as_of_utc) if as_of_utc is not None else None,
            metadata=safe_meta,
            ai_run_pk=self._active_ai_run_pk,
            created_at_utc=now_utc(),
        )
        self._records[evidence_id] = record
        if self._deduplicate_by_hash:
            self._by_hash[digest] = evidence_id
        return record

    def get(self, evidence_id: str) -> EvidenceRecord | None:
        return self._records.get(evidence_id)

    def all_records(self) -> list[EvidenceRecord]:
        return list(self._records.values())

    def of_run(self, run_id: str) -> list[EvidenceRecord]:
        return [rec for rec in self._records.values() if rec.run_id == run_id]

    def to_ai_evidence_rows(
        self, evidence_ids: list[str] | None = None, *, run_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Build database-ready rows for `ultron_storage.models.AiEvidenceORM`."""
        ids = evidence_ids if evidence_ids is not None else list(self._records.keys())
        rows: list[dict[str, Any]] = []
        for eid in ids:
            rec = self._records.get(eid)
            if rec is not None:
                rows.append(rec.to_ai_evidence_payload(run_id=run_id))
        return rows


def citations_of(text: str, store: EvidenceStore) -> CitationResult:
    """Resolve cited evidence IDs (`e1`, `[e2]`, ...) in `text` in first-appearance order."""
    seen: set[str] = set()
    ordered_ids: list[str] = []
    for match in _CITED_ID_RE.finditer(text or ""):
        eid = match.group(1)
        if eid not in seen:
            seen.add(eid)
            ordered_ids.append(eid)

    sources: list[dict[str, Any]] = []
    missing: list[str] = []
    for eid in ordered_ids:
        rec = store.get(eid)
        if rec is None:
            missing.append(eid)
            continue
        sources.append(
            {
                "n": len(sources) + 1,
                "evidence_id": rec.evidence_id,
                "source_type": rec.source_type,
                "source_name": rec.source_name,
                "content_sha256": rec.content_sha256,
                "as_of_utc": rec.as_of_utc.isoformat() if rec.as_of_utc else None,
                "excerpt": rec.excerpt,
            }
        )
    return CitationResult(sources=sources, missing=missing, cited_ids=ordered_ids)
