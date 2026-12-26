"""Runtime vetoes for prohibited trading practices and unauthorized risk edits."""

from collections.abc import Sequence

from ultron_common.enums import OrderSide
from ultron_common.schemas import OrderRequest, PositionRecord, UltronDTO
from ultron_risk.config import RiskConfig
from ultron_universe.instruments import parse_and_validate_pair


def _canonical_symbol(symbol: str) -> str:
    try:
        _, _, _, canonical = parse_and_validate_pair(symbol)
        return canonical
    except Exception:
        return symbol.strip().upper().replace("/", "").replace("_", "").replace("-", "")


class OrderModificationRequest(UltronDTO):
    position_id: str
    symbol: str
    side: OrderSide
    entry_price: float
    current_stop_loss: float | None = None
    proposed_stop_loss: float | None = None
    proposed_take_profit: float | None = None
    requested_by: str = "system"
    is_autonomous_risk_edit: bool = False


class RiskLimitMutationAttempt(UltronDTO):
    actor: str
    source: str  # e.g. "ai_agent", "strategy", "admin_ui"
    field: str
    proposed_value: float | bool | str


def check_prohibited_entry_practices(
    *,
    request: OrderRequest,
    proposed_lots: float,
    proposed_risk_pct: float,
    open_positions: Sequence[PositionRecord],
    recent_closed_pnls_acct: Sequence[float],
    last_trade_lots: float | None,
    last_trade_risk_pct: float | None,
    config: RiskConfig,
) -> list[str]:
    """Detect and veto martingale, unlimited averaging down, unbounded grids, and post-loss escalation."""
    vetoes: list[str] = []
    pp = config.prohibited_practices
    last_was_loss = bool(recent_closed_pnls_acct and recent_closed_pnls_acct[-1] < 0)

    # 1. Martingale & Automatic Post-Loss Risk Escalation
    if last_was_loss:
        if pp.forbid_martingale and last_trade_lots is not None and proposed_lots > last_trade_lots * 1.0001:
            vetoes.append(
                f"PROHIBITED_MARTINGALE: proposed lots ({proposed_lots:.4f}) exceed prior losing trade lots ({last_trade_lots:.4f})"
            )
        if (
            pp.forbid_post_loss_risk_escalation
            and last_trade_risk_pct is not None
            and proposed_risk_pct > last_trade_risk_pct + 1e-6
        ):
            vetoes.append(
                f"PROHIBITED_POST_LOSS_ESCALATION: proposed risk ({proposed_risk_pct:.3f}%) exceeds prior losing trade risk ({last_trade_risk_pct:.3f}%)"
            )

    req_symbol = _canonical_symbol(request.symbol)

    # 2. Unlimited Averaging Down (adding same-symbol/same-side while existing position is losing)
    same_side_open = [
        p for p in open_positions if _canonical_symbol(p.symbol) == req_symbol and p.side == request.side
    ]
    if pp.forbid_unlimited_averaging_down and same_side_open:
        losing_same_side = [p for p in same_side_open if p.unrealized_pnl_acct < 0]
        if losing_same_side and len(same_side_open) > pp.max_averaging_down_adds:
            vetoes.append(
                f"PROHIBITED_AVERAGING_DOWN: cannot add {request.side} on losing {req_symbol} position(s)"
            )

    # 3. Unbounded Grid (exceeding per-symbol grid cap)
    same_symbol_open = [p for p in open_positions if _canonical_symbol(p.symbol) == req_symbol]
    if pp.forbid_unbounded_grids and len(same_symbol_open) >= pp.max_grid_positions_per_symbol:
        vetoes.append(
            f"PROHIBITED_GRID: {len(same_symbol_open)} open position(s) on {req_symbol} reaches grid cap"
        )

    return vetoes


def validate_order_modification(
    *,
    mod: OrderModificationRequest,
    config: RiskConfig,
) -> list[str]:
    """Validate protective stop modifications; reject SL removal, SL widening, or autonomous edits."""
    vetoes: list[str] = []
    pp = config.prohibited_practices

    if pp.forbid_autonomous_risk_limit_modification and mod.is_autonomous_risk_edit:
        vetoes.append("PROHIBITED_AUTONOMOUS_LIMIT_EDIT: autonomous risk-limit modification forbidden")

    if pp.forbid_stop_loss_removal and (mod.proposed_stop_loss is None or mod.proposed_stop_loss <= 0):
        vetoes.append("PROHIBITED_SL_REMOVAL: protective stop_loss cannot be removed or zeroed")
        return vetoes

    if mod.proposed_stop_loss is not None:
        if mod.side == OrderSide.BUY and mod.proposed_stop_loss >= mod.entry_price:
            vetoes.append("INVALID_SL_DIRECTION: BUY stop_loss must remain below entry_price")
        elif mod.side == OrderSide.SELL and mod.proposed_stop_loss <= mod.entry_price:
            vetoes.append("INVALID_SL_DIRECTION: SELL stop_loss must remain above entry_price")

        if mod.current_stop_loss is not None and mod.current_stop_loss > 0:
            if mod.side == OrderSide.BUY and mod.proposed_stop_loss < mod.current_stop_loss - 1e-9:
                vetoes.append(
                    "PROHIBITED_SL_WIDENING: BUY stop_loss cannot be widened further away from entry"
                )
            elif mod.side == OrderSide.SELL and mod.proposed_stop_loss > mod.current_stop_loss + 1e-9:
                vetoes.append(
                    "PROHIBITED_SL_WIDENING: SELL stop_loss cannot be widened further away from entry"
                )

    return vetoes


def reject_autonomous_limit_edit(
    *,
    attempt: RiskLimitMutationAttempt,
    config: RiskConfig,
) -> list[str]:
    """Explicitly reject any attempt by AI/strategies/automation to alter risk limits."""
    if config.prohibited_practices.forbid_autonomous_risk_limit_modification:
        return [
            f"PROHIBITED_AUTONOMOUS_LIMIT_EDIT: '{attempt.source}' ({attempt.actor}) cannot mutate risk limit '{attempt.field}'"
        ]
    return []
