# SELF_IMPROVEMENT_ENGINE.md — 6-Layer Controlled Research & Adaptation

`packages/lab_engine/src/ultron_lab_engine/self_improvement.py` implements ULTRON's **6-layer controlled self-improvement system**. It diagnoses strategy deterioration from empirical trade memory, runs isolated experiments, validates candidates independently, and recommends challengers for shadow evaluation and human approval—**without ever auto-rewriting production code, auto-promoting to live, relaxing risk limits, or altering AI permissions**.

---

## 1. Architecture & Hard Guardrails

```mermaid
flowchart TB
    L1["Layer 1: Trade Memory & Attribution<br/>(Core Paper closed positions + Lab Shadow closed positions)"]
    L2["Layer 2: Performance Diagnosis<br/>(Requires N >= 30 trades; regime/session/slippage attribution)"]
    L3["Layer 3: Constrained Hypothesis Generator<br/>(Bounded param deltas; FORBIDDEN_PARAM_KEYS rejected)"]
    L4["Layer 4: Isolated Lab Experimentation<br/>(ExperimentRunner + Optuna; logs ALL trials incl. failures)"]
    L5["Layer 5: Independent Validation Gate<br/>(Walk-Forward, Purged CV, HoldoutGuard, 2x Cost Stress, DSR, PBO)"]
    L6["Layer 6: Controlled Adaptation<br/>(Either NO_IMPROVEMENT_JUSTIFIED OR Challenger -> PENDING_APPROVAL)"]
    Human["Human RBAC Gate (OPERATOR -> APPROVED, ADMIN -> LIVE_CHAMPION)"]

    L1 --> L2
    L2 -- "N < 30" --> NoChange["Conclude INSUFFICIENT_SAMPLE (No Adaptation)"]
    L2 -- "N >= 30 & Decay Detected" --> L3 --> L4 --> L5
    L5 -- "Validation Failed" --> Reject["Conclude NO_IMPROVEMENT_JUSTIFIED"]
    L5 -- "All Gates Passed" --> L6 --> Human
```

### Non-Negotiable Safety Guardrails (`FORBIDDEN_PARAM_KEYS`)
- **Zero Code Self-Modification (`auto_rewrite_code: false`):** Layer 3 modifies bounded strategy parameters only (`Hypothesis`), never Python source files.
- **Zero Risk Relaxation (`allow_risk_relaxation: false`):** Any hypothesis touching `FORBIDDEN_PARAM_KEYS` (`max_risk_per_trade`, `risk_per_trade_pct`, `max_leverage`, `max_drawdown_halt_pct`, `daily_loss_limit_pct`, `disable_stop_loss`, `kill_switch`, `ai_permissions`, `auto_promote_live`, `auto_rewrite_code`) is rejected immediately.
- **Zero Auto-Promotion (`auto_promote_live: false`):** Layer 6 at most creates a `StrategyVersionORM` in `PENDING_APPROVAL` and logs a `SelfImprovementCycleORM` row.

---

## 2. Detailed Layer Specifications

1. **Layer 1 — Trade Memory (`load_trade_memory`):** Combines closed `PAPER` trades from Core DB (`positions`) with closed `SHADOW` trades from Lab DB (`shadow_positions`), attributing PnL by `MarketRegime`, trading session, commission drag, and slippage.
2. **Layer 2 — Performance Diagnosis (`diagnose_performance`):** Enforces a hard minimum sample size of **`min_trades_for_diagnosis = 30`** (`configs/lab.default.yaml`). Below 30 trades, diagnosis refuses to overreact to noise and halts cleanly. Above 30 trades, it measures expectancy decay, drawdown breach, regime concentration loss, or cost drag.
3. **Layer 3 — Constrained Hypothesis Generation (`generate_hypotheses`):** Translates diagnosed weaknesses (e.g., excessive whipsaw losses or elevated cost drag) into bounded parameter search spaces validated against `FORBIDDEN_PARAM_KEYS`.
4. **Layer 4 — Isolated Lab Experimentation (`ExperimentRunner`):** Runs Optuna/grid trials inside subprocess isolation (`SubprocessRunnerConfig`: timeout `300s`, memory `2048 MB`) and persists **every** trial—including failed or erroring trials (`status="FAILED"`, `failure_reason`)—into `experiments` and `experiment_trials` (plus optional MLflow/local artifact directories under `data/experiments/`).
5. **Layer 5 — Independent Validation (`ValidationGateConfig`):** Evaluates top trial candidates using Walk-Forward positive fold ratio, Purged/Embargoed CV, `HoldoutGuard`, 2×–3× Cost Stress survival, DSR, and PBO thresholds.
6. **Layer 6 — Controlled Adaptation:** If no candidate beats the incumbent across out-of-sample and stress criteria, the cycle explicitly concludes `NO_IMPROVEMENT_JUSTIFIED` (zero forced changes). Only if all gates pass does it register a `StrategyVersion` challenger into `PENDING_APPROVAL` for human `OPERATOR`/`ADMIN` review and `ShadowEvaluator` forward tracking.
