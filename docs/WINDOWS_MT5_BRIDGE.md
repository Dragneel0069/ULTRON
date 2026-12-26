# WINDOWS_MT5_BRIDGE.md — Windows MetaTrader 5 Bridge Architecture

Because the official `MetaTrader5` Python package and terminal run natively on **Windows only**, ULTRON separates MT5 terminal access from Core via an authenticated HTTP bridge (`packages/execution/src/ultron_execution/mt5_bridge/`) when Core runs on Linux or inside Docker containers.

> **Current Local Status:** `BLOCKED` / `OFFLINE` (`ULTRON_MT5_ENABLE=false` and `MT5_BRIDGE_URL`, `MT5_BRIDGE_TOKEN`, `MT5_BRIDGE_HMAC_SECRET` are blank in `.env.example`). Both direct Windows MT5 and bridge modes are fully implemented and unit-tested with protocol doubles.

---

## 1. Deployment Topologies

1. **Direct Windows Mode:** When `CoreRuntime` runs natively on Windows alongside an open MetaTrader 5 terminal, `MT5BrokerAdapter` can initialize `MetaTrader5` directly (`ULTRON_MT5_ENABLE=true`, `MT5_LOGIN`, `MT5_SERVER`).
2. **Linux/Docker Core ↔ Windows Host Bridge Mode:** Core runs on Linux/Docker (`MT5_BRIDGE_URL=http://<windows-host>:8791`) and communicates over HTTPS/LAN with `bridge_server.py` (`create_bridge_app()`) running on the Windows host where the MetaTrader 5 terminal is logged in.

```mermaid
flowchart LR
    subgraph LINUX["ULTRON Core (Linux / Docker Container)"]
        Exec["ExecutionEngine"]
        MT5Client["MT5BrokerAdapter (packages/execution/adapters/mt5.py)"]
        DataClient["MT5DataAdapter (packages/market_data/external_adapters.py)"]
    end

    subgraph AUTH["Authenticated Bridge Transport"]
        Headers["X-Bridge-Token + X-Bridge-Timestamp + HMAC-SHA256(method, path, ts, sha256(body))"]
        HB["Heartbeat Loop (TTL <= 15.0s)"]
    end

    subgraph WIN["Windows Host (Native OS)"]
        BridgeSrv["bridge_server.py (FastAPI /bridge/v1/* + MT5BridgeService)"]
        Idem["Idempotency Cache & client_order_id Lookup"]
        Terminal["MetaTrader 5 Windows Terminal (Unconfigured/OFFLINE if ULTRON_MT5_ENABLE=false)"]
    end

    Exec --> MT5Client
    MT5Client --> Headers --> BridgeSrv
    DataClient --> Headers
    MT5Client --> HB --> BridgeSrv
    BridgeSrv --> Idem --> Terminal
```

---

## 2. Bridge Protocol & Endpoints (`mt5_bridge/protocol.py` & `bridge_server.py`)

All routes under `/bridge/v1` require triple-header verification (`MT5BridgeService.verify_auth`):
1. `X-Bridge-Token`: Constant-time `hmac.compare_digest` check against `MT5_BRIDGE_TOKEN`.
2. `X-Bridge-Timestamp`: UTC ISO-8601 timestamp checked against replay window (`MAX_TIMESTAMP_SKEW_SECONDS`).
3. `X-Bridge-Signature`: `HMAC-SHA256` over canonical string `"{METHOD}\n{PATH}\n{TIMESTAMP_ISO}\n{SHA256(BODY)}"` using `MT5_BRIDGE_HMAC_SECRET`.

### Endpoints

| Method & Path | Request / Response DTO | Behavior |
|---|---|---|
| `POST /bridge/v1/heartbeat` | `BridgeHeartbeatRequest` → `BridgeHeartbeatResponse` | Updates bridge freshness timestamp (`BRIDGE_HEARTBEAT_TTL_SECONDS = 15.0`) and checks `terminal_info().connected`. |
| `GET /bridge/v1/account` | `BridgeAccountResponse` | Returns `account_id`, `server`, `currency`, `balance`, `equity`, `margin_used`, `free_margin`, `leverage`, `trade_allowed`. |
| `GET /bridge/v1/symbol/{sym}` | `BridgeSymbolResponse` | Returns live `bid`, `ask`, `digits`, `point`, `volume_min`, `volume_max`, `volume_step`, `contract_size`, `quote_time_utc`. |
| `GET /bridge/v1/bars` | `BridgeBarsResponse` | Fetches closed MT5 `copy_rates_from_pos` bars normalized to UTC ISO-8601. |
| `POST /bridge/v1/orders` | `BridgeOrderRequest` → `BridgeOrderResponse` | **Requires fresh heartbeat (`<= 15s`)**, enforces `client_order_id` idempotency cache + MT5 `comment` lookup before calling `mt5.order_send()`. |
| `GET /bridge/v1/orders/{client_order_id}` | `BridgeOrderResponse` | Reconciliation lookup by `client_order_id` (`404` if absent). |
| `DELETE /bridge/v1/orders/{order_id}` | `BridgeOrderResponse` | Cancels pending MT5 order (`TRADE_ACTION_REMOVE`). |

---

## 3. Fail-Closed Safety Guarantees

- **15-Second Heartbeat TTL:** If `POST /bridge/v1/orders` arrives when `now_utc() - last_heartbeat_utc > 15.0s`, the bridge immediately rejects the order with HTTP `503 Service Unavailable`.
- **Unconfigured Fallback (`UnconfiguredMT5Backend`):** If `ULTRON_MT5_ENABLE != "true"`, `bridge_server.py` mounts `UnconfiguredMT5Backend`, returning `AdapterStatus.OFFLINE` on heartbeats and `OrderStatus.BROKER_REJECTED` on orders.
- **Idempotency Preservation:** `MT5BridgeService.submit_order_idempotent()` caches responses by `client_order_id` and checks active MT5 orders by `comment == client_order_id[:31]` before calling `order_send()`, preventing duplicate fills on transient bridge retries.
