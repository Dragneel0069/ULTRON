# OBSERVABILITY_AND_ALERTS.md — Structured Logging, Metrics, Tracing & Audits

`packages/observability` (`ultron_observability`) provides structured JSON logging, Prometheus metrics, OpenTelemetry tracing hooks, and an immutable operational audit trail—operating cleanly offline without requiring external collectors while integrating seamlessly with Prometheus and Grafana (`infrastructure/docker-compose.yml`).

---

## 1. Structured JSON Logging (`logging.py`)

Configured via `configs/logging.yaml` and `configure_logging()`:
- **Format:** JSON (`structlog`) with UTC ISO-8601 timestamps (`utc_timestamps: true`).
- **Secret Redaction:** `_redact_structlog_event` and `SecretRedactingFilter` automatically mask sensitive fields (`api_key`, `api_token`, `password`, `secret`, `token`, `authorization`, `jwt`, `private_key`, `hmac_secret`).
- **Handlers:** Console (`stdout`) + rotating file handler (`logs/ultron.log`, 10 MB × 5 backups).

---

## 2. Prometheus Metrics (`metrics.py` & `/metrics`)

`MetricsRegistry` (`DEFAULT_METRICS`, namespace `ultron`) provides a thread-safe in-process registry exposed at `GET /metrics` in Prometheus text exposition format `0.0.4` (scraped every 15s by `infrastructure/prometheus/prometheus.yml`):

| Metric Name | Type | Labels / Purpose |
|---|---|---|
| `ultron_api_requests_total` | Counter | `method`, `path` — Total HTTP requests handled by FastAPI. |
| `ultron_api_unhandled_errors_total` | Counter | Total unhandled server exceptions. |
| `ultron_operating_mode_transitions_total` | Counter | Mode switches and automated safety downgrades. |
| `ultron_orders_submitted_total` | Counter | Orders submitted across adapters. |
| `ultron_risk_vetoes_total` | Counter | Risk engine rejections by rule/reason. |
| `ultron_kill_switch_active` | Gauge | `1.0` when emergency kill switch is engaged, `0.0` otherwise. |
| `ultron_feed_stale_seconds` | Gauge | Age of latest closed bar/tick per symbol. |

---

## 3. OpenTelemetry Tracing (`tracing.py`)

`TracerWrapper` wraps `opentelemetry-api` and `opentelemetry-sdk` spans around Core execution ticks, AI workflow DAG runs, and Lab backtest/sweep executions without blocking if no external OTLP exporter is attached.

---

## 4. Audit Logging & Alert Conditions (`audit.py`)

`AuditLogger` writes structured `AuditEvent`s to both structured logs and Core DB `audit_logs` (`audit_id`, `actor`, `role`, `action`, `resource`, `outcome`, `details_json`, `ts_utc`).

### Critical Operational Alert Triggers
1. **Kill Switch Engaged (`kill_switch_state.active == True`):** Immediately halts new orders, auto-downgrades `LIVE_AUTOMATIC`/`SEMI_AUTOMATIC` → `SIGNAL_ONLY`, and emits a `/ws/system` alert.
2. **Order Reconciliation Freeze (`RECONCILIATION_REQUIRED`):** Triggered by `UNKNOWN_OUTCOME` or startup mismatch; freezes affected account/symbol until resolved by `ReconcileService` or `OPERATOR`/`ADMIN`.
3. **Feed Degradation / Stale Quote (`FeedDegradedError`):** Surfaced immediately in `System Health`, `/api/v1/market/feed-status`, and `/ws/system` with exact `DataFeedState` (`OFFLINE` / `DELAYED`).
4. **LLM Budget / Circuit Breaker Trip:** Logs `ai_runs` degradation and switches automatically to `MockDeterministicAdapter` fallback.
5. **Strategy Degradation (`LIVE_CHAMPION` → `DEGRADED`):** Logged to `strategy_approvals` and surfaced in `Strategy Registry & Approvals`.
