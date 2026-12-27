"""Resolve broker-specific names using verified currency and contract metadata."""

import math
from typing import Any

from fastapi import HTTPException

from ultron_universe import default_universe
from ultron_universe.instruments import InstrumentSpec


def match_symbol(info: Any, spec: InstrumentSpec) -> bool:
    """Accept spot FX/gold or matching leveraged CFD metadata, excluding custom/dated contracts."""
    return (
        bool(info.visible)
        and not bool(getattr(info, "custom", False))
        and not int(getattr(info, "expiration_time", 0))
        and getattr(info, "trade_calc_mode", None) in {0, 2, 4, 5}
        and str(getattr(info, "currency_base", "")).upper() == spec.base_currency
        and str(getattr(info, "currency_profit", "")).upper() == spec.quote_currency
    )


def discover_symbols(terminal: Any) -> tuple[dict[str, list[Any]], list[str]]:
    watch = terminal.symbols_get()
    if watch is None:
        raise HTTPException(503, "MT5 Market Watch unavailable")
    visible = [info for info in watch if info.visible]
    matched: dict[str, list[Any]] = {}
    accepted: set[str] = set()
    for spec in default_universe().all_specs():
        options = [info for info in visible if match_symbol(info, spec)]
        if options:
            # Prefer configured exact names, followed by other metadata-verified variants.
            preferred = spec.broker_symbol("mt5")
            options.sort(key=lambda info: (info.name != preferred, str(info.name).casefold()))
            matched[spec.canonical_symbol] = options
            accepted.update(str(info.name) for info in options)
    return matched, sorted(str(info.name) for info in visible if str(info.name) not in accepted)


def resolve_symbol(terminal: Any, spec: InstrumentSpec, broker_symbol: str | None = None) -> Any:
    matched, _excluded = discover_symbols(terminal)
    options = matched.get(spec.canonical_symbol, [])
    if broker_symbol:
        choice = next((info for info in options if str(info.name) == broker_symbol), None)
        if choice is None:
            raise HTTPException(404, "Selected broker symbol is absent or incompatible")
        return choice
    if not options:
        raise HTTPException(404, "Add the supported instrument to MT5 Market Watch")
    preferred = spec.broker_symbol("mt5")
    exact = next((info for info in options if str(info.name) == preferred), None)
    if exact is not None:
        return exact
    if len(options) == 1:
        return options[0]
    raise HTTPException(409, "Select a broker symbol variant for this instrument")


def broker_spec(info: Any) -> dict[str, Any]:
    def number(name: str) -> float | None:
        value = getattr(info, name, None)
        if isinstance(value, (float, int)) and math.isfinite(value):
            return float(value)
        return None

    digits = int(info.digits)
    if not 0 <= digits <= 12:
        raise HTTPException(503, "Broker display precision is unsupported")
    return {
        "broker_symbol": str(info.name),
        "digits": digits,
        "point": number("point"),
        "tick_size": number("trade_tick_size"),
        "contract_size": number("trade_contract_size"),
        "volume_min": number("volume_min"),
        "volume_max": number("volume_max"),
        "volume_step": number("volume_step"),
        "swap_long": number("swap_long"),
        "swap_short": number("swap_short"),
        "swap_mode": getattr(info, "swap_mode", None),
    }
