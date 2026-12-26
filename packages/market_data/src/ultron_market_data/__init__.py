"""ULTRON market data engine: unified adapters, replay, point-in-time macro/calendar, and quality."""

from ultron_market_data.external_adapters import (
    CentralBankRateAdapter,
    DukascopyAdapter,
    EconomicCalendarAdapter,
    FredMacroAdapter,
    MT5DataAdapter,
    OandaDataAdapter,
)
from ultron_market_data.local_adapters import (
    CSVMarketDataAdapter,
    DeterministicReplayEngine,
    LocalCalendarAndMacroAdapter,
    ParquetMarketDataAdapter,
    ReplayStepFrame,
)
from ultron_market_data.protocol import (
    AdapterRegistry,
    CalendarAndMacroAdapter,
    MarketDataAdapter,
    build_dataset_manifest,
)
from ultron_market_data.quality import MarketDataQualityAuditor
from ultron_market_data.reconnect import (
    ReconnectManager,
    ReconnectState,
    resolve_feed_state,
    validate_feed_for_mode,
)

__all__ = [
    "AdapterRegistry",
    "CSVMarketDataAdapter",
    "CalendarAndMacroAdapter",
    "CentralBankRateAdapter",
    "DeterministicReplayEngine",
    "DukascopyAdapter",
    "EconomicCalendarAdapter",
    "FredMacroAdapter",
    "LocalCalendarAndMacroAdapter",
    "MT5DataAdapter",
    "MarketDataAdapter",
    "MarketDataQualityAuditor",
    "OandaDataAdapter",
    "ParquetMarketDataAdapter",
    "ReconnectManager",
    "ReconnectState",
    "ReplayStepFrame",
    "build_dataset_manifest",
    "resolve_feed_state",
    "validate_feed_for_mode",
]
