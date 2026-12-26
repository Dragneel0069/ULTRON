# API_SPECIFICATION.md — FastAPI REST (`/api/v1/*`) & WebSocket (`/ws/*`) Reference

`apps/api` (`ultron_api`) exposes an OpenAPI 3.1 REST API at `/docs` / `/redoc` / `/openapi.json`, Prometheus metrics at `/metrics`, and four real-time WebSocket channels under `/ws/*`. All HTTP exceptions and error responses are scrubbed by `redact_text()`, protected by `SlidingWindowRateLimiter` (default 180 req/60s per IP), and governed by RBAC (`packages/security/rbac.py`).

### Authentication & RBAC Policy
- **Public endpoints:** `GET /`, `GET /api/v1/health/live`, `GET /api/v1/health/ready`, `GET /api/v1/health`, `GET /metrics`, and `POST /api/v1/auth/login`.
- **Protected read & report endpoints:** All other `GET` endpoints and `POST /api/v1/reports/generate` require at least `VIEWER` role via `Authorization: Bearer <jwt>` header or `ultron_session` HTTP-only cookie.
- **Role escalation:** `RESEARCHER` (AI runs, backtests, validation, Optuna sweeps, self-improvement, shadow steps, pre-approval registry transitions), `OPERATOR` (replay controls, strategy toggles, signal evaluation, manual orders/cancel/close/reconcile, kill-switch toggle/reset, journal CRUD, `PENDING_APPROVAL` → `APPROVED`/`REJECTED`, non-live mode transitions, display preferences), `ADMIN` (`LIVE_AUTOMATIC` transition, `LIVE_CHAMPION` promotion/rollback, all-user session audit).

---

## 1. REST Endpoint Catalog (19 Router Modules)

### 1.1 Auth & Health
- **`/api/v1/auth`**:
  - `POST /login` — Authenticate username/password (PBKDF2-HMAC) and issue signed JWT (`SessionClaims`) + `ultron_session` cookie (public).
  - `POST /logout` — Revoke current session `jti`.
  - `GET /me` — Current authenticated user and `UserRole`.
  - `GET /sessions` — List active/revoked sessions (`ADMIN` sees all; other roles see own sessions).
- **`/api/v1/health`** & **`/metrics`**:
  - `GET /api/v1/health/live` — Liveness probe (public, rate-limit exempt).
  - `GET /api/v1/health/ready` — Readiness probe checking Core/Lab DB connectivity (public, rate-limit exempt).
  - `GET /api/v1/health` — Comprehensive subsystem health, adapter statuses (`ONLINE`/`OFFLINE`/`BLOCKED`), active operating mode, and kill-switch status (public).
  - `GET /metrics` — Prometheus text exposition format 0.0.4 (public, rate-limit exempt).

### 1.2 Market Data, Intelligence & Calendar (`VIEWER`+ reads)
- **`/api/v1/market`**:
  - `GET /instruments` — List closed-scope `XAUUSD` + FX `InstrumentSpec`s (`{ instruments, count }`).
  - `GET /bars` — Query UTC OHLCV bars (`symbol`, `timeframe`, `limit`, `feed_state`, `start_utc`, `end_utc`).
  - `GET /ticks` — Query tick records (`symbol`, `limit`).
  - `GET /feed-status` — Explicit `DataFeedState`, replay cursor state, and adapter capabilities (`OFFLINE`/`BLOCKED` disclosed honestly).
  - `POST /replay/step` — Advance `DeterministicReplayEngine` step-by-step (`OPERATOR`+; body `{ symbols?, timeframe, run_ai }`).
  - `POST /replay/control` — Pause, resume, reset, speed, or seek replay cursor (`OPERATOR`+).
  - `GET /datasets` — List versioned CSV/Parquet dataset manifests (`{ datasets, count }`).
  - `GET /datasets/{dataset_id}/quality` — Return `DataQualityReport` for a dataset (`{ dataset, quality_report }`).
- **`/api/v1/intelligence`**:
  - `GET /indicators` — Latest `IndicatorSnapshot` for `(symbol, timeframe, limit)`.
  - `GET /structure` — Confirmed `MarketStructureSnapshot` (`symbol`, `timeframe`, `limit`, `swing_radius`, `equal_hl_tolerance_atr`, `min_fvg_atr`).
  - `GET /forex` — `ForexIntelligenceSnapshot` (`timeframe`, `limit`).
  - `GET /gold` — `GoldIntelligenceSnapshot` (`timeframe`, `limit`).
  - `GET /regime` — `RegimeState` (`symbol`, `timeframe`, `limit`; all 10 probabilities, selected regime, confidence, hysteresis/`NO_TRADE` status).
- **`/api/v1/calendar`**:
  - `GET /events` — Point-in-time `EconomicCalendarEvent`s (`as_of_utc`, `currency`).
  - `GET /blackouts` — Active `CalendarBlackoutWindow`s (`as_of_utc`, `currency`).
  - `GET /macro` — Point-in-time `MacroSeriesPoint`s (`as_of_utc`, `series_id`, `currency`; enforces `available_at_utc <= as_of_utc`).

### 1.3 AI Agents, Strategies, Signals & Execution (Core)
- **`/api/v1/agents`**:
  - `POST /run` — Execute 17-agent `WorkflowGraph` analysis (`RESEARCHER`+; `mock` deterministic fallback offline).
  - `GET /runs` — List persisted `ai_runs` (`{ runs, count }`, `VIEWER`+).
  - `GET /runs/{run_id}/evidence` — Fetch content-addressed `ai_evidence` citations (`VIEWER`+).
  - `GET /status` — LLMGateway provider mode, token/cost budget, and circuit breaker state (`VIEWER`+).
- **`/api/v1/strategies`**:
  - `GET /` — List all 10 candidate strategy plugins and enable/manifest flags (`{ strategies, count }`, `VIEWER`+).
  - `GET /manifests` — Read `data/registry/manifest_index.json` (`approved_manifests: []` by default, `VIEWER`+).
  - `POST /{strategy_id}/toggle` — Enable/disable strategy evaluation in `PAPER`/`SHADOW` (`OPERATOR`+).
- **`/api/v1/signals`**:
  - `GET /` — List generated/arbitrated signals (`{ signals, count }`, `VIEWER`+).
  - `POST /evaluate` — Run strategy evaluation + `SignalArbitrator` on current market state (`OPERATOR`+).
  - `GET /arbitration` — Inspect latest `ArbitrationBatchResult` correlation clusters ($\rho \ge 0.75$) and rejected duplicate votes (`VIEWER`+).
- **`/api/v1/risk`**:
  - `GET /limits` — Active `RiskConfig` (`configs/risk.paper.yaml`), kill switch, and operating mode (`VIEWER`+).
  - `GET /exposure` — Currency-level and `USD_XAU_CLUSTER` exposure breakdown (`VIEWER`+).
  - `GET /drawdown` — Balance, equity, peak equity, and peak-to-trough drawdown telemetry (`VIEWER`+).
  - `GET /decisions` — Audit log of `RiskDecision`s (`approved` & `veto_reasons`, `VIEWER`+).
  - `POST /kill-switch/toggle` — Activate/deactivate emergency kill switch (`OPERATOR`+; `{ active, reason, require_flat }`).
  - `POST /kill-switch/reset` — Reset kill switch (`OPERATOR`+; `?require_flat=true|false`).
- **`/api/v1/orders`**, **`/api/v1/positions`**, **`/api/v1/portfolio`**, **`/api/v1/journal`**, **`/api/v1/settings`**:
  - `POST /api/v1/orders` (`OPERATOR`+), `GET /api/v1/orders` (`{ orders, count }`, `VIEWER`+), `GET /api/v1/orders/{order_id}/events` (`VIEWER`+), `POST /api/v1/orders/{order_id}/cancel` (`OPERATOR`+; optional `{ rationale }`, returns `{"order": ...}`), `POST /api/v1/orders/{order_id}/reconcile` (`OPERATOR`+; `{ rationale, manual_target_status?, manual_filled_lots?, manual_avg_fill_price? }`, returns `{"order": ...}`).
  - `GET /api/v1/positions` (`{ positions, count }`, `VIEWER`+), `POST /api/v1/positions/{position_id}/close` (`OPERATOR`+).
  - `GET /api/v1/portfolio` (`{ account, open_positions_count, exposure }`, `VIEWER`+), `GET /api/v1/portfolio/equity-curve` (`{ account_id, points, count }`, `VIEWER`+), `GET /api/v1/portfolio/exposure` (`VIEWER`+).
  - `POST /api/v1/journal` (`OPERATOR`+), `GET /api/v1/journal` (`{ entries, count }`, `VIEWER`+), `PATCH /api/v1/journal/{entry_id}` (`OPERATOR`+), `DELETE /api/v1/journal/{entry_id}` (`OPERATOR`+), `GET /api/v1/journal/export?format=csv|json` (`VIEWER`+).
  - `GET /api/v1/settings` (`VIEWER`+), `POST /api/v1/settings/mode/confirm-token` (`OPERATOR`+, 30s single-use token), `POST /api/v1/settings/mode` (`OPERATOR`+ / `ADMIN` for `LIVE_AUTOMATIC`; `{ target_mode, reason, confirmation_token?, feed_state? }`), `PATCH /api/v1/settings/preferences` (`OPERATOR`+; `{ display_timezone }`).

### 1.4 ULTRON Lab, Registry & Reports
- **`/api/v1/backtests`**:
  - `POST /` — Dispatch isolated `LabRunner` backtest (`RESEARCHER`+; `{ strategy_ids, symbols, timeframe, params?, assumptions?, bars_limit?, version_id? }`).
  - `GET /` — List persisted `BacktestRunORM` summaries (`{ backtests, count }`, `VIEWER`+).
  - `GET /holdouts` — List locked final holdout slices (`{ holdouts, count }`, `VIEWER`+).
  - `GET /{backtest_id}` — Inspect persisted `BacktestRunORM` metadata, assumptions, and metrics (`VIEWER`+).
  - `POST /validate` — Run Walk-Forward, Purged CV, Monte Carlo, Block Bootstrap (`block_bootstrap`), Sensitivity (`parameter_sensitivity`), Stability (`parameter_stability`), Cost Stress, DSR & PBO (`RESEARCHER`+).
- **`/api/v1/experiments`**:
  - `POST /sweep` — Run isolated Optuna/grid sweep (`RESEARCHER`+, persists all trials including failures).
  - `GET /` (`{ experiments, count }`, `VIEWER`+), `GET /{experiment_id}/trials` (`{ experiment_id, trials, count }`, `VIEWER`+).
  - `POST /self-improvement/run` (`RESEARCHER`+), `GET /self-improvement/cycles` (`{ cycles, count }`, `VIEWER`+).
- **`/api/v1/shadow`**:
  - `GET /positions` (`{ positions, count }`, `VIEWER`+), `GET /evaluations` (`{ evaluations, count }`, `VIEWER`+), `POST /step` (`RESEARCHER`+; `{ strategy_id, version_id, symbols, timeframe, bars_limit? }`).
- **`/api/v1/registry`**:
  - `GET /strategies` (`VIEWER`+), `GET /versions` (`{ versions, count }`, `VIEWER`+), `POST /versions` (`RESEARCHER`+).
  - `POST /versions/{version_id}/transition` — RBAC-gated 12-state transitions (`RESEARCHER` pre-approval, `OPERATOR` approve/reject, `ADMIN` `LIVE_CHAMPION`; `{ target_state, rationale }`).
  - `POST /versions/{version_id}/rollback` — `ADMIN`-only rollback to prior `APPROVED` version (`{ rationale }`).
  - `GET /versions/{version_id}/approvals` — Approval audit history (`{ version_id, approvals, count }`, `VIEWER`+).
- **`/api/v1/reports`**:
  - `POST /generate` (`VIEWER`+; `{ title, include_backtests, include_registry }`), `GET /export?format=csv|json|html|pdf&title=...` (`VIEWER`+, pure-Python PDF 1.4 via `ultron_common.pdf_export`).

---

## 2. WebSocket Streams (`apps/api/src/ultron_api/ws.py`)

All WebSocket endpoints require `VIEWER`+ authentication BEFORE `websocket.accept()`, accepting a JWT via `Authorization: Bearer <jwt>`, `ultron_session` cookie, or `?token=<jwt>` query parameter (closing with code `1008` if unauthorized). All channels emit typed JSON envelopes `{ "type": str, "seq": int, "ts_utc": str, "data": dict }`:
- `WS /ws/market` — Closed bar updates, `replay.step` events, and feed-state changes.
- `WS /ws/signals` — Arbitrated signals (`signals.evaluated`, `signals.updated`), `BLOCKED`/`REJECTED` events, and regime shifts.
- `WS /ws/orders` — Order lifecycle events (`order.submitted`, `order.cancelled`, `order.reconciled`, `orders.updated`, `orders.created`, `position.closed`).
- `WS /ws/system` — Operating-mode changes (`mode.transitioned`), kill-switch alerts (`kill_switch.triggered`, `kill_switch.reset`), and system notifications.
