# AI_AGENT_ARCHITECTURE.md — 17-Agent System, EvidenceStore & LLM Gateway

`packages/ai` (`ultron_ai`) implements ULTRON's **17 logical AI agents**, engineered natively in Python 3.12 with deterministic analytical backing, an ID-cited `EvidenceStore`, a provider-independent `LLMGateway`, strict prompt-injection sanitization, and zero execution or risk-override authority (see [`REPOSITORY_AUDIT.md`](REPOSITORY_AUDIT.md) for Apache-2.0 multi-agent pattern provenance).

---

## 1. Strict Authority & Safety Boundaries

1. **Zero Execution Authority:** `packages/ai` never imports `packages/execution`, `MT5BrokerAdapter`, or `OandaBrokerAdapter`.
2. **Zero Risk Override:** `packages/risk` never imports `packages/ai` or any LLM SDK. Even if an LLM recommends a trade or fails/times out, the deterministic `RiskEngine` enforces all vetoes independently.
3. **No Uncalibrated Sizing:** AI confidence or uncertainty labels (`LOW`, `MEDIUM`, `HIGH`, `INSUFFICIENT_EVIDENCE`) are strictly informational annotations and are **never** translated into lot size or probability of profit.
4. **Full Deterministic Offline Operation:** By default (`ULTRON_LLM_PROVIDER=mock`), `MockDeterministicAdapter` synthesizes structured `AgentReport`s directly from deterministic `packages/intelligence` and `packages/market_data` outputs without any paid API subscription.

---

## 2. The 17 Logical Agents (`packages/ai/agents.py`)

| # | Agent ID (`ALL_AGENT_CLASSES`) | Domain & Analytical Responsibility |
|---|---|---|
| 1 | `MarketStructureAnalyst` | Interprets confirmed `SwingPoint`s, `BOS`/`CHoCH`, `LiquidityPool`/`Sweep`, and `FairValueGap`s. |
| 2 | `TechnicalIndicatorAnalyst` | Evaluates multi-indicator alignment (`EMA`, `RSI`, `ATR`, `MACD`, `ADX`, `BB`/`KC` squeeze, `KER`). |
| 3 | `RegimeClassificationAnalyst` | Summarizes 10-regime probabilities, hysteresis stability, and active `NO_TRADE` flags. |
| 4 | `ForexMacroEconomist` | Analyzes currency strength and central bank / FRED rate differentials (point-in-time). |
| 5 | `GoldMacroAnalyst` | Evaluates `XAUUSD` trend, USD/DXY proxy divergence, and real-yield macro context. |
| 6 | `CalendarEventAnalyst` | Assesses upcoming `EconomicCalendarEvent`s and active pre/post blackout windows. |
| 7 | `SentimentNewsAnalyst` | Triages external headlines/notes after `strip_prompt_injection()` sanitization. |
| 8 | `SessionLiquidityAnalyst` | Analyzes Asia/London/NY session overlaps, session highs/lows, and sweep footprints. |
| 9 | `BullThesisResearcher` | Builds bullish case strictly citing `EvidenceStore` IDs (`[e1]`, `[e2]`). |
| 10 | `BearThesisResearcher` | Builds bearish case strictly citing `EvidenceStore` IDs. |
| 11 | `ThesisDebateModerator` | Synthesizes bull vs bear debate, exposes contradictions, and reports evidence gaps. |
| 12 | `StrategyFitEvaluator` | Maps current `RegimeState` to candidate strategy suitability and decay flags. |
| 13 | `ExecutionCostAnalyst` | Evaluates spread-to-ATR ratio, expected slippage, commission, and swap drag. |
| 14 | `CorrelationExposureAnalyst` | Assesses USD/XAU/cross-pair overlap and portfolio concentration exposure. |
| 15 | `DevilsAdvocateRiskReviewer` | Performs adversarial pre-mortem on failure modes (advisory only; never overrides `RiskEngine`). |
| 16 | `PostTradeJournalReviewer` | Tags closed trades and behavioral patterns for Lab trade memory. |
| 17 | `ResearchHypothesisSynthesizer` | Lab-only agent proposing bounded hypotheses for Layer 3 self-improvement (zero Core access). |

---

## 3. Deterministic `WorkflowGraph` Execution Pipeline (`packages/ai/workflow.py`)

`WorkflowGraph` executes the 17 agents as a cycle-checked directed acyclic graph (DAG) with configurable step/token/time budgets (`WorkflowState`, `WorkflowBudgetError`, `WorkflowCycleError`):

```mermaid
flowchart TB
    Ctx["AgentContext (Closed Bars, IndicatorSnapshot, Structure, Regime, Intel, Calendar, Portfolio)"] --> Ev["EvidenceStore (Content-Addressed e1..eN + SHA-256)"]

    subgraph Stage1["Stage 1: 8 Specialist Analysts (Deterministic Backing)"]
        A1["MarketStructureAnalyst"]
        A2["TechnicalIndicatorAnalyst"]
        A3["RegimeClassificationAnalyst"]
        A4["ForexMacroEconomist"]
        A5["GoldMacroAnalyst"]
        A6["CalendarEventAnalyst"]
        A7["SentimentNewsAnalyst (Sanitized)"]
        A8["SessionLiquidityAnalyst"]
    end

    Ev --> Stage1

    subgraph Stage2["Stage 2: Structured Thesis Debate"]
        A9["BullThesisResearcher"]
        A10["BearThesisResearcher"]
        A11["ThesisDebateModerator"]
        A9 --> A11
        A10 --> A11
    end

    Stage1 --> A9
    Stage1 --> A10

    subgraph Stage3["Stage 3: Fit, Cost, Correlation & Adversarial Review"]
        A12["StrategyFitEvaluator"]
        A13["ExecutionCostAnalyst"]
        A14["CorrelationExposureAnalyst"]
        A15["DevilsAdvocateRiskReviewer"]
    end

    A11 --> Stage3

    subgraph Stage4["Stage 4: Post-Trade & Lab Hypothesis"]
        A16["PostTradeJournalReviewer"]
        A17["ResearchHypothesisSynthesizer (Lab Only)"]
    end

    Stage3 --> Stage4
    Stage4 --> Out["17 Typed AgentReports + ai_runs & ai_evidence Persistence"]
```

---

## 4. `EvidenceStore`, Untrusted Sanitization & `LLMGateway`

### 4.1 `EvidenceStore` (`packages/ai/evidence.py`)
- Every market snapshot, indicator value, calendar event, or sanitized headline added to `EvidenceStore` receives a deterministic ID (`e1`, `e2`, ...) and a `content_sha256`.
- `citations_of(text)` validates that `AgentReport.evidence_ids` reference real entries in `EvidenceStore` and are persisted to `ai_evidence`.
- `sanitize_untrusted_text()` and `sanitize_untrusted_payload()` strip prompt-injection patterns (`ignore previous instructions`, system-role spoofing, hidden control sequences) before any external text enters an agent prompt.

### 4.2 Provider-Independent `LLMGateway` (`packages/ai/gateway.py`)
- **Adapters:** `MockDeterministicAdapter` (`mock`, active offline), `LocalOpenAICompatibleAdapter`, `OpenAIAdapter`, `AnthropicAdapter`, `GeminiAdapter`. Remote adapters fail closed / fall back explicitly when API keys are unconfigured.
- **Prompt Versioning:** `PROMPT_REGISTRY` maps every `agent_id` to an immutable `PromptVersionSpec` (`prompt_version` + SHA-256 hash), recorded in every `AgentReport` and `ai_runs` row.
- **Resilience Controls:**
  - `TokenBudget`: Enforces per-run token ceiling (`ULTRON_LLM_MAX_TOKENS_PER_RUN=16000`) and daily USD budget (`ULTRON_LLM_DAILY_BUDGET_USD=5.0`).
  - `TTLCache`: Deduplicates identical prompt requests within TTL.
  - `CircuitBreaker`: Opens after repeated provider failures, forcing deterministic fallback without hanging Core.
  - Exponential backoff retries (`tenacity`) on `LLMTransientError` + secret redaction on all gateway exceptions.
