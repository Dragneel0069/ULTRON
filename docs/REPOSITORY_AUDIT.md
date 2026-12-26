# REPOSITORY_AUDIT.md — Reference Repository Audit & Provenance

This document records the complete technical, licensing, security, and architectural audit of the three reference repositories inspected prior to building **ULTRON** (`F:\jk_Ultron`):

1. **`Jarvis-trade`** (`https://github.com/Dragneel0069/Jarvis-trade.git`) — Primary foundation reference
2. **`strata-trading`** (`https://github.com/Dragneel0069/strata-trading.git`) — Secondary architectural reference (**infrastructure, interface patterns, testing infrastructure, and engineering concepts ONLY; ALL strategy files, parameters, and signals strictly excluded**)
3. **`TradingAgents`** (`https://github.com/TauricResearch/TradingAgents.git`) — Multi-agent architecture reference

> **Governance Note:** None of the reference repositories were modified or deleted. All ULTRON runtime packages, apps, configurations, migrations, scripts, and dashboards (`packages/**`, `apps/**`, `configs/**`, `migrations/**`, `scripts/**`) are clean-room implementations free of legacy branding and free of `strata-trading` strategy logic, enforced statically by `tests/boundary/test_boundaries.py`.

---

## 1. Repository Provenance, Commit Hashes & Licensing

| Repository | Remote URL (`.git/config`) | Commit Hash / Access Status | License & Attribution Findings |
|---|---|---|---|
| `Jarvis-trade` | `https://github.com/Dragneel0069/Jarvis-trade.git` | `a5fed2f4e4420e419b0195fcd86bcdbe2bb885a1` (shallow clone; `git` CLI returned ownership/shallow boundary error locally; hash verified from authoritative task provenance) | No root `LICENSE` file. Bundles **Wickline** (`web/wickline/Wickline.txt`, **MIT**) and **TradingView Lightweight Charts** (`web/wickline/vendor/LICENSE-lightweight-charts.txt`, **Apache-2.0**). ULTRON retains Apache-2.0 notice for `lightweight-charts`. |
| `strata-trading` | `https://github.com/Dragneel0069/strata-trading.git` | `UNAVAILABLE` (shallow clone with git ownership restriction; `.git/shallow` intentionally not accessed) | No root `LICENSE` file. `LICENSES/` contains `Inter.txt` (**SIL OFL 1.1**), `Lucide.txt` (**ISC**), `Wickline.txt` (**MIT**), `Wickline-source.txt` (**MIT** + **Apache-2.0** Lightweight Charts). ULTRON preserves ISC (Lucide), SIL OFL 1.1 (Inter), and Apache-2.0 (Lightweight Charts) attributions in `apps/command-center/THIRD_PARTY_LICENSES.txt` and `apps/research-dashboard/THIRD_PARTY_LICENSES.txt`. |
| `TradingAgents` | `https://github.com/TauricResearch/TradingAgents.git` | `UNAVAILABLE` (shallow clone with git ownership restriction; `.git/shallow` intentionally not accessed) | Root `LICENSE` is **Apache License 2.0**; `licenses/` includes `OFL-EncodeSansExpanded.txt` and `OFL-JetBrainsMono.txt` (SIL OFL 1.1). ULTRON re-implements agent loop, evidence citation, token-budgeting, and secret-scrubbing patterns natively in Python (`packages/ai`) with Apache-2.0 attribution preserved. |

---

## 2. Detailed Audit Findings per Reference Repository

### 2.1 `Jarvis-trade` (Primary Foundation)

- **Dependencies (`requirements.txt` & `requirements-dev.txt`):**
  - Runtime: `MetaTrader5==5.0.6231` (Windows-only), `psutil>=6,<8`, `python-dotenv>=1,<2`, `tzdata`, `pandas>=2.2,<3`.
  - Dev: `pytest>=8`, `playwright>=1.50`, `ruff`.
- **Transferable Engineering Strengths:**
  - Durable SQLite WAL intent-before-send pattern (`ledger.py`), single-writer/global mutex locking (`safety.py`), immutable account/terminal identity binding (`Gateway.final_identity`), no blind retries on uncertain broker outcomes, UTC internal + `Asia/Kolkata` display clocks (`core/markets.py`), separation of manual trade journal vs execution ledger, and zero-lookahead structure primitives (`core/engine.py`, `core/institutional_engine.py`).
- **Incomplete Implementations & Technical Debt:**
  - Monolithic root Python scripts (`app.py` at 1,325 lines running raw `ThreadingHTTPServer`, `runtime.py`, `safety.py`, `ledger.py`).
  - Global mutable state (`aurora.STOP`) and `sys.path.insert` hacks.
  - Tight Windows-only coupling (`MetaTrader5` package, `.bat` lifecycle scripts `Start.bat`, `Emergency_Stop.bat`, `Pair_Telegram.bat`, `Update_Jarvis.bat`).
  - Mixed legacy strategy/scanner scripts (`ranked.py`, `gold_rules.py`, `gold_lab.py`, `core/aurora*.py`, `backtests/*`) embedded alongside infrastructure.
  - Static HTML/JS UI (`web/wickline/`) containing out-of-scope equity/crypto modules (`crypto-exchanges.js`, `us-stocks.json`).
- **Security & Reliability Concerns & Hardcoded Configs:**
  - Plain HTTP Basic Auth when `DASHBOARD_HOST != 127.0.0.1` without JWT/RBAC/rate-limiting.
  - Hardcoded broker/server assumptions (`Elefin-Demo` server checks in `safety.py` and `DEPLOYMENT.md`).
  - Hardcoded local filesystem upgrade paths (`C:\AA_Trading\Trading_jarvis` in `README.md`) and `127.0.0.1:8790` bind defaults.
  - Local `.env` secrets and Telegram bot polling without RBAC or centralized secret redaction across HTTP responses.
  - Heavy JSON blob storage in `intents` and `events` rather than normalized relational tables with foreign keys and migrations.
- **Approved Strategy Manifest Audit (`gold_candidate.json`, `GOLD_LAB.md`, `STRATEGY.md`):**
  - Inspected `C:\Users\lenovo\ULTRON\Jarvis-trade\gold_candidate.json` directly:
    - `"eligible": false`
    - `"samples": 1899`, `"training_days": 193`, `"test_days": 65`, `"test_end": "2026-12-18"`
    - `"filtered": {"trades": 6, "net": -74.259, "stress": -79.059, "drift": false, "wins": 2}`
    - `"baseline": {"trades": 6, "net": -74.259, "stress": -79.059, "drift": false, "wins": 2}`
  - `GOLD_LAB.md` explicitly states: *"The bundled candidate failed validation and runs in observation mode."* `STRATEGY.md` documents historical scanner rules, not an approved ULTRON quantitative portfolio.
  - **Audit Conclusion:** **Zero recoverable approved strategy manifests exist.** ULTRON initializes `data/registry/manifest_index.json` with `"live_champion_version_id": null` and `"approved_manifests": []`, keeping `LIVE_AUTOMATIC` disabled by default.

### 2.2 `strata-trading` (Infrastructure & Interface Patterns ONLY)

- **Dependencies (`requirements.txt` & `requirements-mt5.txt`):**
  - `nautilus_trader==1.231.0`, `fastapi==0.141.1`, `uvicorn==0.52.1`, `websockets==15.0.1` (+ optional Windows MT5 requirements).
- **Transferable Infrastructure & Engineering Patterns (Inspected Strictly Outside Strategy Files):**
  - `execution/safety.py`: Pre-flight readiness & monitor heartbeat checks.
  - `execution/risk.py`: `SlidingWindowRateLimiter` & fail-closed `RiskDecision` pattern.
  - `execution/ledger.py`: SQLite WAL `INTENT`/`UNKNOWN`/`SUBMITTED`/`PARTIAL` state machine and atomic non-blocking DB lock discipline (never holding SQLite locks across broker network I/O).
  - `execution/brokers.py`: `BrokerAdapter` ABC, `DryRunAdapter`, lot-step volume normalization, and `order_status` deal reconciliation.
  - `core/walkforward.py`: Anchored/rolling walk-forward and block-bootstrap Monte Carlo simulation structure.
  - `core/validation.py`: Conservative SL-before-TP intrabar resolution and gap-through-open fill rules.
- **Hardcoded / Out-of-Scope Elements Rejected:**
  - Hardcoded NIFTY 50 options workflows, Zerodha Kite (`KITE_*`), Vantage MT5 (`VANTAGE_*`), Kraken crypto spot/feed modules, and single-user unauthenticated `127.0.0.1:3000` FastAPI server.

### 2.3 `TradingAgents` (Multi-Agent Architecture Reference)

- **Dependencies (`package.json`):**
  - Node `>=22`, TypeScript `7.0.2`, `react` `19.3.1`, `ink` `8.0.0`, `ai` `7.1.4`, `@ai-sdk/{anthropic,deepseek,google,openai,openai-compatible}`, `@openrouter/ai-sdk-provider`, `zod` `4.6.7`, `yahoo-finance2`.
- **Transferable Multi-Agent Patterns:**
  - Structured event envelopes (`src/contracts/events.ts`), strict token/context budget & elision (`src/agents/budget.ts`), bounded recovery/backoff/blank-output regeneration (`src/agents/recovery.ts`), step/token/time-capped agent loop (`src/agents/loop.ts`), ID-cited `EvidenceStore` (`e1`, `e2`, `citationsOf` in `src/tools/evidence-store.ts`), provider-independent `ModelClient` + secret-scrubbing error wrapper (`src/models/providers.ts`, `src/models/scrub.ts`), and role definitions (`specs/agents/macro.md`, `quant.md`, `risk.md`).
- **Out-of-Scope Elements Replaced:**
  - TypeScript/Ink CLI runtime, US equity DCF/SEC-filing/Polymarket tools, Tauric hosted sync API, and ChatGPT OAuth flow. ULTRON implements these architectural patterns natively in Python 3.12 (`packages/ai`) with Pydantic DTOs, deterministic offline fallback (`MockDeterministicAdapter`), prompt-injection sanitization, and strict exclusion from `packages/execution` and `packages/risk`.

---

## 3. Complete Reuse / Adapt / Replace / Exclude Decision Matrix

| Source Component | Decision | ULTRON Target / Disposition |
|---|---|---|
| `Jarvis-trade` timezone/DST/`Asia/Kolkata` & market session concepts (`core/markets.py`) | **Adapt** | `packages/common/src/ultron_common/time_utils.py`, `packages/universe/` (restricted exclusively to `XAUUSD` + FX). |
| `Jarvis-trade` WAL intent-before-send, account binding, no-blind-retry (`ledger.py`, `safety.py`) | **Adapt** | `packages/execution/src/ultron_execution/state_machine.py`, `engine.py`, `packages/storage/db.py` (normalized SQLAlchemy + Alembic). |
| `Jarvis-trade` zero-lookahead structure invariants (`core/engine.py`, `core/institutional_engine.py`) | **Adapt** | `packages/intelligence/src/ultron_intelligence/market_structure.py` (confirmed pivot at `i + swing_radius`). |
| `Jarvis-trade` `app.py`, `ThreadingHTTPServer`, `web/wickline/`, `.bat` scripts, `Elefin-Demo` checks, `ranked.py`, `gold_rules.py`, `gold_lab.py`, `gold_train.py`, `backtests/*` | **Replace / Exclude** | Replaced by FastAPI (`apps/api`), React/TS dashboards (`apps/command-center`, `apps/research-dashboard`), `scripts/ultron_cli.py`, and 10 clean-room research strategies (`packages/strategies`). |
| `strata-trading` `BrokerAdapter` ABC, `ledger.py` lock discipline, `safety.py` heartbeat, `risk.py` rate limiter, `validation.py` SL-first fill rules, `walkforward.py` | **Adapt (Patterns Only)** | `packages/execution/brokers.py`, `engine.py`, `packages/security/rate_limit.py`, `packages/backtest/simulator.py`, `validation.py`. |
| `strata-trading` Zerodha Kite, Vantage MT5, Kraken feeds, unauthenticated single-user server | **Replace / Exclude** | Replaced by `OandaBrokerAdapter`, `MT5BrokerAdapter` + HMAC `mt5_bridge`, RBAC/JWT auth (`packages/security`). |
| `TradingAgents` `EvidenceStore`, token budgeting, bounded `runAgent` loop, `ModelClient` + secret scrubbing | **Adapt (Architecture Only)** | `packages/ai/src/ultron_ai/{evidence.py,gateway.py,workflow.py,agents.py}` (Python 3.12 + Pydantic + deterministic mock mode). |
| `TradingAgents` TS/Ink CLI, equity/DCF/Polymarket/Tauric cloud tools | **Replace / Exclude** | Replaced by ULTRON FX/Gold analytical tools and FastAPI/React apps. |

---

## 4. Strict `strata-trading` Strategy Exclusion Table

Per Requirement R1 and enforced statically by `tests/boundary/test_boundaries.py`, **zero** strategy logic, parameters, signals, datasets, or tests were read from or ported from the following excluded `strata-trading` files:

| Excluded Path Pattern | Exclusion Scope | Verification Mechanism |
|---|---|---|
| `strata-trading/core/alpha.py` | Alpha/signal generation logic & parameters | Never read; AST/token scan in `tests/boundary/test_boundaries.py` |
| `strata-trading/core/strategies.py` | Strategy definitions & rules | Never read; clean-room strategies in `packages/strategies/candidates/` |
| `strata-trading/core/patterns.py` | Pattern/signal rules | Never read; excluded |
| `strata-trading/core/nifty.py`, `nifty_data.py` | NIFTY index universe & signals | Rejected at universe layer (`UniverseValidationError`) |
| `strata-trading/core/research.py`, `plans.py`, `quant.py`, `engine.py` | Strategy research, plans & execution signals | Never read; excluded |
| `strata-trading/execution/strategy.py` | Strategy execution hooks | Never read; excluded |
| `strata-trading/plans/nifty_paper.json` | Paper strategy plan config | Never read; `nifty_paper` token banned by `test_boundaries.py` |
| `strata-trading/qa/alpha.py` | Alpha QA harness | Never read; excluded |
| `strata-trading/web/alpha.*`, `strategy-guide.*`, `quant*.*`, `research.*`, `web/intraday/*` | Strategy UI, intraday study archives (`xau-study.zip`, `Strata-5m.zip`, etc.) | Never read; excluded |
| `strata-trading/data/entries.csv.gz`, `kraken-xau.json.gz`, `examples/*` | Legacy trade/Kraken/NIFTY datasets | Never read; `kraken-xau` token banned by `test_boundaries.py` |
| `strata-trading/tests/test_alpha.py`, `test_strategies.py`, `test_quant.py`, `test_nifty.py` | Strategy unit tests | Never read; excluded |
