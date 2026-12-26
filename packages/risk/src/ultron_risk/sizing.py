"""Tick-value-aware position sizing and account currency conversion."""

import math
from collections.abc import Mapping

from ultron_common.enums import OrderSide
from ultron_common.errors import RiskVetoError, UniverseValidationError
from ultron_common.schemas import FxRateLookup, UltronDTO
from ultron_universe import InstrumentSpec, convert_amount, solve_conversion_rate


class PositionSizeResult(UltronDTO):
    approved_lots: float
    raw_lots: float
    stop_distance_price: float
    stop_distance_ticks: float
    tick_value_acct: float
    estimated_commission_acct: float
    estimated_risk_acct: float
    estimated_risk_pct: float
    notional_acct: float
    required_margin_acct: float
    effective_leverage: float
    quote_to_acct_rate: float


def _augment_fx_rates(
    fx_rates: FxRateLookup | Mapping[str, float] | None,
    spec: InstrumentSpec,
    entry_price: float,
) -> dict[str, float]:
    rates: dict[str, float] = {}
    if isinstance(fx_rates, FxRateLookup):
        rates.update(fx_rates.rates)
    elif fx_rates is not None:
        rates.update({str(k): float(v) for k, v in fx_rates.items()})
    if spec.canonical_symbol not in rates and entry_price > 0:
        rates[spec.canonical_symbol] = float(entry_price)
    return rates


def compute_position_size(
    *,
    equity_acct: float,
    free_margin_acct: float,
    risk_pct: float,
    entry_price: float,
    stop_loss: float,
    side: OrderSide,
    spec: InstrumentSpec,
    fx_rates: FxRateLookup | Mapping[str, float] | None = None,
    account_currency: str = "USD",
    account_leverage: float = 30.0,
    max_leverage_cap: float = 15.0,
    requested_lots: float | None = None,
    estimated_commission_acct: float | None = None,
) -> PositionSizeResult:
    """Compute exact tick-value position size with currency conversion and margin validation.

    Formula:
      D_ticks = |P_entry - P_sl| / tick_size
      V_tick_acct = tick_value_quote * FX(quote -> acct)
      L_raw = (E * r - C_est) / (D_ticks * V_tick_acct)
    Rounded DOWN to spec.lot_step. Rejects if < min_lot or required_margin > free_margin.
    """
    for val_name, val in (
        ("equity_acct", equity_acct),
        ("free_margin_acct", free_margin_acct),
        ("risk_pct", risk_pct),
        ("entry_price", entry_price),
        ("stop_loss", stop_loss),
        ("account_leverage", account_leverage),
        ("max_leverage_cap", max_leverage_cap),
    ):
        if not math.isfinite(val) or val <= 0:
            raise RiskVetoError(f"Invalid positive finite input '{val_name}': {val}")

    if side == OrderSide.BUY and stop_loss >= entry_price:
        raise RiskVetoError("BUY stop_loss must be strictly below entry_price")
    if side == OrderSide.SELL and stop_loss <= entry_price:
        raise RiskVetoError("SELL stop_loss must be strictly above entry_price")

    augmented_rates = _augment_fx_rates(fx_rates, spec, entry_price)
    try:
        quote_to_acct_rate, _ = solve_conversion_rate(
            spec.quote_currency, account_currency, augmented_rates
        )
    except UniverseValidationError as exc:
        raise RiskVetoError(
            f"Missing FX conversion path from {spec.quote_currency} to {account_currency}"
        ) from exc

    stop_distance_price = abs(entry_price - stop_loss)
    stop_distance_ticks = stop_distance_price / spec.tick_size
    if not math.isfinite(stop_distance_ticks) or stop_distance_ticks <= 0:
        raise RiskVetoError("Stop distance in ticks must be positive")

    tick_value_acct = spec.tick_value_quote * quote_to_acct_rate
    risk_budget_acct = equity_acct * (risk_pct / 100.0)

    # Round-trip commission per lot converted into account currency
    comm_per_lot_acct = convert_amount(
        spec.commission_per_lot, spec.quote_currency, account_currency, augmented_rates
    )
    if estimated_commission_acct is not None:
        if not math.isfinite(estimated_commission_acct) or estimated_commission_acct < 0:
            raise RiskVetoError("estimated_commission_acct must be finite and >= 0")
        c_est = estimated_commission_acct
        denominator = stop_distance_ticks * tick_value_acct
        raw_lots = (risk_budget_acct - c_est) / denominator
    else:
        # Solve L * (D_ticks * V_tick_acct + comm_per_lot_acct) = E * r
        denominator = stop_distance_ticks * tick_value_acct + comm_per_lot_acct
        raw_lots = risk_budget_acct / denominator
        c_est = max(0.0, raw_lots) * comm_per_lot_acct

    if not math.isfinite(raw_lots) or raw_lots <= 0:
        raise RiskVetoError(
            "Risk budget is insufficient to cover estimated trading costs and stop distance"
        )

    candidate_lots = raw_lots if requested_lots is None else min(raw_lots, requested_lots)
    approved_lots = spec.normalize_lot(candidate_lots)
    if approved_lots < spec.min_lot:
        raise RiskVetoError(
            f"Computed size {candidate_lots:.4f} lots is below min_lot {spec.min_lot}"
        )

    final_commission_acct = (
        c_est if estimated_commission_acct is not None else approved_lots * comm_per_lot_acct
    )
    estimated_risk_acct = (
        approved_lots * stop_distance_ticks * tick_value_acct + final_commission_acct
    )
    estimated_risk_pct = (estimated_risk_acct / equity_acct) * 100.0

    notional_quote = approved_lots * spec.contract_size * entry_price
    notional_acct = notional_quote * quote_to_acct_rate
    spec_leverage = 1.0 / spec.margin_rate
    effective_leverage = min(account_leverage, spec_leverage, max_leverage_cap)
    required_margin_acct = notional_acct / effective_leverage

    if required_margin_acct > free_margin_acct:
        raise RiskVetoError(
            f"Required margin {required_margin_acct:.2f} {account_currency} exceeds "
            f"free margin {free_margin_acct:.2f} {account_currency}"
        )

    return PositionSizeResult(
        approved_lots=approved_lots,
        raw_lots=raw_lots,
        stop_distance_price=stop_distance_price,
        stop_distance_ticks=stop_distance_ticks,
        tick_value_acct=tick_value_acct,
        estimated_commission_acct=final_commission_acct,
        estimated_risk_acct=estimated_risk_acct,
        estimated_risk_pct=estimated_risk_pct,
        notional_acct=notional_acct,
        required_margin_acct=required_margin_acct,
        effective_leverage=effective_leverage,
        quote_to_acct_rate=quote_to_acct_rate,
    )
