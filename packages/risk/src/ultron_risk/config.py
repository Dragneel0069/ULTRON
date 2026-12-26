"""Conservative risk configuration models and YAML loader."""

from pathlib import Path
from typing import Any

from pydantic import Field

from ultron_common.config import load_yaml_config
from ultron_common.enums import AssetClass
from ultron_common.schemas import UltronDTO


class TradeLimitsConfig(UltronDTO):
    max_risk_per_trade_pct: float = Field(default=0.50, gt=0.0, le=5.0)
    require_stop_loss: bool = True
    min_stop_ticks: int = Field(default=10, ge=1)
    min_stop_distance: float = Field(default=0.0, ge=0.0)
    max_stop_distance_pct: float = Field(default=2.50, gt=0.0, le=25.0)
    max_spread_pips: dict[str, float] = Field(
        default_factory=lambda: {
            AssetClass.FOREX.value: 4.0,
            AssetClass.GOLD.value: 8.0,
        }
    )
    max_spread_atr_ratio: float = Field(default=0.30, gt=0.0, le=2.0)
    max_slippage_pips: float = Field(default=2.0, ge=0.0, le=50.0)
    allow_duplicate_signal_fingerprint: bool = False


class PortfolioLimitsConfig(UltronDTO):
    max_aggregate_open_risk_pct: float = Field(default=2.00, gt=0.0, le=20.0)
    daily_loss_limit_pct: float = Field(default=2.00, gt=0.0, le=20.0)
    weekly_loss_limit_pct: float = Field(default=4.50, gt=0.0, le=35.0)
    max_drawdown_halt_pct: float = Field(default=8.00, gt=0.0, le=50.0)
    max_simultaneous_positions: int = Field(default=5, ge=1, le=100)
    max_positions_per_symbol: int = Field(default=1, ge=1, le=20)
    max_currency_exposure_pct: float = Field(default=1.50, gt=0.0, le=25.0)
    max_correlated_cluster_risk_pct: float = Field(default=1.50, gt=0.0, le=25.0)
    correlated_clusters: dict[str, list[str]] = Field(
        default_factory=lambda: {"USD_XAU_CLUSTER": ["USD", "XAU"]}
    )
    max_leverage: float = Field(default=15.0, gt=0.0, le=100.0)
    max_consecutive_losses: int = Field(default=4, ge=1, le=50)


class OperationalLimitsConfig(UltronDTO):
    max_quote_age_sec: float = Field(default=15.0, gt=0.0)
    max_bar_age_sec: float = Field(default=120.0, gt=0.0)
    require_broker_connected: bool = True
    abnormal_volatility_atr_mult: float = Field(default=3.5, gt=0.5)
    enforce_calendar_blackout: bool = True
    calendar_blackout_pre_minutes: int = Field(default=30, ge=0)
    calendar_blackout_post_minutes: int = Field(default=30, ge=0)
    freeze_on_reconciliation_required: bool = True


class ProhibitedPracticesConfig(UltronDTO):
    forbid_martingale: bool = True
    forbid_unlimited_averaging_down: bool = True
    forbid_unbounded_grids: bool = True
    forbid_post_loss_risk_escalation: bool = True
    forbid_stop_loss_removal: bool = True
    forbid_autonomous_risk_limit_modification: bool = True
    max_grid_positions_per_symbol: int = Field(default=1, ge=1)
    max_averaging_down_adds: int = Field(default=0, ge=0)


class RiskConfig(UltronDTO):
    """Conservative paper-first RiskConfig outside AI/LLM control."""

    profile_name: str = "paper_conservative"
    live_execution_allowed: bool = False
    account_currency: str = "USD"
    trade_limits: TradeLimitsConfig = Field(default_factory=TradeLimitsConfig)
    portfolio_limits: PortfolioLimitsConfig = Field(default_factory=PortfolioLimitsConfig)
    operational_limits: OperationalLimitsConfig = Field(default_factory=OperationalLimitsConfig)
    prohibited_practices: ProhibitedPracticesConfig = Field(
        default_factory=ProhibitedPracticesConfig
    )

    def max_spread_for_asset(self, asset_class: AssetClass) -> float:
        return float(self.trade_limits.max_spread_pips.get(asset_class.value, 4.0))


def load_risk_config(path: str | Path = "configs/risk.paper.yaml") -> RiskConfig:
    """Load RiskConfig from YAML, falling back to conservative defaults if path absent."""
    file_path = Path(path)
    if not file_path.exists():
        return RiskConfig()
    raw: dict[str, Any] = load_yaml_config(file_path)
    return RiskConfig(**raw)
