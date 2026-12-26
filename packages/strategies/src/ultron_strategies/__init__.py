"""ULTRON Strategies: Plugin framework, manifest loader, 10 candidate strategies, and signal arbitration."""

from ultron_strategies.arbitration import (
    ArbitrationBatchResult,
    CorrelationClusterRecord,
    SignalArbitrator,
    SymbolArbitrationOutcome,
    pairwise_pearson_correlation,
    validate_signal_invariants,
)
from ultron_strategies.base import (
    StrategyMarketContext,
    StrategyPlugin,
    signal_fingerprint,
)
from ultron_strategies.candidates import (
    ALL_CANDIDATE_STRATEGY_CLASSES,
    CANDIDATE_STRATEGY_IDS,
    DonchianBreakoutStrategy,
    FxCarryRateDiffStrategy,
    FxRelativeStrengthStrategy,
    GoldMacroTrendStrategy,
    LiquiditySweepStructureStrategy,
    LondonSessionBreakoutStrategy,
    MaTrendFollowingStrategy,
    StatMeanReversionStrategy,
    TsMomentumStrategy,
    VolExpansionBreakoutStrategy,
    build_candidate_strategy_registry,
)
from ultron_strategies.manifest import ManifestIndexReport, StrategyManifest
from ultron_strategies.registry_loader import ApprovedManifestLoader

__all__ = [
    "ALL_CANDIDATE_STRATEGY_CLASSES",
    "ApprovedManifestLoader",
    "ArbitrationBatchResult",
    "CANDIDATE_STRATEGY_IDS",
    "CorrelationClusterRecord",
    "DonchianBreakoutStrategy",
    "FxCarryRateDiffStrategy",
    "FxRelativeStrengthStrategy",
    "GoldMacroTrendStrategy",
    "LiquiditySweepStructureStrategy",
    "LondonSessionBreakoutStrategy",
    "MaTrendFollowingStrategy",
    "ManifestIndexReport",
    "SignalArbitrator",
    "StatMeanReversionStrategy",
    "StrategyManifest",
    "StrategyMarketContext",
    "StrategyPlugin",
    "SymbolArbitrationOutcome",
    "TsMomentumStrategy",
    "VolExpansionBreakoutStrategy",
    "build_candidate_strategy_registry",
    "pairwise_pearson_correlation",
    "signal_fingerprint",
    "validate_signal_invariants",
]
