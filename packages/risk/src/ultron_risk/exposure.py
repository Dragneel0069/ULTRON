"""Currency-level exposure and joint USD + XAU correlated cluster decomposition."""

from collections import defaultdict
from collections.abc import Mapping, Sequence

from ultron_common.enums import OrderSide
from ultron_common.schemas import FxRateLookup, PositionRecord, UltronDTO
from ultron_universe import UniverseRegistry, solve_conversion_rate


class ExposureBreakdown(UltronDTO):
    total_open_risk_acct: float = 0.0
    total_open_risk_pct: float = 0.0
    total_notional_acct: float = 0.0
    portfolio_leverage: float = 0.0
    currency_risk_pct: dict[str, float] = {}
    signed_currency_risk_pct: dict[str, float] = {}
    cluster_risk_pct: dict[str, float] = {}


def decompose_position_currencies(
    *,
    symbol: str,
    side: OrderSide,
    risk_acct: float,
    notional_acct: float,
    equity_acct: float,
    universe: UniverseRegistry,
) -> tuple[dict[str, float], float]:
    """Decompose a Forex or Gold position into signed base/quote currency risk (% of equity).

    Convention:
      - BUY EURUSD risks EUR strengthening vs USD weakening:
        EUR signed risk = +risk_pct, USD signed risk = -risk_pct.
      - BUY XAUUSD risks XAU long (+risk_pct) and USD short (-risk_pct).
    """
    spec = universe.get(symbol)
    pct = (risk_acct / equity_acct) * 100.0 if equity_acct > 0 else 0.0
    sign = 1.0 if side == OrderSide.BUY else -1.0
    signed = {
        spec.base_currency: sign * pct,
        spec.quote_currency: -sign * pct,
    }
    return signed, notional_acct


def compute_portfolio_exposure(
    *,
    open_positions: Sequence[PositionRecord],
    equity_acct: float,
    universe: UniverseRegistry,
    fx_rates: FxRateLookup | Mapping[str, float] | None = None,
    account_currency: str = "USD",
    correlated_clusters: Mapping[str, Sequence[str]] | None = None,
    proposed_symbol: str | None = None,
    proposed_side: OrderSide | None = None,
    proposed_risk_acct: float = 0.0,
    proposed_notional_acct: float = 0.0,
) -> ExposureBreakdown:
    """Compute aggregate open risk, per-currency signed/gross risk, leverage, and cluster exposure."""
    if equity_acct <= 0:
        return ExposureBreakdown()

    clusters = dict(correlated_clusters or {"USD_XAU_CLUSTER": ["USD", "XAU"]})
    signed_ccy_risk: dict[str, float] = defaultdict(float)
    gross_ccy_risk: dict[str, float] = defaultdict(float)
    total_risk_acct = 0.0
    total_notional_acct = 0.0

    for pos in open_positions:
        spec = universe.get(pos.symbol)
        risk_acct = float(pos.risk_amount_acct)
        if risk_acct <= 0 and pos.stop_loss is not None and pos.stop_loss > 0:
            # Estimate open risk from SL distance if not explicitly populated
            ticks = abs(pos.entry_price - pos.stop_loss) / spec.tick_size
            rates = dict(fx_rates.rates if isinstance(fx_rates, FxRateLookup) else (fx_rates or {}))
            if spec.canonical_symbol not in rates:
                rates[spec.canonical_symbol] = pos.current_price
            q_rate, _ = solve_conversion_rate(spec.quote_currency, account_currency, rates)
            risk_acct = pos.lots * ticks * spec.tick_value_quote * q_rate

        rates = dict(fx_rates.rates if isinstance(fx_rates, FxRateLookup) else (fx_rates or {}))
        if spec.canonical_symbol not in rates:
            rates[spec.canonical_symbol] = pos.current_price
        q_rate, _ = solve_conversion_rate(spec.quote_currency, account_currency, rates)
        pos_notional = pos.lots * spec.contract_size * pos.current_price * q_rate

        total_risk_acct += risk_acct
        total_notional_acct += pos_notional
        signed_map, _ = decompose_position_currencies(
            symbol=pos.symbol,
            side=pos.side,
            risk_acct=risk_acct,
            notional_acct=pos_notional,
            equity_acct=equity_acct,
            universe=universe,
        )
        for ccy, val in signed_map.items():
            signed_ccy_risk[ccy] += val
            gross_ccy_risk[ccy] += abs(val)

    if proposed_symbol is not None and proposed_side is not None and proposed_risk_acct > 0:
        total_risk_acct += proposed_risk_acct
        total_notional_acct += proposed_notional_acct
        signed_map, _ = decompose_position_currencies(
            symbol=proposed_symbol,
            side=proposed_side,
            risk_acct=proposed_risk_acct,
            notional_acct=proposed_notional_acct,
            equity_acct=equity_acct,
            universe=universe,
        )
        for ccy, val in signed_map.items():
            signed_ccy_risk[ccy] += val
            gross_ccy_risk[ccy] += abs(val)

    # Joint correlated cluster risk:
    # For USD + XAU, short USD (e.g. long EURUSD / long XAUUSD) and long XAU are aligned
    # directional USD-debasement bets! We decompose net directional alignment AND gross cluster load:
    # Specifically, USD & XAU move inversely, so long XAU (+XAU, -USD) + long EURUSD (+EUR, -USD)
    # stacks -USD risk, while long XAU (+XAU) + short USDJPY (-USD) also aligns!
    # Therefore we measure net signed USD-equivalent cluster pressure (sum of signed non-USD legs
    # minus USD leg, or max of |signed_usd|, |signed_xau|, combined cluster risk).
    cluster_risk_pct: dict[str, float] = {}
    for cluster_name, members in clusters.items():
        member_set = {m.strip().upper() for m in members}
        if member_set == {"USD", "XAU"}:
            # Combined USD + XAU directional cluster exposure:
            # Long XAUUSD puts +r on XAU and -r on USD. Long EURUSD puts -r on USD.
            # Note: A single XAUUSD trade has |USD| = r and |XAU| = r, which represents 1*r
            # of USD+XAU cluster risk, NOT 2*r! Whereas 1*r on EURUSD (-r USD) + 1*r on XAUUSD
            # (-r USD, +r XAU) stacks to 2*r on the USD+XAU cluster!
            # Using abs(signed_ccy_risk["USD"]) captures both USD pairs and XAUUSD cleanly,
            # and adding any residual XAU exposure not paired with USD covers XAU crosses.
            usd_signed = abs(signed_ccy_risk.get("USD", 0.0))
            xau_signed = abs(signed_ccy_risk.get("XAU", 0.0))
            # If a trade is XAUUSD, XAU and USD are opposite signs on the same ticket;
            # taking max(usd_signed, xau_signed) avoids double-counting XAUUSD against itself
            # while summing XAUUSD + EURUSD (-USD + -USD = 2*r)!
            # Wait: what if someone is long XAUUSD (+XAU, -USD) AND short EURUSD (-EUR, +USD)?
            # Net USD cancels to 0, but gross XAU+USD directional exposure still exists on XAU;
            # max(usd_signed, xau_signed) equals r (accurately reflecting the unhedged XAU leg).
            cluster_risk_pct[cluster_name] = round(max(usd_signed, xau_signed), 6)
        else:
            cluster_risk_pct[cluster_name] = round(
                max((abs(signed_ccy_risk.get(m, 0.0)) for m in member_set), default=0.0), 6
            )

    currency_risk_pct = {ccy: round(abs(val), 6) for ccy, val in signed_ccy_risk.items()}
    return ExposureBreakdown(
        total_open_risk_acct=total_risk_acct,
        total_open_risk_pct=(total_risk_acct / equity_acct) * 100.0,
        total_notional_acct=total_notional_acct,
        portfolio_leverage=total_notional_acct / equity_acct,
        currency_risk_pct=currency_risk_pct,
        signed_currency_risk_pct={k: round(v, 6) for k, v in signed_ccy_risk.items()},
        cluster_risk_pct=cluster_risk_pct,
    )
