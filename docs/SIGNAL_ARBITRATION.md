# SIGNAL_ARBITRATION.md — Signal Invariants, Conflict Resolution & Deduplication

`packages/strategies/src/ultron_strategies/arbitration.py` implements `SignalArbitrator` and `validate_signal_invariants()`, ensuring clean signal semantics, deterministic conflict resolution, and independence of evidence before signals reach `RiskEngine`.

---

## 1. Standardized Signals & Pairing Invariant

Every strategy emits a `Signal` (`packages/common/schemas.py`) using two paired enums:
- `SignalAction`: `BUY`, `SELL`, `HOLD`, `NO_TRADE`, `REJECTED`, `EXPIRED`
- `SignalStatus`: `ACTIVE`, `BLOCKED`, `INSUFFICIENT_DATA`, `REJECTED`, `EXPIRED`, `EXECUTED`, `CANCELLED`

### Mandatory Pairing Invariant (`validate_signal_invariants`)
Validated at Pydantic model construction and explicitly verified during arbitration:

| `SignalStatus` | Permitted `SignalAction` | Meaning |
|---|---|---|
| `BLOCKED` | `NO_TRADE` | Strategy blocked by regime `NO_TRADE`, blackout, or missing operational precondition. |
| `INSUFFICIENT_DATA` | `NO_TRADE` | Required bars, macro series, or cross-currency data unavailable. |
| `REJECTED` | `REJECTED` | Rejected by `SignalArbitrator` (conflict/duplicate) or `RiskEngine`. |
| `EXPIRED` | `EXPIRED` | Signal entry window elapsed before execution. |
| `ACTIVE` | `BUY`, `SELL`, or `HOLD` | Valid active signal eligible for arbitration/risk evaluation. |
| `EXECUTED`, `CANCELLED` | `BUY` or `SELL` | Post-submission execution lifecycle outcome. |

For `BUY` signals with `entry_price` and `stop_loss`, `stop_loss < entry_price` is enforced; for `SELL`, `stop_loss > entry_price` is enforced.

---

## 2. Correlation Deduplication ($\rho \ge 0.75$)

Multiple trend-following or breakout strategies firing on the same symbol during the same bar often reflect **one shared market phenomenon** rather than independent statistical evidence. `SignalArbitrator` prevents correlated double-counting:

1. **Historical Return Correlation (`pairwise_pearson_correlation`):**
   - Computes pairwise Pearson correlation $\rho_{i,j}$ over aligned strategy return series (minimum 5 overlapping observations; `None` if zero-variance or insufficient history).
2. **Connected-Component Clustering:**
   - Strategies voting in the same direction (`BUY` or `SELL`) on the same symbol with $|\rho_{i,j}| \ge \text{correlation\_threshold}$ (default `0.75`) are grouped into a `CorrelationClusterRecord`.
3. **Max-Evidence Representative Selection (`_evidence_score`):**
   - Within each cluster, `SignalArbitrator` retains **one** representative vote ranked deterministically by:
     1. Complete SL + TP brackets (`has_brackets`)
     2. Explicit stop-loss (`has_sl`)
     3. Metadata evidence depth (`len(sig.metadata)`) + tie-break (`sig.strategy_id`)
   - Dropped duplicate votes are recorded in `CorrelationClusterRecord.dropped_signal_ids` and marked `REJECTED` with audit rationale.
   - **No Confidence-to-Size Mapping:** Signal `confidence` is never passed to `compute_position_size` or treated as win probability.

---

## 3. Directional Conflict Resolution

After correlation deduplication per symbol (`SymbolArbitrationOutcome`):
- If independent `BUY` votes > `0` and independent `SELL` votes > `0` (opposing directional theses across uncorrelated strategies), `SignalArbitrator` resolves conservatively:
  - By default (`conflict_policy="NET_OR_NEUTRAL"`), equal opposing independent votes resolve to `NO_TRADE` / `REJECTED` (preserving capital rather than flipping a coin); strict majority wins only when independent evidence count strictly exceeds opposition and meets `min_independent_votes`.
- Non-actionable `HOLD`, `BLOCKED`, and `INSUFFICIENT_DATA` signals are preserved in `ArbitrationBatchResult` for dashboard telemetry (`Signal Center` & `Signal Diagnostics`) without generating orders.
