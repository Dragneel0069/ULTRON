# RISK_MANAGEMENT.md — Fail-Closed Independent Risk Engine

`packages/risk` (`ultron_risk`) implements ULTRON's **independent, deterministic, fail-closed risk engine**. It holds absolute veto authority over every manual, semi-automatic, and automated order, and is **architecturally isolated** from `packages/ai` and LLMs (verified by `tests/boundary/test_boundaries.py`).

---

## 1. Risk Configuration (`configs/risk.paper.yaml` & `RiskConfig`)

ULTRON boots with conservative paper-only limits (`profile_name: paper_conservative`, `live_execution_allowed: false`):

| Category | Parameter | Paper Default | Purpose |
|---|---|---|---|
| **Trade** | `max_risk_per_trade_pct` | `0.50%` | Maximum account equity risked per trade including commission. |
| **Trade** | `require_stop_loss` | `true` | Mandatory protective SL on every order. |
| **Trade** | `min_stop_ticks` / `max_stop_distance_pct` | `10` ticks / `2.50%` | Rejects ultra-tight noise stops and excessively wide stops. |
| **Trade** | `max_spread_pips` (`FOREX` / `GOLD`) | `4.0` / `8.0` pips | Blocks entries during spread spikes. |
| **Trade** | `max_spread_atr_ratio` | `0.30` | Spread must not exceed 30% of current ATR. |
| **Trade** | `max_slippage_pips` | `2.0` pips | Maximum tolerated execution slippage. |
| **Portfolio** | `max_aggregate_open_risk_pct` | `2.00%` | Total worst-case SL risk across all open positions. |
| **Portfolio** | `daily_loss_limit_pct` / `weekly_loss_limit_pct` | `2.00%` / `4.50%` | Halts new entries when realized+unrealized loss hits period cap. |
| **Portfolio** | `max_drawdown_halt_pct` | `8.00%` | Peak-to-trough drawdown circuit breaker. |
| **Portfolio** | `max_simultaneous_positions` / `per_symbol` | `5` / `1` | Position count & per-symbol concentration caps. |
| **Portfolio** | `max_currency_exposure_pct` | `1.50%` | Max open risk attributed to any single currency (`USD`, `EUR`, etc.). |
| **Portfolio** | `max_correlated_cluster_risk_pct` | `1.50%` | Joint risk cap on `USD_XAU_CLUSTER` (`["USD", "XAU"]`). |
| **Portfolio** | `max_leverage` | `15.0x` | Effective portfolio & per-trade leverage ceiling. |
| **Portfolio** | `max_consecutive_losses` | `4` | Consecutive-loss circuit breaker. |
| **Operational** | `max_quote_age_sec` / `max_bar_age_sec` | `15s` / `120s` | Stale data veto. |
| **Operational** | `abnormal_volatility_atr_mult` | `3.5x` | Blocks entries during abnormal volatility spikes. |
| **Operational** | `calendar_blackout_pre/post_minutes` | `30` / `30` min | Blocks entries around HIGH-impact calendar events. |
| **Operational** | `freeze_on_reconciliation_required` | `true` | Freezes trading when any order is `RECONCILIATION_REQUIRED`. |

---

## 2. Tick-Value-Aware Sizing & Account Currency Conversion (`sizing.py`)

`compute_position_size()` computes exact, instrument-specific lot sizes using `InstrumentSpec` and `solve_conversion_rate`:

$$D_{\text{ticks}} = \frac{|P_{\text{entry}} - P_{\text{sl}}|}{\text{tick\_size}}, \qquad V_{\text{tick,acct}} = \text{tick\_value\_quote} \times \text{FX}(\text{quote} \to \text{acct})$$

$$L_{\text{raw}} = \frac{E \cdot r - C_{\text{est}}}{D_{\text{ticks}} \cdot V_{\text{tick,acct}}}, \qquad L_{\text{approved}} = \left\lfloor \frac{\min(L_{\text{raw}}, L_{\text{requested}})}{\text{lot\_step}} \right\rfloor \times \text{lot\_step}$$

- **Fail-Closed Checks:**
  - Rejects (`RiskVetoError` / `RISK_REJECTED`) if `L_approved < min_lot`, if `FX(quote -> acct)` conversion path is missing, if `stop_loss` is on the wrong side of `entry_price`, or if `required_margin_acct > free_margin_acct`.
  - Round-trip commission (`spec.commission_per_lot`) is included inside the risk budget so total loss at SL + commission never exceeds `E * r`.

---

## 3. Currency & Joint Gold/USD Cluster Exposure (`exposure.py`)

`decompose_position_currencies()` and `compute_portfolio_exposure()` map each position into currency-level risk buckets:
- A long `EURUSD` trade adds risk exposure to both `EUR` and `USD`; a long `XAUUSD` trade adds exposure to both `XAU` and `USD`.
- `USD_XAU_CLUSTER` aggregates open risk across all positions touching `USD` or `XAU` (preventing hidden concentration from stacking `EURUSD`, `GBPUSD`, `USDJPY`, and `XAUUSD` simultaneously) and vetoes orders exceeding `max_correlated_cluster_risk_pct` (`1.50%`).

---

## 4. Prohibited-Practice Runtime Vetoes (`prohibited.py`)

ULTRON enforces hard runtime vetoes—not just configuration conventions—against hazardous practices:
1. **Martingale / Post-Loss Escalation (`check_prohibited_entry_practices`):** Rejects orders carrying lot multipliers or risk % higher than baseline following losses.
2. **Unlimited Averaging Down:** Rejects adding same-symbol, same-side exposure when an existing open position on that symbol is currently in net loss.
3. **Unbounded Grids:** Rejects grid-ladder flags or excessive same-symbol stacked pending/open orders.
4. **Stop-Loss Removal / Widening (`validate_order_modification`):** Rejects any modification attempting to remove a protective stop (`new_stop_loss=None`) or widen stop risk beyond allowed bounds.
5. **Autonomous Risk-Limit Mutation (`reject_autonomous_limit_edit`):** Rejects any programmatic or AI-originated attempt to alter risk limits (`source != "HUMAN_ADMIN"`).

---

## 5. Persistent Emergency Kill Switch (`kill_switch.py`)

`KillSwitchManager` persists `kill_switch_state` directly in the Core SQLite/PostgreSQL database so an emergency halt survives process restarts. Activating the kill switch immediately blocks all new orders in `RiskEngine.evaluate_order()` and triggers `OperatingModeStateMachine` auto-downgrade to `SIGNAL_ONLY`. Resetting requires explicit `OPERATOR`/`ADMIN` RBAC authorization and audit logging.
