"""Structured audit log writer with secret redaction."""

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from ultron_common.redaction import redact_mapping
from ultron_common.time_utils import now_utc
from ultron_observability.logging import get_logger


class AuditEvent(BaseModel):
    audit_id: str = Field(default_factory=lambda: str(uuid4()))
    ts_utc: datetime = Field(default_factory=now_utc)
    actor: str
    role: str
    action: str
    resource: str
    outcome: str
    details: dict[str, Any] = Field(default_factory=dict)


class AuditLogger:
    """Emits redacted audit records to structured logs and an optional persistence sink."""

    def __init__(self, sink: Callable[[AuditEvent], None] | None = None) -> None:
        self._sink = sink
        self._log = get_logger("ultron.audit")

    def record(
        self,
        *,
        actor: str,
        role: str,
        action: str,
        resource: str,
        outcome: str = "SUCCESS",
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        safe_details = dict(redact_mapping(details or {}))
        event = AuditEvent(
            actor=actor,
            role=role,
            action=action,
            resource=resource,
            outcome=outcome,
            details=safe_details,
        )
        self._log.info(
            "audit_event",
            audit_id=event.audit_id,
            actor=event.actor,
            role=event.role,
            action=event.action,
            resource=event.resource,
            outcome=event.outcome,
            details=event.details,
        )
        if self._sink is not None:
            self._sink(event)
        return event
