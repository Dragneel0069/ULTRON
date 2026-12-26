# EXECUTION_AND_BROKERS.md — Durable Execution Engine & Broker Adapters

`packages/execution` (`ultron_execution`) implements ULTRON's broker-independent execution engine, durable 14-state `OrderStateMachine`, intent-before-send persistence, startup recovery, and isolated broker adapters.

---

## 1. Broker Adapter Architecture & Isolation

All execution backends implement the `BrokerAdapter` abstract base class (`packages/execution/src/ultron_execution/brokers.py`):
- `capabilities() -> BrokerCapabilities`
- `submit_order(order, idempotency_key, *, approved_lots=None) -> BrokerOrderResponse`
- `cancel_order(order_id) -> BrokerOrderResponse`
- `get_order_by_client_id(client_order_id) -> BrokerOrderResponse | None`
- `get_positions() -> list[PositionRecord]`
- `get_account() -> BrokerAccountSnapshot`
- `health_check() -> BrokerHealthState`

### Isolation Rule (`tests/boundary/test_boundaries.py` Rule 7)
- `ultron_execution/__init__.py` exports **ONLY** `SimulatedBroker`, `PaperBroker`, `ExecutionEngine`, `ReconcileService`, and `OrderStateMachine`.
- Live adapters reside exclusively in isolated subpackages:
  - `packages/execution/src/ultron_execution/adapters/oanda.py` (`OandaBrokerAdapter`, OANDA v20 REST `practice` / `live`)
  - `packages/execution/src/ultron_execution/adapters/mt5.py` (`MT5BrokerAdapter`, direct Windows MT5 or HMAC-authenticated Windows Bridge)
  - `packages/execution/src/ultron_execution/mt5_bridge/` (standalone Windows bridge server)
- `apps/lab`, `apps/api`, `packages/backtest`, and `packages/lab_engine` are statically forbidden from importing `adapters` or `mt5_bridge`.

---

## 2. Offline-Ready vs Blocked Adapters

| Adapter | Status Locally | Behavior |
|---|---|---|
| `SimulatedBroker` (`simulated.py`) | `ONLINE` | Deterministic fill/partial-fill/rejection simulator for `HISTORICAL_REPLAY` and tests; models spread, slippage, commissions, and balance/equity updates. |
| `PaperBroker` (`paper.py`) | `ONLINE` | Persistent paper-trading broker backed by Core DB `broker_accounts` and `positions`; preserves balance, equity, realized PnL, and free margin across restarts. |
| `OandaBrokerAdapter` (`adapters/oanda.py`) | `BLOCKED` / `OFFLINE` | Fails closed when `OANDA_API_TOKEN` or `OANDA_ACCOUNT_ID` is empty, returning `AdapterStatus.BLOCKED`/`OFFLINE` and `OrderStatus.BROKER_REJECTED`. |
| `MT5BrokerAdapter` (`adapters/mt5.py`) | `BLOCKED` / `OFFLINE` | Fails closed when `ULTRON_MT5_ENABLE=false` and `MT5_BRIDGE_*` env vars are unset. |

---

## 3. Durable 14-State Order Lifecycle (`state_machine.py`)

Every order moves through a strictly validated state machine (`OrderStateMachine.validate_transition`), with every transition appended to `order_events`:

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> VALIDATED: Schema & symbol valid
    CREATED --> RISK_REJECTED: Pre-validation fail
    CREATED --> CANCELLED: Pre-send cancel

    VALIDATED --> RISK_APPROVED: RiskEngine.evaluate_order() == True
    VALIDATED --> RISK_REJECTED: RiskEngine veto (fail-closed)
    VALIDATED --> CANCELLED

    RISK_APPROVED --> PERSISTED_INTENT: Commit to Core DB BEFORE broker I/O
    RISK_APPROVED --> CANCELLED

    PERSISTED_INTENT --> SUBMITTED: Broker submit_order() dispatched
    PERSISTED_INTENT --> CANCELLED: Startup recovery (absent at broker)
    PERSISTED_INTENT --> UNKNOWN_OUTCOME: Crash / uncertain I/O before ack
    PERSISTED_INTENT --> RECONCILIATION_REQUIRED

    SUBMITTED --> ACKNOWLEDGED
    SUBMITTED --> PARTIALLY_FILLED
    SUBMITTED --> FILLED
    SUBMITTED --> CANCEL_PENDING
    SUBMITTED --> CANCELLED
    SUBMITTED --> EXPIRED
    SUBMITTED --> BROKER_REJECTED
    SUBMITTED --> UNKNOWN_OUTCOME: Timeout / malformed payload / disconnect
    SUBMITTED --> RECONCILIATION_REQUIRED

    ACKNOWLEDGED --> PARTIALLY_FILLED
    ACKNOWLEDGED --> FILLED
    ACKNOWLEDGED --> CANCEL_PENDING
    ACKNOWLEDGED --> CANCELLED
    ACKNOWLEDGED --> EXPIRED
    ACKNOWLEDGED --> BROKER_REJECTED
    ACKNOWLEDGED --> UNKNOWN_OUTCOME
    ACKNOWLEDGED --> RECONCILIATION_REQUIRED

    PARTIALLY_FILLED --> PARTIALLY_FILLED
    PARTIALLY_FILLED --> FILLED
    PARTIALLY_FILLED --> CANCEL_PENDING
    PARTIALLY_FILLED --> CANCELLED
    PARTIALLY_FILLED --> EXPIRED
    PARTIALLY_FILLED --> UNKNOWN_OUTCOME
    PARTIALLY_FILLED --> RECONCILIATION_REQUIRED

    CANCEL_PENDING --> CANCELLED
    CANCEL_PENDING --> FILLED
    CANCEL_PENDING --> PARTIALLY_FILLED
    CANCEL_PENDING --> UNKNOWN_OUTCOME
    CANCEL_PENDING --> RECONCILIATION_REQUIRED

    UNKNOWN_OUTCOME --> RECONCILIATION_REQUIRED: Freeze symbol/account (No blind retries)
    RECONCILIATION_REQUIRED --> FILLED: ReconcileService / OPERATOR-ADMIN
    RECONCILIATION_REQUIRED --> PARTIALLY_FILLED: ReconcileService / OPERATOR-ADMIN
    RECONCILIATION_REQUIRED --> CANCELLED: ReconcileService / OPERATOR-ADMIN
    RECONCILIATION_REQUIRED --> EXPIRED: ReconcileService / OPERATOR-ADMIN
    RECONCILIATION_REQUIRED --> BROKER_REJECTED: ReconcileService / OPERATOR-ADMIN

    FILLED --> [*]
    CANCELLED --> [*]
    EXPIRED --> [*]
    BROKER_REJECTED --> [*]
    RISK_REJECTED --> [*]
```

---

## 4. Idempotency, Non-Blocking DB Locks & Restart Recovery (`engine.py`)

1. **Intent-Before-Send & Non-Blocking Lock Rule:** `ExecutionEngine` assigns a unique `client_order_id` (`idempotency_key`), persists `PERSISTED_INTENT` in Core DB, **closes/commits the DB transaction**, and *then* performs broker I/O—never holding an open SQLite/PostgreSQL transaction across network calls.
2. **Duplicate-Event Idempotency:** Resubmitting an existing `client_order_id` returns the persisted `OrderRecord` without sending a duplicate order to the broker.
3. **No Blind Retries on `UNKNOWN_OUTCOME`:** Network timeouts or malformed responses move the order to `UNKNOWN_OUTCOME` → `RECONCILIATION_REQUIRED` and set `broker_accounts.reconciliation_required = True`, blocking new entries until resolved.
4. **Startup Recovery (`ExecutionEngine.recover_on_startup()`):**
   - On Core boot, queries every order in `IN_FLIGHT_RECOVERY_STATUSES` (`PERSISTED_INTENT`, `SUBMITTED`, `ACKNOWLEDGED`, `PARTIALLY_FILLED`, `UNKNOWN_OUTCOME`).
   - Calls `broker.get_order_by_client_id(client_order_id)`:
     - Unsent `PERSISTED_INTENT` confirmed absent at broker → `CANCELLED`.
     - Confirmed `FILLED`/`CANCELLED`/`REJECTED` → updates DB state & fills cleanly.
     - Still missing/uncertain for `SUBMITTED`/`UNKNOWN_OUTCOME` → transitions to `RECONCILIATION_REQUIRED` and freezes new orders.
