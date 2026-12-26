"""All 10 independently researched RESEARCH_ONLY candidate strategy families."""

from ultron_strategies.base import StrategyPlugin
from ultron_strategies.candidates.donchian_breakout import DonchianBreakoutStrategy
from ultron_strategies.candidates.fx_carry_rate_diff import FxCarryRateDiffStrategy
from ultron_strategies.candidates.fx_relative_strength import FxRelativeStrengthStrategy
from ultron_strategies.candidates.gold_macro_trend import GoldMacroTrendStrategy
from ultron_strategies.candidates.liquidity_sweep_structure import (
    LiquiditySweepStructureStrategy,
)
from ultron_strategies.candidates.london_session_breakout import (
    LondonSessionBreakoutStrategy,
)
from ultron_strategies.candidates.ma_trend_following import MaTrendFollowingStrategy
from ultron_strategies.candidates.stat_mean_reversion import StatMeanReversionStrategy
from ultron_strategies.candidates.ts_momentum import TsMomentumStrategy
from ultron_strategies.candidates.vol_expansion_breakout import (
    VolExpansionBreakoutStrategy,
)

ALL_CANDIDATE_STRATEGY_CLASSES: tuple[type[StrategyPlugin], ...] = (
    TsMomentumStrategy,
    MaTrendFollowingStrategy,
    DonchianBreakoutStrategy,
    StatMeanReversionStrategy,
    VolExpansionBreakoutStrategy,
    LondonSessionBreakoutStrategy,
    FxCarryRateDiffStrategy,
    FxRelativeStrengthStrategy,
    LiquiditySweepStructureStrategy,
    GoldMacroTrendStrategy,
)

CANDIDATE_STRATEGY_IDS: tuple[str, ...] = tuple(
    cls.strategy_id for cls in ALL_CANDIDATE_STRATEGY_CLASSES
)


def build_candidate_strategy_registry() -> dict[str, StrategyPlugin]:
    """Instantiate all 10 RESEARCH_ONLY candidate strategy plugins."""
    return {cls.strategy_id: cls() for cls in ALL_CANDIDATE_STRATEGY_CLASSES}


__all__ = [
    "ALL_CANDIDATE_STRATEGY_CLASSES",
    "CANDIDATE_STRATEGY_IDS",
    "DonchianBreakoutStrategy",
    "FxCarryRateDiffStrategy",
    "FxRelativeStrengthStrategy",
    "GoldMacroTrendStrategy",
    "LiquiditySweepStructureStrategy",
    "LondonSessionBreakoutStrategy",
    "MaTrendFollowingStrategy",
    "StatMeanReversionStrategy",
    "TsMomentumStrategy",
    "VolExpansionBreakoutStrategy",
    "build_candidate_strategy_registry",
]
