# DATABASE_SCHEMA.md — Dual-Database Relational Schema & Lakehouse

ULTRON uses **SQLAlchemy 2.x** and **Alembic** (`migrations/versions/0001_initial_schema.py`) across two strictly separated databases:
- **ULTRON Core DB (`ultron_core`) — 21 normalized tables** (`CORE_DATABASE_URL`, default `sqlite:///data/ultron_core.db` in WAL mode with `busy_timeout=15000`; PostgreSQL role `core_role` in production).
- **ULTRON Lab DB (`ultron_lab`) — 10 normalized tables** (`LAB_DATABASE_URL`, default `sqlite:///data/ultron_lab.db`; PostgreSQL role `lab_role` in production).
- **Parquet + DuckDB Lakehouse (`packages/storage/duckdb_store.py`):** Stores columnar OHLCV bars and tick archives under `data/fixtures/` and `data/replay/`, queried via `query_parquet_sql()`.

---

## 1. Entity-Relationship Diagrams

### 1.1 ULTRON Core Database (21 Tables)

```mermaid
erDiagram
    instruments ||--o{ market_bars_meta : "defines"
    datasets ||--o{ market_bars_meta : "contains"
    broker_accounts ||--o{ orders : "owns"
    broker_accounts ||--o{ positions : "holds"
    broker_accounts ||--o{ portfolio_snapshots : "snapshots"
    signals ||--o{ orders : "triggers"
    orders ||--o{ order_events : "audits"
    orders ||--o{ fills : "executes"
    ai_runs ||--o{ ai_evidence : "cites"
    users_roles ||--o{ user_sessions : "authenticates"

    instruments {
        string canonical_symbol PK
        string base_currency
        string quote_currency
        string asset_class
        float pip_size
        float tick_size
        float tick_value_quote
        float contract_size
        json broker_symbol_map
    }
    broker_accounts {
        string account_id PK
        string adapter_name
        string operating_mode
        float balance
        float equity
        float free_margin
        bool reconciliation_required
    }
    signals {
        string signal_id PK
        string strategy_id
        string symbol
        string action
        string status
        string regime
        string signal_fingerprint
    }
    orders {
        string order_id PK
        string client_order_id UK
        string account_id FK
        string signal_id FK
        string status
        float requested_lots
        float filled_lots
    }
    fills {
        string fill_id PK
        string order_id FK
        float lots
        float price
        float commission_acct
    }
    positions {
        string position_id PK
        string account_id FK
        string symbol
        string side
        string status
        float lots
        float realized_pnl_acct
    }
```

### 1.2 ULTRON Lab Database (10 Tables)

```mermaid
erDiagram
    strategies ||--o{ strategy_versions : "versions"
    strategy_versions ||--o{ strategy_approvals : "audits"
    experiments ||--o{ experiment_trials : "records"

    strategies {
        string strategy_id PK
        string name
        string family
        bool is_hypothesis
    }
    strategy_versions {
        string version_id PK
        string strategy_id FK
        string version
        string state
        string config_sha256
        json dataset_provenance
        json validation_metrics
        string rollback_parent_version_id
    }
    strategy_approvals {
        string approval_id PK
        string version_id FK
        string from_state
        string to_state
        string actor
        string actor_role
    }
    holdout_locks {
        string lock_id PK
        string dataset_id
        string slice_sha256
        int access_count
        bool locked
    }
    experiments {
        string experiment_id PK
        string strategy_id
        string objective_metric
        string status
    }
    experiment_trials {
        string trial_id PK
        string experiment_id FK
        int trial_number
        string status
        string failure_reason
    }
    backtest_runs {
        string backtest_id PK
        string strategy_id
        string engine_type
        json assumptions_json
        json metrics_json
    }
    self_improvement_cycles {
        string cycle_id PK
        string strategy_id
        int diagnosis_sample_size
        string outcome
        string recommended_version_id
    }
    shadow_positions {
        string shadow_position_id PK
        string version_id
        string symbol
        float pnl_acct
    }
    shadow_evaluations {
        string evaluation_id PK
        string version_id
        int trades_count
        string recommendation
    }
```

---

## 2. Complete Table Inventory

### Core Tables (`CoreBase`, 21 Tables)
1. `instruments` — Full FX/Gold `InstrumentSpec` metadata.
2. `broker_accounts` — Authoritative balance, equity, margin, and `reconciliation_required` lock flag.
3. `datasets` — Versioned CSV/Parquet dataset manifests (`sha256`, `quality_passed`, `quality_report`).
4. `market_bars_meta` — Unique `(symbol, timeframe, open_time_utc)` bar index + `feed_state`.
5. `economic_calendar_events` — Point-in-time releases (`available_at_utc`, `revision_seq`, `actual`, `forecast`, `previous`, `revised_previous`).
6. `macro_series` — Point-in-time macro indicators (`series_id`, `available_at_utc`, `revision_seq`).
7. `operating_mode_audit` — Immutable history of `OperatingModeStateMachine` transitions.
8. `signals` — All generated/arbitrated signals (`action`, `status`, `regime`, `signal_fingerprint`).
9. `orders` — Durable order state (`client_order_id` unique key, `status`, `requested_lots`, `filled_lots`).
10. `order_events` — Append-only order state transition audit trail.
11. `fills` — Individual execution fills (`broker_deal_id`, `price`, `commission_acct`, `slippage_pips`).
12. `positions` — Open and closed positions with SL/TP, swap, commission, and realized/unrealized PnL.
13. `portfolio_snapshots` — Time-series equity, balance, margin, open risk %, drawdown %, and exposure JSON.
14. `risk_decisions` — Every `RiskEngine` approval/veto decision (`veto_reasons`, `checks_passed`).
15. `kill_switch_state` — Persistent emergency halt flag (`active`, `reason`, `triggered_by`).
16. `journal_entries` — Operator/analyst trade journal notes, tags, and post-trade reviews.
17. `ai_runs` — Persisted `AgentReport`s (`prompt_version`, `provider_mode`, `uncertainty`, `evidence_ids`, `token_usage`).
18. `ai_evidence` — Content-addressed (`content_sha256`) citations referenced by `ai_runs`.
19. `audit_logs` — Security, RBAC, and operational audit trail.
20. `users_roles` — PBKDF2-hashed user accounts and RBAC roles (`VIEWER`, `RESEARCHER`, `OPERATOR`, `ADMIN`).
21. `user_sessions` — JWT `jti` session records with expiration and revocation state.

### Lab Tables (`LabBase`, 10 Tables)
1. `strategies`, 2. `strategy_versions`, 3. `strategy_approvals`, 4. `holdout_locks`, 5. `backtest_runs`, 6. `experiments`, 7. `experiment_trials`, 8. `self_improvement_cycles`, 9. `shadow_positions`, 10. `shadow_evaluations`.

---

## 3. Migrations & Scope Filtering (`migrations/env.py`)

`alembic upgrade head` (and `alembic downgrade`) applies `0001_initial_schema.py` cleanly to both `CORE_DATABASE_URL` and `LAB_DATABASE_URL` (using `ultron_db_scope` attribute `"core"`, `"lab"`, or `"all"`), ensuring PostgreSQL deployments bind `core_role` strictly to `ultron_core` and `lab_role` strictly to `ultron_lab`.
