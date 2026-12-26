"""Closed-scope Forex & Gold instrument specifications and universe validation."""

import math
import re
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator, model_validator

from ultron_common.config import load_yaml_config
from ultron_common.enums import AssetClass, SwapCalcMode
from ultron_common.errors import UniverseValidationError
from ultron_common.schemas import UltronDTO

DEFAULT_FOREX_MAJORS_CROSSES: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCHF",
    "USDCAD",
    "AUDUSD",
    "NZDUSD",
    "EURJPY",
    "GBPJPY",
    "EURGBP",
    "AUDJPY",
)
DEFAULT_UNIVERSE_SYMBOLS: tuple[str, ...] = ("XAUUSD", *DEFAULT_FOREX_MAJORS_CROSSES)

ALLOWED_FIAT_CURRENCIES: frozenset[str] = frozenset(
    {
        "USD",
        "EUR",
        "GBP",
        "JPY",
        "CHF",
        "CAD",
        "AUD",
        "NZD",
        "SEK",
        "NOK",
        "DKK",
        "SGD",
        "HKD",
        "CNH",
        "CNY",
        "ZAR",
        "MXN",
        "TRY",
        "PLN",
        "CZK",
        "HUF",
        "INR",
        "BRL",
        "THB",
        "ILS",
    }
)

FORBIDDEN_METAL_PREFIXES: frozenset[str] = frozenset({"XAG", "XPT", "XPD"})
FORBIDDEN_ASSET_TOKENS: frozenset[str] = frozenset(
    {
        "BTC",
        "ETH",
        "LTC",
        "XRP",
        "SOL",
        "ADA",
        "DOGE",
        "BNB",
        "AVAX",
        "USDT",
        "USDC",
        "XAG",
        "XPT",
        "XPD",
        "WTI",
        "BRENT",
        "USOIL",
        "UKOIL",
        "NGAS",
        "SPX",
        "NDX",
        "US30",
        "US500",
        "NAS100",
        "GER40",
        "UK100",
        "NIFTY",
        "BANKNIFTY",
        "BOND",
        "ZB",
        "ZN",
        "AAPL",
        "MSFT",
        "NVDA",
        "AMD",
        "INTC",
        "TSLA",
    }
)

_PAIR_RE = re.compile(r"^([A-Z]{3})[/_-]?([A-Z]{3})$")


def parse_and_validate_pair(
    symbol: str,
    allowed_fiat: frozenset[str] = ALLOWED_FIAT_CURRENCIES,
) -> tuple[str, str, AssetClass, str]:
    """Validate a symbol strictly within the exclusive Gold (XAU) + ISO-4217 Forex universe.

    Returns (base_currency, quote_currency, asset_class, canonical_symbol).
    Raises UniverseValidationError for crypto, equities, indices, XAG/XPT/XPD, oil, bonds, options.
    """
    raw = symbol.strip().upper()
    if not raw:
        raise UniverseValidationError("Instrument symbol cannot be empty")

    # Reject option/future suffixes or forbidden asset tokens immediately
    if any(ch.isdigit() for ch in raw) and any(
        tok in raw for tok in ("US30", "US500", "NAS100", "GER40", "UK100", "SPX", "NIFTY")
    ):
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: indices/CFDs are outside ULTRON Forex+Gold scope"
        )
    if re.search(r"(?:\d{6}[CP]\d+|CALL|PUT|FUT)", raw):
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: options/futures are outside ULTRON Forex+Gold scope"
        )

    cleaned = re.sub(r"[/_-]", "", raw)
    if raw in FORBIDDEN_ASSET_TOKENS or cleaned in FORBIDDEN_ASSET_TOKENS:
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: outside ULTRON Forex+Gold scope"
        )

    match = _PAIR_RE.fullmatch(raw)
    if not match:
        for forbidden in FORBIDDEN_ASSET_TOKENS:
            if forbidden in cleaned:
                raise UniverseValidationError(
                    f"Instrument '{symbol}' rejected: '{forbidden}' is outside ULTRON Forex+Gold scope"
                )
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: must be a 6-letter Gold/Forex pair (e.g. XAUUSD, EURUSD)"
        )

    base, quote = match.group(1), match.group(2)
    if base in FORBIDDEN_METAL_PREFIXES or quote in FORBIDDEN_METAL_PREFIXES:
        metal = base if base in FORBIDDEN_METAL_PREFIXES else quote
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: non-Gold precious metal '{metal}' is excluded"
        )
    if base in FORBIDDEN_ASSET_TOKENS or quote in FORBIDDEN_ASSET_TOKENS:
        bad = base if base in FORBIDDEN_ASSET_TOKENS else quote
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: '{bad}' is outside ULTRON Forex+Gold scope"
        )
    if base == quote:
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: base and quote currencies cannot be identical"
        )
    if quote == "XAU":
        raise UniverseValidationError(
            f"Instrument '{symbol}' rejected: XAU must be the base currency (e.g. XAUUSD)"
        )
    if base == "XAU":
        if quote not in allowed_fiat:
            raise UniverseValidationError(
                f"Instrument '{symbol}' rejected: unsupported Gold quote currency '{quote}'"
            )
        return base, quote, AssetClass.GOLD, f"{base}{quote}"

    if base in allowed_fiat and quote in allowed_fiat:
        return base, quote, AssetClass.FOREX, f"{base}{quote}"

    raise UniverseValidationError(
        f"Instrument '{symbol}' rejected: unrecognized currency leg ({base}/{quote})"
    )


class InstrumentSpec(UltronDTO):
    """Full contract and trading specification for a Forex pair or XAUUSD."""

    canonical_symbol: str
    base_currency: str
    quote_currency: str
    asset_class: AssetClass
    pip_size: float = Field(gt=0)
    tick_size: float = Field(gt=0)
    tick_value_quote: float = Field(gt=0)
    contract_size: float = Field(gt=0)
    min_lot: float = Field(gt=0)
    max_lot: float = Field(gt=0)
    lot_step: float = Field(gt=0)
    margin_rate: float = Field(gt=0, le=1.0)
    default_spread_pips: float = Field(ge=0)
    commission_per_lot: float = Field(ge=0)
    swap_long_points: float = 0.0
    swap_short_points: float = 0.0
    swap_calc_mode: SwapCalcMode = SwapCalcMode.POINTS
    rollover_time_utc: str = "22:00:00"
    triple_swap_day: str = "WEDNESDAY"
    trading_hours_utc: str = "Sun 22:00 - Fri 22:00 UTC"
    broker_symbol_map: dict[str, str] = Field(default_factory=dict)

    @field_validator("canonical_symbol", "base_currency", "quote_currency")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="after")
    def _validate_spec(self) -> "InstrumentSpec":
        base, quote, asset_class, canonical = parse_and_validate_pair(self.canonical_symbol)
        if base != self.base_currency or quote != self.quote_currency:
            raise ValueError(
                f"Currency mismatch for {self.canonical_symbol}: "
                f"expected {base}/{quote}, got {self.base_currency}/{self.quote_currency}"
            )
        if asset_class != self.asset_class:
            raise ValueError(
                f"AssetClass mismatch for {self.canonical_symbol}: expected {asset_class}"
            )
        self.canonical_symbol = canonical
        if self.max_lot < self.min_lot:
            raise ValueError("max_lot must be >= min_lot")
        if self.tick_size > self.pip_size:
            raise ValueError("tick_size must be <= pip_size")
        return self

    def normalize_lot(self, raw_lots: float) -> float:
        """Round lots DOWN to the nearest lot_step; return 0.0 if below min_lot."""
        if not math.isfinite(raw_lots) or raw_lots <= 0:
            return 0.0
        capped = min(raw_lots, self.max_lot)
        steps = math.floor((capped + 1e-12) / self.lot_step)
        rounded = round(steps * self.lot_step, 8)
        if rounded < self.min_lot:
            return 0.0
        return rounded

    def round_price(self, price: float) -> float:
        """Round price to nearest tick_size."""
        steps = round(price / self.tick_size)
        return round(steps * self.tick_size, 8)

    def pip_value_quote(self, lots: float = 1.0) -> float:
        """Quote-currency PnL per 1 pip movement for `lots`."""
        ticks_per_pip = self.pip_size / self.tick_size
        return self.tick_value_quote * ticks_per_pip * lots

    def broker_symbol(self, adapter_name: str) -> str:
        """Return broker-specific symbol string, falling back to canonical_symbol."""
        return self.broker_symbol_map.get(adapter_name.lower(), self.canonical_symbol)


class UniverseRegistry:
    """In-memory validated universe catalog for Forex + Gold instruments."""

    def __init__(
        self,
        specs: list[InstrumentSpec],
        *,
        allowed_fiat: frozenset[str] = ALLOWED_FIAT_CURRENCIES,
    ) -> None:
        self.allowed_fiat = allowed_fiat
        self._by_symbol: dict[str, InstrumentSpec] = {}
        for spec in specs:
            parse_and_validate_pair(spec.canonical_symbol, allowed_fiat=self.allowed_fiat)
            self._by_symbol[spec.canonical_symbol] = spec

    def get(self, symbol: str) -> InstrumentSpec:
        _, _, _, canonical = parse_and_validate_pair(symbol, allowed_fiat=self.allowed_fiat)
        if canonical not in self._by_symbol:
            raise UniverseValidationError(
                f"Instrument '{canonical}' is valid FX/Gold format but not registered in universe"
            )
        return self._by_symbol[canonical]

    def contains(self, symbol: str) -> bool:
        try:
            self.get(symbol)
            return True
        except UniverseValidationError:
            return False

    def register(self, spec: InstrumentSpec) -> None:
        parse_and_validate_pair(spec.canonical_symbol, allowed_fiat=self.allowed_fiat)
        self._by_symbol[spec.canonical_symbol] = spec

    def list_symbols(self) -> list[str]:
        return list(self._by_symbol.keys())

    def all_specs(self) -> list[InstrumentSpec]:
        return list(self._by_symbol.values())

    def filter_by_asset_class(self, asset_class: AssetClass) -> list[InstrumentSpec]:
        return [s for s in self._by_symbol.values() if s.asset_class == asset_class]


def load_universe_from_yaml(path: str | Path = "configs/universe.yaml") -> UniverseRegistry:
    """Load and strictly validate UniverseRegistry from YAML configuration."""
    raw: dict[str, Any] = load_yaml_config(path)
    fiat_list = raw.get("allowed_fiat_currencies")
    allowed_fiat = (
        frozenset(str(c).strip().upper() for c in fiat_list)
        if fiat_list
        else ALLOWED_FIAT_CURRENCIES
    )
    metals = raw.get("allowed_precious_metals")
    if metals is not None:
        metal_set = {str(m).strip().upper() for m in metals}
        if not metal_set.issubset({"XAU"}):
            raise UniverseValidationError(
                f"Unsupported precious metals in universe config: {sorted(metal_set - {'XAU'})}"
            )

    specs: list[InstrumentSpec] = []
    for item in raw.get("instruments", []):
        spec = InstrumentSpec(**item)
        parse_and_validate_pair(spec.canonical_symbol, allowed_fiat=allowed_fiat)
        specs.append(spec)
    return UniverseRegistry(specs, allowed_fiat=allowed_fiat)


def default_universe() -> UniverseRegistry:
    """Return the built-in 12-instrument XAUUSD + FX Majors/Crosses universe."""
    default_yaml = Path("configs/universe.yaml")
    if default_yaml.exists():
        return load_universe_from_yaml(default_yaml)

    specs = [
        InstrumentSpec(
            canonical_symbol="XAUUSD",
            base_currency="XAU",
            quote_currency="USD",
            asset_class=AssetClass.GOLD,
            pip_size=0.10,
            tick_size=0.01,
            tick_value_quote=1.0,
            contract_size=100.0,
            min_lot=0.01,
            max_lot=50.0,
            lot_step=0.01,
            margin_rate=0.05,
            default_spread_pips=2.5,
            commission_per_lot=3.5,
            swap_long_points=-18.5,
            swap_short_points=6.2,
            broker_symbol_map={"oanda": "XAU_USD", "mt5": "XAUUSD", "paper": "XAUUSD"},
        )
    ]
    for sym in DEFAULT_FOREX_MAJORS_CROSSES:
        base, quote = sym[:3], sym[3:]
        is_jpy = quote == "JPY"
        specs.append(
            InstrumentSpec(
                canonical_symbol=sym,
                base_currency=base,
                quote_currency=quote,
                asset_class=AssetClass.FOREX,
                pip_size=0.01 if is_jpy else 0.0001,
                tick_size=0.001 if is_jpy else 0.00001,
                tick_value_quote=100.0 if is_jpy else 1.0,
                contract_size=100000.0,
                min_lot=0.01,
                max_lot=100.0,
                lot_step=0.01,
                margin_rate=0.0333,
                default_spread_pips=1.2,
                commission_per_lot=3.5,
                broker_symbol_map={
                    "oanda": f"{base}_{quote}",
                    "mt5": sym,
                    "paper": sym,
                },
            )
        )
    return UniverseRegistry(specs)
