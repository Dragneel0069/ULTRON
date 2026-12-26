"""12-State Champion-Challenger Strategy Registry with RBAC, SHA-256 integrity & rollback."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from sqlalchemy.orm import Session

from ultron_common.enums import RegistryState, Timeframe, UserRole
from ultron_common.errors import AuthorizationError, StateTransitionError
from ultron_common.time_utils import now_utc
from ultron_lab_engine.models import (
    ApprovalAuditRecord,
    StrategyVersionRecord,
    ValidationGateConfig,
)
from ultron_observability.audit import AuditLogger
from ultron_security.rbac import can_transition_registry
from ultron_storage.db import StorageEngines
from ultron_storage.models import (
    BacktestRunORM,
    ShadowEvaluationORM,
    StrategyApprovalORM,
    StrategyORM,
    StrategyVersionORM,
)
from ultron_strategies.manifest import StrategyManifest

ActorRoleInput = UserRole | Literal["SYSTEM_LAB"]

ALLOWED_REGISTRY_TRANSITIONS: dict[RegistryState, frozenset[RegistryState]] = {
    RegistryState.DRAFT: frozenset({RegistryState.RESEARCH_ONLY, RegistryState.REJECTED}),
    RegistryState.RESEARCH_ONLY: frozenset({RegistryState.BACKTESTED, RegistryState.REJECTED}),
    RegistryState.BACKTESTED: frozenset({RegistryState.VALIDATED, RegistryState.REJECTED}),
    RegistryState.VALIDATED: frozenset({RegistryState.PAPER_CANDIDATE, RegistryState.REJECTED}),
    RegistryState.PAPER_CANDIDATE: frozenset({RegistryState.SHADOW_ACTIVE, RegistryState.REJECTED}),
    RegistryState.SHADOW_ACTIVE: frozenset({RegistryState.PENDING_APPROVAL, RegistryState.REJECTED}),
    RegistryState.PENDING_APPROVAL: frozenset({RegistryState.APPROVED, RegistryState.REJECTED}),
    RegistryState.APPROVED: frozenset({RegistryState.LIVE_CHAMPION, RegistryState.DEPRECATED}),
    RegistryState.LIVE_CHAMPION: frozenset(
        {RegistryState.DEGRADED, RegistryState.APPROVED, RegistryState.DEPRECATED}
    ),
    RegistryState.DEGRADED: frozenset({RegistryState.APPROVED, RegistryState.DEPRECATED}),
    RegistryState.DEPRECATED: frozenset(),
    RegistryState.REJECTED: frozenset(),
}


def compute_config_sha256(config_json: Mapping[str, Any]) -> str:
    """Compute canonical deterministic SHA-256 hash of immutable strategy configuration."""
    canonical = json.dumps(
        dict(config_json),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _extract_manifest_scope(config_json: Mapping[str, Any]) -> tuple[list[str], list[Timeframe]]:
    raw_syms = config_json.get("symbols")
    if isinstance(raw_syms, (list, tuple)) and raw_syms:
        symbols = [str(s).strip().upper() for s in raw_syms if str(s).strip()]
    else:
        symbols = ["EURUSD", "XAUUSD"]
    if not symbols:
        symbols = ["EURUSD", "XAUUSD"]

    raw_tfs = config_json.get("timeframes")
    if isinstance(raw_tfs, (list, tuple)) and raw_tfs:
        timeframes = [tf if isinstance(tf, Timeframe) else Timeframe(str(tf)) for tf in raw_tfs]
    else:
        timeframes = [Timeframe.H1]
    if not timeframes:
        timeframes = [Timeframe.H1]
    return symbols, timeframes


def compute_manifest_sha256(
    *,
    strategy_id: str,
    version: str,
    config_json: Mapping[str, Any],
) -> str:
    """Compute SHA-256 identically to StrategyManifest.compute_config_sha256()."""
    symbols, timeframes = _extract_manifest_scope(config_json)
    manifest = StrategyManifest(
        version_id="hash",
        strategy_id=strategy_id,
        version=version,
        state=RegistryState.DRAFT,
        symbols=symbols,
        timeframes=timeframes,
        params=dict(config_json),
        config_sha256="",
    )
    return manifest.compute_config_sha256()


def _resolve_rbac_role(actor_role: ActorRoleInput) -> UserRole:
    if actor_role == "SYSTEM_LAB":
        return UserRole.RESEARCHER
    return actor_role


def _to_version_record(row: StrategyVersionORM) -> StrategyVersionRecord:
    return StrategyVersionRecord(
        version_id=row.version_id,
        strategy_id=row.strategy_id,
        version=row.version,
        state=RegistryState(row.state),
        config_json=dict(row.config_json or {}),
        config_sha256=row.config_sha256,
        code_commit=row.code_commit,
        dataset_provenance=dict(row.dataset_provenance or {}),
        validation_metrics=dict(row.validation_metrics or {}),
        rollback_parent_version_id=row.rollback_parent_version_id,
        created_at_utc=row.created_at_utc,
    )


def deployment_evidence(session: Session, row: StrategyVersionORM) -> bool:
    """Require scoped, non-fixture validation and the latest shadow recommendation."""
    cfg = row.config_json or {}
    source = row.dataset_provenance or {}
    metrics = row.validation_metrics or {}
    if not (
        cfg.get("symbols")
        and cfg.get("timeframes")
        and source.get("dataset_id")
        and source.get("source") == "historical"
        and source.get("dataset_sha256")
    ):
        return False
    digest = source["dataset_sha256"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        return False
    if str(source["dataset_id"]).lower().startswith("fixture"):
        return False
    gates = ValidationGateConfig()

    def number(value: Any) -> bool:
        return type(value) in (float, int) and math.isfinite(value)

    for key in ("wf_positive_ratio", "wf_oos_net_pnl", "wf_oos_sharpe", "holdout_net_pnl"):
        if not number(metrics.get(key)):
            return False
    for name in ("pbo", "dsr"):
        metric = metrics.get(name)
        if (
            not isinstance(metric, dict)
            or metric.get("status") != "OK"
            or not number(metric.get("value"))
        ):
            return False
    if not (
        gates.min_wf_positive_fold_ratio <= metrics["wf_positive_ratio"] <= 1
        and metrics["wf_oos_net_pnl"] > 0
        and metrics["wf_oos_sharpe"] >= gates.min_oos_sharpe
        and metrics["holdout_net_pnl"] > 0
        and not metrics.get("holdout_error")
        and metrics.get("cost_stress_survives_2x") is True
        and 0 <= metrics["pbo"]["value"] <= gates.max_pbo
        and gates.min_dsr <= metrics["dsr"]["value"] <= 1
    ):
        return False
    latest = (
        session.query(ShadowEvaluationORM)
        .filter(ShadowEvaluationORM.version_id == row.version_id)
        .order_by(ShadowEvaluationORM.evaluated_at_utc.desc())
        .first()
    )
    return bool(
        latest
        and latest.forward_config_sha256 == row.config_sha256
        and latest.trades_count > 0
        and latest.recommendation == "READY_FOR_APPROVAL"
    )


class StrategyRegistry:
    """Manages 12-state Champion-Challenger strategy versions, approvals, integrity & rollback."""

    def __init__(
        self,
        storage: StorageEngines,
        *,
        manifest_index_path: str | Path | None = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self._storage = storage
        self._manifest_index_path = Path(manifest_index_path) if manifest_index_path else None
        self._audit = audit_logger or AuditLogger()

    def register_strategy(
        self,
        *,
        strategy_id: str,
        name: str,
        family: str,
        description: str = "",
        is_hypothesis: bool = False,
    ) -> str:
        with self._storage.lab_session() as session:
            existing = (
                session.query(StrategyORM)
                .filter(StrategyORM.strategy_id == strategy_id)
                .first()
            )
            if existing is None:
                session.add(
                    StrategyORM(
                        strategy_id=strategy_id,
                        name=name,
                        family=family,
                        description=description,
                        is_hypothesis=is_hypothesis,
                    )
                )
        return strategy_id

    def create_version(
        self,
        *,
        strategy_id: str,
        version: str,
        config_json: Mapping[str, Any],
        code_commit: str = "workspace",
        dataset_provenance: Mapping[str, Any] | None = None,
        validation_metrics: Mapping[str, Any] | None = None,
        rollback_parent_version_id: str | None = None,
        initial_state: RegistryState = RegistryState.DRAFT,
    ) -> StrategyVersionRecord:
        if initial_state not in (RegistryState.DRAFT, RegistryState.RESEARCH_ONLY):
            raise StateTransitionError(
                f"New versions must start in DRAFT or RESEARCH_ONLY, got {initial_state.value}"
            )
        cfg_copy = dict(config_json)
        cfg_hash = compute_manifest_sha256(
            strategy_id=strategy_id,
            version=version,
            config_json=cfg_copy,
        )
        version_id = str(uuid4())

        with self._storage.lab_session() as session:
            strat = (
                session.query(StrategyORM)
                .filter(StrategyORM.strategy_id == strategy_id)
                .first()
            )
            if strat is None:
                session.add(
                    StrategyORM(
                        strategy_id=strategy_id,
                        name=strategy_id,
                        family=strategy_id,
                        description="Auto-registered strategy entry",
                        is_hypothesis=False,
                    )
                )
                session.flush()

            row = StrategyVersionORM(
                version_id=version_id,
                strategy_id=strategy_id,
                version=version,
                state=initial_state.value,
                config_json=cfg_copy,
                config_sha256=cfg_hash,
                code_commit=code_commit,
                dataset_provenance=dict(dataset_provenance or {}),
                validation_metrics=dict(validation_metrics or {}),
                rollback_parent_version_id=rollback_parent_version_id,
            )
            session.add(row)
            session.flush()
            return _to_version_record(row)

    def get_version(self, version_id: str) -> StrategyVersionRecord:
        with self._storage.lab_session() as session:
            row = (
                session.query(StrategyVersionORM)
                .filter(StrategyVersionORM.version_id == version_id)
                .first()
            )
            if row is None:
                raise KeyError(f"StrategyVersion '{version_id}' not found")
            return _to_version_record(row)

    def list_versions(self, strategy_id: str | None = None) -> list[StrategyVersionRecord]:
        with self._storage.lab_session() as session:
            q = session.query(StrategyVersionORM)
            if strategy_id is not None:
                q = q.filter(StrategyVersionORM.strategy_id == strategy_id)
            rows = q.order_by(StrategyVersionORM.created_at_utc.asc()).all()
            return [_to_version_record(r) for r in rows]

    def list_approvals(self, version_id: str) -> list[ApprovalAuditRecord]:
        with self._storage.lab_session() as session:
            rows = (
                session.query(StrategyApprovalORM)
                .filter(StrategyApprovalORM.version_id == version_id)
                .order_by(StrategyApprovalORM.decided_at_utc.asc())
                .all()
            )
            out: list[ApprovalAuditRecord] = []
            for r in rows:
                role_val: UserRole | Literal["SYSTEM_LAB"] = (
                    "SYSTEM_LAB" if r.actor_role == "SYSTEM_LAB" else UserRole(r.actor_role)
                )
                out.append(
                    ApprovalAuditRecord(
                        approval_id=r.approval_id,
                        version_id=r.version_id,
                        from_state=RegistryState(r.from_state),
                        to_state=RegistryState(r.to_state),
                        actor=r.actor,
                        actor_role=role_val,
                        rationale=r.rationale,
                        decided_at_utc=r.decided_at_utc,
                    )
                )
            return out

    def transition_state(
        self,
        version_id: str,
        target_state: RegistryState,
        *,
        actor: str,
        actor_role: ActorRoleInput,
        rationale: str = "",
        validation_metrics: Mapping[str, Any] | None = None,
        dataset_provenance: Mapping[str, Any] | None = None,
    ) -> StrategyVersionRecord:
        rbac_role = _resolve_rbac_role(actor_role)
        role_label = actor_role if isinstance(actor_role, str) else actor_role.value

        with self._storage.lab_session() as session:
            row = (
                session.query(StrategyVersionORM)
                .filter(StrategyVersionORM.version_id == version_id)
                .first()
            )
            if row is None:
                raise KeyError(f"StrategyVersion '{version_id}' not found")

            current_state = RegistryState(row.state)
            allowed = ALLOWED_REGISTRY_TRANSITIONS[current_state]
            if target_state not in allowed:
                raise StateTransitionError(
                    f"Invalid registry state transition: {current_state.value} -> {target_state.value}",
                    details={"version_id": version_id},
                )

            if not can_transition_registry(rbac_role, current_state, target_state):
                raise AuthorizationError(
                    f"Role '{role_label}' is not authorized to transition "
                    f"{current_state.value} -> {target_state.value}"
                )

            # Verify immutable config hash before any advancement beyond DRAFT
            actual_hash = compute_manifest_sha256(
                strategy_id=row.strategy_id,
                version=row.version,
                config_json=row.config_json or {},
            )
            if not hmac.compare_digest(actual_hash, row.config_sha256):
                raise StateTransitionError(
                    "Config SHA-256 integrity mismatch; refusing registry transition",
                    details={"version_id": version_id},
                )

            eff_metrics = dict(row.validation_metrics or {})
            if validation_metrics is not None:
                eff_metrics.update(dict(validation_metrics))
            eff_prov = dict(row.dataset_provenance or {})
            if dataset_provenance is not None:
                eff_prov.update(dict(dataset_provenance))

            # Evidence gate before promotion to APPROVED or LIVE_CHAMPION
            if target_state in (RegistryState.APPROVED, RegistryState.LIVE_CHAMPION):
                has_prov_and_metrics = bool(eff_prov) and bool(eff_metrics)
                has_shadow_eval = (
                    session.query(ShadowEvaluationORM.evaluation_id)
                    .filter(ShadowEvaluationORM.version_id == version_id)
                    .first()
                    is not None
                )
                has_backtest_run = (
                    session.query(BacktestRunORM.backtest_id)
                    .filter(BacktestRunORM.version_id == version_id)
                    .first()
                    is not None
                )
                if not (has_prov_and_metrics or has_shadow_eval or has_backtest_run):
                    raise StateTransitionError(
                        f"Evidence gate failed for transition to {target_state.value}: "
                        "requires non-empty dataset_provenance and validation_metrics or a "
                        f"persisted ShadowEvaluation/BacktestRun for version '{version_id}'",
                        details={"version_id": version_id},
                    )

            if target_state == RegistryState.LIVE_CHAMPION:
                # Track prior champion or approved parent for safe rollback
                prev_champ = (
                    session.query(StrategyVersionORM)
                    .filter(
                        StrategyVersionORM.strategy_id == row.strategy_id,
                        StrategyVersionORM.state == RegistryState.LIVE_CHAMPION.value,
                        StrategyVersionORM.version_id != version_id,
                    )
                    .first()
                )
                if prev_champ is not None:
                    prev_champ.state = RegistryState.APPROVED.value
                    row.rollback_parent_version_id = prev_champ.version_id
                    session.add(
                        StrategyApprovalORM(
                            approval_id=str(uuid4()),
                            version_id=prev_champ.version_id,
                            from_state=RegistryState.LIVE_CHAMPION.value,
                            to_state=RegistryState.APPROVED.value,
                            actor=actor,
                            actor_role=role_label,
                            rationale=f"Superseded by new LIVE_CHAMPION {version_id}",
                        )
                    )

            if validation_metrics is not None:
                merged_metrics = dict(row.validation_metrics or {})
                merged_metrics.update(dict(validation_metrics))
                row.validation_metrics = merged_metrics
            if dataset_provenance is not None:
                merged_prov = dict(row.dataset_provenance or {})
                merged_prov.update(dict(dataset_provenance))
                row.dataset_provenance = merged_prov

            # Legacy unscoped research records may be archived but cannot execute.
            if target_state in (RegistryState.APPROVED, RegistryState.LIVE_CHAMPION) and (
                "symbols" in row.config_json or "timeframes" in row.config_json
            ) and not deployment_evidence(session, row):
                raise StateTransitionError("Deployment requires passing historical and shadow evidence")
            row.state = target_state.value
            session.add(
                StrategyApprovalORM(
                    approval_id=str(uuid4()),
                    version_id=version_id,
                    from_state=current_state.value,
                    to_state=target_state.value,
                    actor=actor,
                    actor_role=role_label,
                    rationale=rationale,
                    decided_at_utc=now_utc(),
                )
            )
            session.flush()
            record = _to_version_record(row)

        self._audit.record(
            actor=actor,
            role=role_label,
            action="REGISTRY_TRANSITION",
            resource=f"strategy_version:{version_id}",
            details={
                "strategy_id": record.strategy_id,
                "from_state": current_state.value,
                "to_state": target_state.value,
            },
        )
        self._sync_manifest_index()
        return record

    def rollback_to_prior_approved(
        self,
        version_id: str,
        *,
        actor: str,
        actor_role: ActorRoleInput,
        rationale: str = "Safe rollback to prior APPROVED version",
    ) -> StrategyVersionRecord:
        """ADMIN-only rollback from LIVE_CHAMPION/DEGRADED to prior APPROVED version."""
        rbac_role = _resolve_rbac_role(actor_role)
        role_label = actor_role if isinstance(actor_role, str) else actor_role.value
        if rbac_role != UserRole.ADMIN:
            raise AuthorizationError(
                f"Only ADMIN can perform strategy rollback (got '{role_label}')"
            )

        with self._storage.lab_session() as session:
            current_row = (
                session.query(StrategyVersionORM)
                .filter(StrategyVersionORM.version_id == version_id)
                .first()
            )
            if current_row is None:
                raise KeyError(f"StrategyVersion '{version_id}' not found")

            current_state = RegistryState(current_row.state)
            if current_state not in (RegistryState.LIVE_CHAMPION, RegistryState.DEGRADED):
                raise StateTransitionError(
                    f"Rollback requires LIVE_CHAMPION or DEGRADED state, got {current_state.value}"
                )

            target_row: StrategyVersionORM | None = None
            if current_row.rollback_parent_version_id:
                target_row = (
                    session.query(StrategyVersionORM)
                    .filter(
                        StrategyVersionORM.version_id
                        == current_row.rollback_parent_version_id
                    )
                    .first()
                )

            if target_row is None:
                # Fallback: locate most recent prior version for same strategy that was ever APPROVED
                candidates = (
                    session.query(StrategyVersionORM)
                    .filter(
                        StrategyVersionORM.strategy_id == current_row.strategy_id,
                        StrategyVersionORM.version_id != current_row.version_id,
                        StrategyVersionORM.state.in_(
                            [RegistryState.APPROVED.value, RegistryState.DEPRECATED.value]
                        ),
                    )
                    .order_by(StrategyVersionORM.created_at_utc.desc())
                    .all()
                )
                if candidates:
                    target_row = candidates[0]

            if target_row is not None:
                # Demote current version to DEPRECATED
                current_row.state = RegistryState.DEPRECATED.value
                session.add(
                    StrategyApprovalORM(
                        approval_id=str(uuid4()),
                        version_id=current_row.version_id,
                        from_state=current_state.value,
                        to_state=RegistryState.DEPRECATED.value,
                        actor=actor,
                        actor_role=role_label,
                        rationale=rationale,
                    )
                )
                prev_target_state = target_row.state
                target_row.state = RegistryState.APPROVED.value
                session.add(
                    StrategyApprovalORM(
                        approval_id=str(uuid4()),
                        version_id=target_row.version_id,
                        from_state=prev_target_state,
                        to_state=RegistryState.APPROVED.value,
                        actor=actor,
                        actor_role=role_label,
                        rationale=f"Restored as APPROVED via rollback from {current_row.version_id}",
                    )
                )
                session.flush()
                restored = _to_version_record(target_row)
            else:
                # If no prior sibling version exists, roll current version back to APPROVED
                current_row.state = RegistryState.APPROVED.value
                session.add(
                    StrategyApprovalORM(
                        approval_id=str(uuid4()),
                        version_id=current_row.version_id,
                        from_state=current_state.value,
                        to_state=RegistryState.APPROVED.value,
                        actor=actor,
                        actor_role=role_label,
                        rationale=rationale,
                    )
                )
                session.flush()
                restored = _to_version_record(current_row)

        self._audit.record(
            actor=actor,
            role=role_label,
            action="REGISTRY_ROLLBACK",
            resource=f"strategy_version:{version_id}",
            details={"restored_version_id": restored.version_id, "state": restored.state.value},
        )
        self._sync_manifest_index()
        return restored

    def verify_manifest_integrity(
        self,
        version_id: str,
        *,
        manifest_path: str | Path | None = None,
    ) -> tuple[bool, str]:
        """Verify config SHA-256 integrity in DB and optionally against an on-disk manifest."""
        rec = self.get_version(version_id)
        recomputed = compute_manifest_sha256(
            strategy_id=rec.strategy_id,
            version=rec.version,
            config_json=rec.config_json,
        )
        if not hmac.compare_digest(recomputed.lower(), rec.config_sha256.lower()):
            return False, "DB config_json SHA-256 does not match stored config_sha256"

        if manifest_path is not None:
            p = Path(manifest_path)
            if not p.is_file():
                return False, f"Manifest file not found: {p}"
            data = json.loads(p.read_text(encoding="utf-8"))
            entries = data.get("approved_manifests", [])
            matched = [e for e in entries if e.get("version_id") == version_id]
            if not matched:
                return False, f"Version {version_id} missing from manifest {p}"
            disk_hash = str(matched[0].get("config_sha256", ""))
            if not hmac.compare_digest(disk_hash.lower(), rec.config_sha256.lower()):
                return False, "On-disk manifest config_sha256 differs from Lab DB"

        return True, "Manifest integrity verified"

    def _sync_manifest_index(self) -> None:
        if self._manifest_index_path is None:
            return
        with self._storage.lab_session() as session:
            approved_rows = (
                session.query(StrategyVersionORM)
                .filter(
                    StrategyVersionORM.state.in_(
                        [RegistryState.APPROVED.value, RegistryState.LIVE_CHAMPION.value]
                    )
                )
                .order_by(StrategyVersionORM.created_at_utc.asc())
                .all()
            )
            champions = [
                r.version_id
                for r in approved_rows
                if r.state == RegistryState.LIVE_CHAMPION.value
            ]
            manifests_out: list[dict[str, Any]] = []
            for r in approved_rows:
                cfg = dict(r.config_json or {})
                symbols, timeframes = _extract_manifest_scope(cfg)
                approval_row = (
                    session.query(StrategyApprovalORM)
                    .filter(
                        StrategyApprovalORM.version_id == r.version_id,
                        StrategyApprovalORM.to_state.in_(
                            [RegistryState.APPROVED.value, RegistryState.LIVE_CHAMPION.value]
                        ),
                    )
                    .order_by(StrategyApprovalORM.decided_at_utc.desc())
                    .first()
                )
                manifest = StrategyManifest(
                    version_id=r.version_id,
                    strategy_id=r.strategy_id,
                    version=r.version,
                    state=RegistryState(r.state),
                    symbols=symbols,
                    timeframes=timeframes,
                    params=cfg,
                    config_sha256="",
                    deployment_verified=deployment_evidence(session, r),
                    approved_by=approval_row.actor if approval_row is not None else None,
                    approved_at_utc=(
                        approval_row.decided_at_utc if approval_row is not None else r.created_at_utc
                    ),
                    notes=f"code_commit={r.code_commit}",
                )
                manifest = manifest.model_copy(
                    update={"config_sha256": manifest.compute_config_sha256()}
                )
                if manifest.deployment_verified:
                    manifest.deployment_digest = manifest.compute_deployment_digest()
                manifests_out.append(manifest.model_dump(mode="json"))

            payload = {
                "schema_version": 1,
                "live_champion_version_id": champions[0] if champions else None,
                "approved_manifests": manifests_out,
            }
        self._manifest_index_path.parent.mkdir(parents=True, exist_ok=True)
        self._manifest_index_path.write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )
