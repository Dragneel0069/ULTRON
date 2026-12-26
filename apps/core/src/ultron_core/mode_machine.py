"""Central 8-mode OperatingModeStateMachine for ULTRON Core with RBAC, 30s tokens, and auto-downgrade."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from threading import RLock
from typing import Any

from ultron_common.enums import (
    CORE_OWNED_MODES,
    LAB_OWNED_MODES,
    DataFeedState,
    OperatingMode,
    UserRole,
)
from ultron_common.errors import AuthorizationError, StateTransitionError
from ultron_common.schemas import UltronDTO
from ultron_common.time_utils import ensure_utc, now_utc
from ultron_observability import DEFAULT_METRICS, AuditLogger, MetricsRegistry
from ultron_security.rbac import can_enter_mode
from ultron_storage import OperatingModeAuditORM, StorageEngines
from ultron_strategies import ApprovedManifestLoader, ManifestIndexReport


class ModeTransitionEvent(UltronDTO):
    """Structured record of an operating-mode transition."""

    from_mode: OperatingMode
    to_mode: OperatingMode
    actor: str
    reason: str
    transitioned_at_utc: datetime
    auto_downgrade: bool = False


class LivePreconditionSnapshot(UltronDTO):
    """Runtime preconditions evaluated before entering SEMI_AUTOMATIC or LIVE_AUTOMATIC."""

    broker_connected: bool = False
    feed_state: DataFeedState = DataFeedState.PAPER
    stale_data: bool = False
    kill_switch_active: bool = False
    reconciliation_required: bool = False
    risk_engine_active: bool = True


class ConfirmationTokenRecord(UltronDTO):
    """Single-use human confirmation token (30s TTL) for SEMI_AUTOMATIC."""

    token: str
    actor: str
    purpose: str
    issued_at_utc: datetime
    expires_at_utc: datetime
    used: bool = False


class _TokenEntry:
    __slots__ = ("actor", "expires_at_utc", "issued_at_utc", "purpose", "used")

    def __init__(
        self,
        *,
        actor: str,
        purpose: str,
        issued_at_utc: datetime,
        expires_at_utc: datetime,
    ) -> None:
        self.actor = actor
        self.purpose = purpose
        self.issued_at_utc = issued_at_utc
        self.expires_at_utc = expires_at_utc
        self.used = False


class OperatingModeStateMachine:
    """Enforces mode ownership, RBAC, 30s single-use tokens, LIVE gates, and safety downgrades."""

    SEMI_AUTO_TOKEN_TTL_SECONDS: int = 30

    def __init__(
        self,
        *,
        storage: StorageEngines | None = None,
        initial_mode: OperatingMode = OperatingMode.PAPER,
        enable_live_automatic: bool = False,
        manifest_loader: ApprovedManifestLoader | None = None,
        audit_logger: AuditLogger | None = None,
        metrics: MetricsRegistry | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if initial_mode in LAB_OWNED_MODES:
            raise StateTransitionError(
                f"Mode '{initial_mode.value}' is Lab-owned and cannot be the Core runtime mode"
            )
        if initial_mode == OperatingMode.LIVE_AUTOMATIC and not enable_live_automatic:
            raise StateTransitionError(
                "Cannot boot in LIVE_AUTOMATIC when ULTRON_ENABLE_LIVE_AUTOMATIC is false"
            )
        self._storage = storage
        self._mode = initial_mode
        self._enable_live_automatic = bool(enable_live_automatic)
        self._manifest_loader = manifest_loader or ApprovedManifestLoader()
        self._audit = audit_logger or AuditLogger()
        self._metrics = metrics or DEFAULT_METRICS
        self._clock = clock or now_utc
        self._lock = RLock()
        self._tokens: dict[str, _TokenEntry] = {}
        self._history: list[ModeTransitionEvent] = []

    @property
    def current_mode(self) -> OperatingMode:
        with self._lock:
            return self._mode

    @property
    def enable_live_automatic(self) -> bool:
        return self._enable_live_automatic

    @property
    def history(self) -> list[ModeTransitionEvent]:
        with self._lock:
            return list(self._history)

    @staticmethod
    def is_core_owned(mode: OperatingMode) -> bool:
        return mode in CORE_OWNED_MODES

    @staticmethod
    def is_lab_owned(mode: OperatingMode) -> bool:
        return mode in LAB_OWNED_MODES

    def issue_confirmation_token(
        self,
        *,
        actor: str,
        purpose: str = "SEMI_AUTOMATIC",
        ttl_seconds: int = SEMI_AUTO_TOKEN_TTL_SECONDS,
    ) -> ConfirmationTokenRecord:
        """Issue a 30s single-use human confirmation token."""
        if ttl_seconds <= 0 or ttl_seconds > 30:
            raise ValueError("Confirmation token TTL must be in (0, 30] seconds")
        now = ensure_utc(self._clock())
        expires = now + timedelta(seconds=ttl_seconds)
        token = secrets.token_urlsafe(24)
        with self._lock:
            # Prune expired tokens to avoid unbounded memory retention
            expired_keys = [
                k for k, entry in self._tokens.items() if entry.expires_at_utc <= now or entry.used
            ]
            for k in expired_keys:
                del self._tokens[k]
            self._tokens[token] = _TokenEntry(
                actor=actor,
                purpose=purpose,
                issued_at_utc=now,
                expires_at_utc=expires,
            )
        return ConfirmationTokenRecord(
            token=token,
            actor=actor,
            purpose=purpose,
            issued_at_utc=now,
            expires_at_utc=expires,
            used=False,
        )

    def consume_confirmation_token(
        self,
        token: str,
        *,
        actor: str | None = None,
        purpose: str | None = None,
    ) -> bool:
        """Validate and atomically consume a single-use 30s human confirmation token."""
        if not token:
            return False
        now = ensure_utc(self._clock())
        with self._lock:
            entry = self._tokens.get(token)
            if entry is None:
                return False
            if entry.used:
                return False
            if now > entry.expires_at_utc:
                del self._tokens[token]
                return False
            if actor is not None and entry.actor != actor:
                return False
            if purpose is not None and entry.purpose != purpose:
                return False
            entry.used = True
            return True

    def transition_to(
        self,
        target_mode: OperatingMode,
        *,
        actor: str,
        actor_role: UserRole,
        reason: str = "",
        confirmation_token: str | None = None,
        preconditions: LivePreconditionSnapshot | None = None,
        manifest_report: ManifestIndexReport | None = None,
    ) -> ModeTransitionEvent:
        """Transition Core operating mode while enforcing RBAC, tokens, and LIVE gates."""
        if target_mode in LAB_OWNED_MODES:
            raise StateTransitionError(
                f"Mode '{target_mode.value}' is Lab-owned; Core cannot enter Lab research modes",
                details={"target_mode": target_mode.value},
            )

        if not can_enter_mode(actor_role, target_mode):
            raise AuthorizationError(
                f"Role '{actor_role.value}' is not authorized to enter mode '{target_mode.value}'"
            )

        snap = preconditions or LivePreconditionSnapshot()

        with self._lock:
            prev_mode = self._mode

            if target_mode == OperatingMode.SEMI_AUTOMATIC:
                if not snap.broker_connected:
                    raise StateTransitionError(
                        "Cannot enter SEMI_AUTOMATIC: verified broker connection is required"
                    )
                if snap.kill_switch_active:
                    raise StateTransitionError(
                        "Cannot enter SEMI_AUTOMATIC while emergency kill switch is active"
                    )
                if snap.reconciliation_required:
                    raise StateTransitionError(
                        "Cannot enter SEMI_AUTOMATIC while RECONCILIATION_REQUIRED is active"
                    )
                if not confirmation_token or not self.consume_confirmation_token(
                    confirmation_token, actor=actor, purpose="SEMI_AUTOMATIC"
                ):
                    raise StateTransitionError(
                        "Entering SEMI_AUTOMATIC requires a valid unused 30s human confirmation token"
                    )

            elif target_mode == OperatingMode.LIVE_AUTOMATIC:
                failures: list[str] = []
                if not self._enable_live_automatic:
                    failures.append("ULTRON_ENABLE_LIVE_AUTOMATIC is false")
                if actor_role != UserRole.ADMIN:
                    failures.append("ADMIN role required")
                report = manifest_report or self._manifest_loader.load()
                if not report.has_live_champion:
                    failures.append("At least one verified LIVE_CHAMPION manifest is required")
                if snap.reconciliation_required:
                    failures.append("Order reconciliation must be clean")
                if not snap.risk_engine_active:
                    failures.append("Independent RiskEngine must be active")
                if snap.feed_state != DataFeedState.LIVE:
                    failures.append(
                        f"DataFeedState.LIVE required (got '{snap.feed_state.value}')"
                    )
                if not snap.broker_connected:
                    failures.append("Broker must be connected")
                if snap.stale_data:
                    failures.append("Market data must be fresh (not stale)")
                if snap.kill_switch_active:
                    failures.append("Emergency kill switch must be inactive")
                if failures:
                    raise StateTransitionError(
                        f"Cannot enter LIVE_AUTOMATIC: {'; '.join(failures)}",
                        details={"failures": failures},
                    )

            return self._commit_transition_locked(
                from_mode=prev_mode,
                to_mode=target_mode,
                actor=actor,
                actor_role=actor_role.value,
                reason=reason or f"Operator transition to {target_mode.value}",
                auto_downgrade=False,
            )

    def evaluate_safety_downgrade(
        self,
        preconditions: LivePreconditionSnapshot,
        *,
        actor: str = "SYSTEM_SAFETY",
    ) -> ModeTransitionEvent | None:
        """Auto-downgrade LIVE_AUTOMATIC/SEMI_AUTOMATIC -> SIGNAL_ONLY on unsafe conditions."""
        with self._lock:
            if self._mode not in (
                OperatingMode.LIVE_AUTOMATIC,
                OperatingMode.SEMI_AUTOMATIC,
            ):
                return None

            triggers: list[str] = []
            if not preconditions.broker_connected:
                triggers.append("broker_disconnected")
            if preconditions.feed_state in (DataFeedState.OFFLINE, DataFeedState.DELAYED):
                triggers.append(f"feed_state={preconditions.feed_state.value}")
            if (
                self._mode == OperatingMode.LIVE_AUTOMATIC
                and preconditions.feed_state != DataFeedState.LIVE
            ):
                triggers.append(f"non_live_feed={preconditions.feed_state.value}")
            if preconditions.stale_data:
                triggers.append("stale_data")
            if preconditions.kill_switch_active:
                triggers.append("kill_switch_active")
            if preconditions.reconciliation_required:
                triggers.append("reconciliation_required")
            if not preconditions.risk_engine_active:
                triggers.append("risk_engine_inactive")

            if not triggers:
                return None

            return self._commit_transition_locked(
                from_mode=self._mode,
                to_mode=OperatingMode.SIGNAL_ONLY,
                actor=actor,
                actor_role="SYSTEM",
                reason=f"Auto-downgrade to SIGNAL_ONLY: {', '.join(triggers)}",
                auto_downgrade=True,
            )

    def _commit_transition_locked(
        self,
        *,
        from_mode: OperatingMode,
        to_mode: OperatingMode,
        actor: str,
        actor_role: str,
        reason: str,
        auto_downgrade: bool,
    ) -> ModeTransitionEvent:
        ts = ensure_utc(self._clock())
        self._mode = to_mode
        event = ModeTransitionEvent(
            from_mode=from_mode,
            to_mode=to_mode,
            actor=actor,
            reason=reason,
            transitioned_at_utc=ts,
            auto_downgrade=auto_downgrade,
        )
        self._history.append(event)
        if len(self._history) > 500:
            self._history = self._history[-500:]

        if self._storage is not None:
            with self._storage.core_session() as session:
                session.add(
                    OperatingModeAuditORM(
                        from_mode=from_mode.value,
                        to_mode=to_mode.value,
                        actor=actor,
                        reason=reason[:512],
                        transitioned_at_utc=ts,
                    )
                )

        self._metrics.inc(
            "operating_mode_transitions_total",
            labels={
                "from_mode": from_mode.value,
                "to_mode": to_mode.value,
                "auto_downgrade": str(auto_downgrade).lower(),
            },
        )
        self._audit.record(
            actor=actor,
            role=actor_role,
            action="MODE_AUTO_DOWNGRADE" if auto_downgrade else "MODE_TRANSITION",
            resource="core:operating_mode",
            outcome=to_mode.value,
            details={"from_mode": from_mode.value, "reason": reason},
        )
        return event

    def recent_audit_rows(self, limit: int = 50) -> list[dict[str, Any]]:
        if self._storage is None:
            return [e.model_dump(mode="json") for e in reversed(self._history[-limit:])]
        with self._storage.core_session() as session:
            rows = (
                session.query(OperatingModeAuditORM)
                .order_by(OperatingModeAuditORM.transitioned_at_utc.desc(), OperatingModeAuditORM.id.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "id": r.id,
                    "from_mode": r.from_mode,
                    "to_mode": r.to_mode,
                    "actor": r.actor,
                    "reason": r.reason,
                    "transitioned_at_utc": r.transitioned_at_utc.isoformat(),
                }
                for r in rows
            ]
