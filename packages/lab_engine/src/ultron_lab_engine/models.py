"""Typed Pydantic schemas for ULTRON Lab Engine."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from ultron_common.enums import OrderSide, RegistryState, UserRole
from ultron_common.schemas import UltronDTO
from ultron_common.time_utils import ensure_utc


class SubprocessRunnerConfig(UltronDTO):
    """Resource-limit configuration for isolated experiment/trial execution."""

    timeout_seconds: int = Field(default=300, ge=1, le=86400)
    max_memory_mb: int = Field(default=2048, ge=64, le=65536)
    use_subprocess: bool = False


class TrialRecord(UltronDTO):
    trial_id: str
    experiment_id: str
    trial_number: int = Field(ge=0)
    params: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    objective_value: float | None = None
    status: Literal["COMPLETED", "FAILED", "TIMEOUT"]
    failure_reason: str = ""
    created_at_utc: datetime

    @field_validator("created_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class ExperimentSummary(UltronDTO):
    experiment_id: str
    name: str
    strategy_id: str
    objective_metric: str
    status: Literal["COMPLETED", "FAILED", "PARTIAL"]
    total_trials: int = Field(ge=0)
    completed_trials: int = Field(ge=0)
    failed_trials: int = Field(ge=0)
    best_trial: TrialRecord | None = None
    trials: list[TrialRecord] = Field(default_factory=list)
    artifact_path: str = ""
    mlflow_run_id: str | None = None


class TradeAttribution(UltronDTO):
    sample_size: int = Field(ge=0)
    net_pnl_acct: float = 0.0
    win_rate_pct: float = 0.0
    expectancy_acct: float = 0.0
    profit_factor: float | None = None
    total_cost_drag_acct: float = 0.0
    by_symbol: dict[str, float] = Field(default_factory=dict)
    by_regime: dict[str, float] = Field(default_factory=dict)
    by_exit_reason: dict[str, int] = Field(default_factory=dict)


class DiagnosisReport(UltronDTO):
    strategy_id: str
    sample_size: int = Field(ge=0)
    min_sample_required: int = Field(default=30, ge=1)
    status: Literal["INSUFFICIENT_SAMPLE", "HEALTHY", "DECAY_DETECTED"]
    reasons: list[str] = Field(default_factory=list)
    attribution: TradeAttribution


class Hypothesis(UltronDTO):
    hypothesis_id: str
    rationale: str
    proposed_params: dict[str, Any] = Field(default_factory=dict)
    regime_filter: list[str] = Field(default_factory=list)
    modifies_risk_limits: bool = False
    modifies_code: bool = False
    modifies_ai_permissions: bool = False


class ValidationGateConfig(UltronDTO):
    min_trades_for_diagnosis: int = Field(default=30, ge=1)
    min_oos_sharpe: float = 0.20
    min_wf_positive_fold_ratio: float = 0.50
    max_pbo: float = 0.50
    min_dsr: float = 0.50
    require_cost_stress_2x: bool = True
    require_holdout_pass: bool = True


class SelfImprovementReport(UltronDTO):
    cycle_id: str
    strategy_id: str
    diagnosis_sample_size: int
    outcome: Literal[
        "INSUFFICIENT_SAMPLE",
        "NO_ACTION_HEALTHY",
        "NO_IMPROVEMENT_JUSTIFIED",
        "CHALLENGER_PENDING_APPROVAL",
    ]
    diagnosis: DiagnosisReport
    hypotheses_tested: list[Hypothesis] = Field(default_factory=list)
    experiment_summary: ExperimentSummary | None = None
    validation_summary: dict[str, Any] = Field(default_factory=dict)
    recommended_version_id: str | None = None
    reasons: list[str] = Field(default_factory=list)


class StrategyVersionRecord(UltronDTO):
    version_id: str
    strategy_id: str
    version: str
    state: RegistryState
    config_json: dict[str, Any]
    config_sha256: str
    code_commit: str
    dataset_provenance: dict[str, Any] = Field(default_factory=dict)
    validation_metrics: dict[str, Any] = Field(default_factory=dict)
    rollback_parent_version_id: str | None = None
    created_at_utc: datetime

    @field_validator("created_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class ApprovalAuditRecord(UltronDTO):
    approval_id: str
    version_id: str
    from_state: RegistryState
    to_state: RegistryState
    actor: str
    actor_role: UserRole | Literal["SYSTEM_LAB"]
    rationale: str
    decided_at_utc: datetime

    @field_validator("decided_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)


class ShadowPositionDTO(UltronDTO):
    shadow_position_id: str
    strategy_id: str
    version_id: str
    symbol: str
    side: OrderSide
    lots: float
    entry_price: float
    exit_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    pnl_acct: float = 0.0
    status: Literal["OPEN", "CLOSED"]
    opened_at_utc: datetime
    closed_at_utc: datetime | None = None

    @field_validator("opened_at_utc", mode="before")
    @classmethod
    def _norm_open(cls, v: Any) -> datetime:
        return ensure_utc(v)

    @field_validator("closed_at_utc", mode="before")
    @classmethod
    def _norm_close(cls, v: Any) -> datetime | None:
        return None if v is None else ensure_utc(v)


class ShadowEvaluationDTO(UltronDTO):
    evaluation_id: str
    version_id: str
    champion_version_id: str | None = None
    trades_count: int = 0
    net_pnl_acct: float = 0.0
    sharpe_ratio: float | None = None
    max_drawdown_pct: float = 0.0
    recommendation: Literal["CONTINUE_SHADOW", "READY_FOR_APPROVAL", "REJECT_CHALLENGER"]
    evaluated_at_utc: datetime

    @field_validator("evaluated_at_utc", mode="before")
    @classmethod
    def _norm_dt(cls, v: Any) -> datetime:
        return ensure_utc(v)
