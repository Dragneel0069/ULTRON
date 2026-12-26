"""Persistent emergency kill switch backed by ultron_storage."""

from datetime import datetime
from threading import RLock
from uuid import uuid4

from ultron_common.errors import RiskVetoError
from ultron_common.schemas import UltronDTO
from ultron_common.time_utils import now_utc
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_storage import AuditLogORM, KillSwitchStateORM, StorageEngines


class KillSwitchStatus(UltronDTO):
    active: bool
    reason: str = ""
    triggered_by: str = ""
    updated_at_utc: datetime


class KillSwitchManager:
    """Fail-closed persistent emergency kill switch across restarts."""

    def __init__(
        self,
        storage: StorageEngines | None = None,
        *,
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        self._storage = storage
        self._audit = audit_logger or AuditLogger()
        self._metrics = metrics or DEFAULT_METRICS
        self._lock = RLock()
        self._mem_state = KillSwitchStatus(
            active=False, reason="", triggered_by="", updated_at_utc=now_utc()
        )
        if self._storage is not None:
            self._ensure_row()

    def _ensure_row(self) -> None:
        assert self._storage is not None
        with self._storage.core_session() as session:
            row = session.get(KillSwitchStateORM, 1)
            if row is None:
                row = KillSwitchStateORM(
                    id=1,
                    active=False,
                    reason="",
                    triggered_by="",
                    updated_at_utc=now_utc(),
                )
                session.add(row)
                session.flush()
            self._mem_state = KillSwitchStatus(
                active=bool(row.active),
                reason=row.reason or "",
                triggered_by=row.triggered_by or "",
                updated_at_utc=row.updated_at_utc,
            )

    def status(self) -> KillSwitchStatus:
        with self._lock:
            if self._storage is None:
                return self._mem_state
            with self._storage.core_session() as session:
                row = session.get(KillSwitchStateORM, 1)
                if row is None:
                    return self._mem_state
                self._mem_state = KillSwitchStatus(
                    active=bool(row.active),
                    reason=row.reason or "",
                    triggered_by=row.triggered_by or "",
                    updated_at_utc=row.updated_at_utc,
                )
                return self._mem_state

    def is_active(self) -> bool:
        try:
            return self.status().active
        except Exception:
            # Fail-closed on DB read errors
            return True

    def trigger(self, reason: str, *, actor: str = "risk_engine", role: str = "SYSTEM") -> KillSwitchStatus:
        clean_reason = reason.strip() or "Emergency trading suspension"
        ts = now_utc()
        with self._lock:
            if self._storage is not None:
                with self._storage.core_session() as session:
                    row = session.get(KillSwitchStateORM, 1)
                    if row is None:
                        row = KillSwitchStateORM(id=1)
                        session.add(row)
                    row.active = True
                    row.reason = clean_reason[:512]
                    row.triggered_by = actor[:64]
                    row.updated_at_utc = ts
                    session.add(
                        AuditLogORM(
                            audit_id=str(uuid4()),
                            actor=actor,
                            role=role,
                            action="KILL_SWITCH_TRIGGER",
                            resource="kill_switch_state:1",
                            outcome="ACTIVE",
                            details_json={"reason": clean_reason},
                            ts_utc=ts,
                        )
                    )
            self._mem_state = KillSwitchStatus(
                active=True,
                reason=clean_reason,
                triggered_by=actor,
                updated_at_utc=ts,
            )
            self._metrics.set_gauge("kill_switch_active", 1.0)
            self._audit.record(
                actor=actor,
                role=role,
                action="KILL_SWITCH_TRIGGER",
                resource="kill_switch",
                outcome="ACTIVE",
                details={"reason": clean_reason},
            )
            return self._mem_state

    def reset(
        self,
        *,
        actor: str,
        role: str = "OPERATOR",
        has_open_positions: bool = False,
        has_unresolved_orders: bool = False,
        require_flat: bool = True,
    ) -> KillSwitchStatus:
        if role not in ("OPERATOR", "ADMIN"):
            raise RiskVetoError(f"Role '{role}' cannot reset kill switch; OPERATOR or ADMIN required")
        if require_flat and (has_open_positions or has_unresolved_orders):
            raise RiskVetoError(
                "Cannot reset kill switch while open positions or unresolved orders exist"
            )
        ts = now_utc()
        with self._lock:
            if self._storage is not None:
                with self._storage.core_session() as session:
                    row = session.get(KillSwitchStateORM, 1)
                    if row is None:
                        row = KillSwitchStateORM(id=1)
                        session.add(row)
                    row.active = False
                    row.reason = ""
                    row.triggered_by = actor[:64]
                    row.updated_at_utc = ts
                    session.add(
                        AuditLogORM(
                            audit_id=str(uuid4()),
                            actor=actor,
                            role=role,
                            action="KILL_SWITCH_RESET",
                            resource="kill_switch_state:1",
                            outcome="CLEARED",
                            details_json={"require_flat": require_flat},
                            ts_utc=ts,
                        )
                    )
            self._mem_state = KillSwitchStatus(
                active=False,
                reason="",
                triggered_by=actor,
                updated_at_utc=ts,
            )
            self._metrics.set_gauge("kill_switch_active", 0.0)
            self._audit.record(
                actor=actor,
                role=role,
                action="KILL_SWITCH_RESET",
                resource="kill_switch",
                outcome="CLEARED",
                details={"require_flat": require_flat},
            )
            return self._mem_state
