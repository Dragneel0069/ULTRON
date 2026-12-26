"""All 17 ULTRON logical AI agents backed by deterministic analytical services and LLMGateway."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from datetime import datetime
from typing import Any, ClassVar, Literal

import numpy as np
from pydantic import BaseModel, Field

from ultron_ai.evidence import (
    EvidenceStore,
    bounded_ai_run_pk,
    sanitize_untrusted_payload,
    sanitize_untrusted_text,
)
from ultron_ai.gateway import (
    PROMPT_REGISTRY,
    LLMGateway,
    LLMRequest,
    StructuredAgentEnhancement,
)
from ultron_ai.workflow import WorkflowExecutionResult, WorkflowGraph, WorkflowState
from ultron_common.enums import MarketSession, SignalAction, Timeframe
from ultron_common.schemas import (
    AgentReport,
    Bar,
    EconomicCalendarEvent,
    MacroSeriesPoint,
    RegimeState,
    Signal,
)
from ultron_common.time_utils import classify_market_session, ensure_utc, now_utc
from ultron_universe.instruments import InstrumentSpec, default_universe

UncertaintyLevel = Literal["LOW", "MEDIUM", "HIGH", "INSUFFICIENT_EVIDENCE"]


class AgentContext(BaseModel):
    """Typed context shared across the 17 logical agents without coupling to M2/M4 internals."""

    run_id: str
    symbol: str = "EURUSD"
    timeframe: Timeframe = Timeframe.H1
    as_of_utc: datetime = Field(default_factory=now_utc)
    bars: list[Bar] = Field(default_factory=list)
    cross_bars: dict[str, list[Bar]] = Field(default_factory=dict)
    indicators: dict[str, Any] = Field(default_factory=dict)
    market_structure: dict[str, Any] = Field(default_factory=dict)
    regime: RegimeState | None = None
    forex_intel: dict[str, Any] = Field(default_factory=dict)
    gold_intel: dict[str, Any] = Field(default_factory=dict)
    macro_series: list[MacroSeriesPoint] = Field(default_factory=list)
    calendar_events: list[EconomicCalendarEvent] = Field(default_factory=list)
    news_items: list[dict[str, Any]] = Field(default_factory=list)
    candidate_signals: list[Signal] = Field(default_factory=list)
    portfolio_state: dict[str, Any] = Field(default_factory=dict)
    trade_journal: list[dict[str, Any]] = Field(default_factory=list)
    instrument_spec: InstrumentSpec | None = None
    prior_reports: dict[str, AgentReport] = Field(default_factory=dict)
    allow_llm_enhancement: bool = True
    lab_mode: bool = False

    def closed_bars(self, bars: Sequence[Bar] | None = None) -> list[Bar]:
        """Return strictly closed bars at or before as_of_utc (zero lookahead)."""
        cutoff = ensure_utc(self.as_of_utc)
        src = self.bars if bars is None else bars
        filtered = [b for b in src if b.is_closed and b.close_time_utc <= cutoff]
        filtered.sort(key=lambda b: b.close_time_utc)
        return filtered

    def pit_macro(self) -> list[MacroSeriesPoint]:
        """Return latest point-in-time revision per (series_id, period_label) known at as_of_utc."""
        cutoff = ensure_utc(self.as_of_utc)
        latest: dict[tuple[str, str], MacroSeriesPoint] = {}
        for pt in self.macro_series:
            if pt.available_at_utc <= cutoff:
                key = (pt.series_id, pt.period_label)
                prev = latest.get(key)
                if prev is None or (pt.revision_seq, pt.available_at_utc) > (
                    prev.revision_seq,
                    prev.available_at_utc,
                ):
                    latest[key] = pt
        return sorted(latest.values(), key=lambda p: (p.release_time_utc, p.period_label))

    def pit_calendar(self) -> list[EconomicCalendarEvent]:
        """Return point-in-time calendar events known at or before as_of_utc."""
        cutoff = ensure_utc(self.as_of_utc)
        latest: dict[str, EconomicCalendarEvent] = {}
        for ev in self.calendar_events:
            if ev.available_at_utc > cutoff:
                continue
            prev = latest.get(ev.event_id)
            if prev is None or (ev.revision_seq, ev.available_at_utc) > (
                prev.revision_seq,
                prev.available_at_utc,
            ):
                latest[ev.event_id] = ev
        return sorted(latest.values(), key=lambda e: e.release_time_utc)

    def resolve_spec(self) -> InstrumentSpec | None:
        if self.instrument_spec is not None:
            return self.instrument_spec
        try:
            return default_universe().get(self.symbol)
        except Exception:
            return None


# ============================================================================
# Deterministic Analytical Services (Zero LLM dependency)
# ============================================================================


def _ema_last(values: np.ndarray, period: int) -> float | None:
    if len(values) < period or period <= 0:
        return None
    alpha = 2.0 / (period + 1.0)
    ema = float(np.mean(values[:period]))
    for v in values[period:]:
        ema = alpha * float(v) + (1.0 - alpha) * ema
    return ema


def _atr_last(bars: Sequence[Bar], period: int = 14) -> float | None:
    if len(bars) < period + 1:
        return None
    trs: list[float] = []
    for idx in range(1, len(bars)):
        hi = bars[idx].high
        lo = bars[idx].low
        prev_c = bars[idx - 1].close
        tr = max(hi - lo, abs(hi - prev_c), abs(lo - prev_c))
        trs.append(tr)
    arr = np.asarray(trs, dtype=float)
    atr = float(np.mean(arr[:period]))
    for tr_val in arr[period:]:
        atr = ((period - 1) * atr + float(tr_val)) / period
    return atr


def _rsi_last(closes: np.ndarray, period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    diffs = np.diff(closes)
    gains = np.where(diffs > 0, diffs, 0.0)
    losses = np.where(diffs < 0, -diffs, 0.0)
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))
    for i in range(period, len(diffs)):
        avg_gain = (avg_gain * (period - 1) + float(gains[i])) / period
        avg_loss = (avg_loss * (period - 1) + float(losses[i])) / period
    if avg_loss <= 1e-12:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _compute_causal_swings(bars: Sequence[Bar], radius: int = 2) -> dict[str, Any]:
    """Identify confirmed causal swing highs/lows (only confirmed at bar i + radius)."""
    if len(bars) < 2 * radius + 3:
        return {"swing_highs": [], "swing_lows": [], "structure_bias": "NEUTRAL", "bos_count": 0}

    highs: list[dict[str, Any]] = []
    lows: list[dict[str, Any]] = []
    n = len(bars)
    for i in range(radius, n - radius):
        win_hi = max(b.high for b in bars[i - radius : i + radius + 1])
        win_lo = min(b.low for b in bars[i - radius : i + radius + 1])
        if bars[i].high == win_hi and sum(1 for b in bars[i - radius : i + radius + 1] if b.high == win_hi) == 1:
            highs.append({"bar_index": i, "confirmed_at": i + radius, "price": bars[i].high})
        if bars[i].low == win_lo and sum(1 for b in bars[i - radius : i + radius + 1] if b.low == win_lo) == 1:
            lows.append({"bar_index": i, "confirmed_at": i + radius, "price": bars[i].low})

    bias = "NEUTRAL"
    if len(highs) >= 2 and len(lows) >= 2:
        hh = highs[-1]["price"] > highs[-2]["price"]
        hl = lows[-1]["price"] > lows[-2]["price"]
        lh = highs[-1]["price"] < highs[-2]["price"]
        ll = lows[-1]["price"] < lows[-2]["price"]
        if hh and hl:
            bias = "BULLISH"
        elif lh and ll:
            bias = "BEARISH"
        elif hh or ll:
            bias = "TRANSITION"

    last_close = bars[-1].close
    bos_bull = bool(highs and last_close > highs[-1]["price"])
    bos_bear = bool(lows and last_close < lows[-1]["price"])
    return {
        "swing_highs": highs[-4:],
        "swing_lows": lows[-4:],
        "structure_bias": bias,
        "bos_bullish": bos_bull,
        "bos_bearish": bos_bear,
        "bos_count": int(bos_bull) + int(bos_bear),
    }


# ============================================================================
# Base Logical Agent
# ============================================================================


class BaseLogicalAgent(ABC):
    """Base class for all 17 ULTRON logical agents."""

    agent_id: ClassVar[str]
    advisory_only: ClassVar[bool] = True
    can_override_risk: ClassVar[bool] = False
    lab_only: ClassVar[bool] = False

    def __init__(self, gateway: LLMGateway | None = None) -> None:
        self.gateway = gateway or LLMGateway()

    @property
    def prompt_spec(self) -> Any:
        return PROMPT_REGISTRY[self.agent_id]

    @abstractmethod
    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        """Run deterministic analytics and publish evidence.

        Returns:
          (structured_findings, evidence_ids, uncertainty, uncertainty_reasons, summary, key_points)
        """

    def run(self, ctx: AgentContext, store: EvidenceStore) -> AgentReport:
        prev_pk = getattr(store, "_active_ai_run_pk", None)
        store._active_ai_run_pk = bounded_ai_run_pk(ctx.run_id, self.agent_id)
        try:
            findings, evidence_ids, uncertainty, reasons, det_summary, key_points = (
                self.analyze_deterministic(ctx, store)
            )
        finally:
            store._active_ai_run_pk = prev_pk
        # Ensure prompt-level safety attributes are always stamped on findings
        findings.setdefault("advisory_only", self.advisory_only)
        findings.setdefault("can_override_risk", False)
        if self.lab_only:
            findings["lab_only"] = True
            findings["core_access"] = False

        summary = det_summary
        token_usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        provider_mode = "deterministic"

        if ctx.allow_llm_enhancement:
            req = LLMRequest(
                agent_id=self.agent_id,
                run_id=ctx.run_id,
                prompt_version=self.prompt_spec.prompt_version_tag,
                system_prompt=self.prompt_spec.template,
                user_payload={
                    "symbol": ctx.symbol,
                    "timeframe": ctx.timeframe.value,
                    "deterministic_summary": det_summary,
                    "key_points": key_points,
                    "evidence_ids": evidence_ids,
                    "uncertainty": uncertainty,
                    "uncertainty_reasons": reasons,
                    "findings": findings,
                },
            )
            resp, validated = self.gateway.invoke_structured(
                req, schema_cls=StructuredAgentEnhancement
            )
            token_usage = {
                "prompt_tokens": resp.prompt_tokens,
                "completion_tokens": resp.completion_tokens,
                "total_tokens": resp.prompt_tokens + resp.completion_tokens,
            }
            provider_mode = resp.provider_mode
            if isinstance(validated, StructuredAgentEnhancement):
                candidate_summary = sanitize_untrusted_text(validated.summary, max_length=2000)
                if candidate_summary:
                    summary = candidate_summary
                # Keep deterministic uncertainty floor if evidence is insufficient
                if uncertainty == "INSUFFICIENT_EVIDENCE":
                    pass
                elif validated.uncertainty in ("LOW", "MEDIUM", "HIGH", "INSUFFICIENT_EVIDENCE"):
                    uncertainty = validated.uncertainty  # type: ignore[assignment]
                for extra_reason in validated.uncertainty_reasons:
                    safe_r = sanitize_untrusted_text(extra_reason, max_length=240)
                    if safe_r and safe_r not in reasons:
                        reasons.append(safe_r)
                if resp.fallback_used and "LLM fallback to deterministic mode" not in reasons:
                    reasons.append("LLM fallback to deterministic mode")
            else:
                if "LLM schema validation failed; retained deterministic summary" not in reasons:
                    reasons.append("LLM schema validation failed; retained deterministic summary")
                provider_mode = "deterministic_fallback"

        # Guarantee at least one evidence citation tag appears in summary if evidence exists
        if evidence_ids and not any(eid in summary for eid in evidence_ids):
            summary = f"{summary} [{', '.join(evidence_ids)}]"

        return AgentReport(
            agent_id=self.agent_id,
            run_id=ctx.run_id,
            symbol=ctx.symbol,
            prompt_version=self.prompt_spec.prompt_version_tag,
            evidence_ids=evidence_ids,
            uncertainty=uncertainty,
            uncertainty_reasons=reasons,
            summary=summary,
            structured_findings=findings,
            token_usage=token_usage,
            provider_mode=provider_mode,
            created_at_utc=now_utc(),
        )


# ============================================================================
# The 17 Logical Agents
# ============================================================================


class MarketStructureAnalyst(BaseLogicalAgent):
    """1. Analyzes causal swings (HH/HL/LH/LL), BOS/CHoCH, liquidity levels, and FVG zones."""

    agent_id: ClassVar[str] = "MarketStructureAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        bars = ctx.closed_bars()
        ms_input = dict(ctx.market_structure)
        if not bars and not ms_input:
            ev = store.publish(
                run_id=ctx.run_id,
                source_type="market_structure",
                source_name=f"{ctx.symbol}:{ctx.timeframe.value}",
                payload={"bars_count": 0, "market_structure": {}},
                as_of_utc=ctx.as_of_utc,
            )
            return (
                {"structure_bias": "UNKNOWN", "bars_count": 0},
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                ["No closed bars or market_structure snapshot available"],
                f"Insufficient closed bars to evaluate {ctx.symbol} market structure [{ev.evidence_id}].",
                ["No closed bars available"],
            )

        computed = _compute_causal_swings(bars) if bars else {}
        merged = {**computed, **ms_input, "bars_count": len(bars)}
        bias = str(merged.get("structure_bias") or merged.get("trend_bias") or "NEUTRAL")
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="market_structure",
            source_name=f"{ctx.symbol}:{ctx.timeframe.value}",
            payload=merged,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if len(bars) >= 30 else "MEDIUM"
        reasons = [] if unc == "LOW" else ["Fewer than 30 closed bars for swing context"]
        summary = (
            f"{ctx.symbol} ({ctx.timeframe.value}) causal market structure bias is {bias} "
            f"across {len(bars)} closed bars [{ev.evidence_id}]."
        )
        return (
            merged,
            [ev.evidence_id],
            unc,
            reasons,
            summary,
            [f"structure_bias={bias}", f"bars_count={len(bars)}"],
        )


class TechnicalIndicatorAnalyst(BaseLogicalAgent):
    """2. Computes/interprets causal EMA, RSI, ATR, and realized volatility from closed bars."""

    agent_id: ClassVar[str] = "TechnicalIndicatorAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        bars = ctx.closed_bars()
        if len(bars) < 20 and not ctx.indicators:
            ev = store.publish(
                run_id=ctx.run_id,
                source_type="technical_indicators",
                source_name=f"{ctx.symbol}:{ctx.timeframe.value}",
                payload={"bars_count": len(bars), "indicators": ctx.indicators},
                as_of_utc=ctx.as_of_utc,
            )
            return (
                {"bars_count": len(bars), "trend_alignment": "INSUFFICIENT"},
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                ["Fewer than 20 closed bars and no precomputed indicators"],
                f"Insufficient indicator history ({len(bars)} bars) for {ctx.symbol} [{ev.evidence_id}].",
                [f"bars_count={len(bars)}"],
            )

        closes = np.asarray([b.close for b in bars], dtype=float) if bars else np.asarray([], dtype=float)
        ema_20 = float(ctx.indicators["ema_20"]) if "ema_20" in ctx.indicators else _ema_last(closes, 20)
        ema_50 = float(ctx.indicators["ema_50"]) if "ema_50" in ctx.indicators else _ema_last(closes, 50)
        rsi_14 = float(ctx.indicators["rsi_14"]) if "rsi_14" in ctx.indicators else _rsi_last(closes, 14)
        atr_14 = float(ctx.indicators["atr_14"]) if "atr_14" in ctx.indicators else _atr_last(bars, 14)
        last_close = float(closes[-1]) if len(closes) else None

        alignment = "NEUTRAL"
        if ema_20 is not None and ema_50 is not None and last_close is not None:
            if last_close > ema_20 > ema_50:
                alignment = "BULLISH"
            elif last_close < ema_20 < ema_50:
                alignment = "BEARISH"
        elif ema_20 is not None and last_close is not None:
            alignment = "BULLISH" if last_close > ema_20 else "BEARISH"

        findings = {
            "bars_count": len(bars),
            "last_close": last_close,
            "ema_20": round(ema_20, 6) if ema_20 is not None else None,
            "ema_50": round(ema_50, 6) if ema_50 is not None else None,
            "rsi_14": round(rsi_14, 3) if rsi_14 is not None else None,
            "atr_14": round(atr_14, 6) if atr_14 is not None else None,
            "trend_alignment": alignment,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="technical_indicators",
            source_name=f"{ctx.symbol}:{ctx.timeframe.value}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if ema_50 is not None else "MEDIUM"
        reasons = [] if ema_50 is not None else ["EMA-50 unavailable; using shorter lookback"]
        summary = (
            f"{ctx.symbol} technical posture is {alignment} "
            f"(RSI14={findings['rsi_14']}, ATR14={findings['atr_14']}) [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            unc,
            reasons,
            summary,
            [f"alignment={alignment}", f"rsi_14={findings['rsi_14']}"],
        )


class RegimeClassificationAnalyst(BaseLogicalAgent):
    """3. Interprets deterministic 10-regime probability vector and NO_TRADE flags."""

    agent_id: ClassVar[str] = "RegimeClassificationAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        if ctx.regime is None:
            ev = store.publish(
                run_id=ctx.run_id,
                source_type="regime_state",
                source_name=ctx.symbol,
                payload={"regime": None},
                as_of_utc=ctx.as_of_utc,
            )
            return (
                {"selected_regime": "UNKNOWN", "is_no_trade": True},
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                ["Deterministic RegimeState not supplied"],
                f"No deterministic RegimeState provided for {ctx.symbol} [{ev.evidence_id}].",
                ["RegimeState missing"],
            )

        probs_sorted = sorted(
            ((reg.value, round(p, 4)) for reg, p in ctx.regime.regime_probabilities.items()),
            key=lambda kv: kv[1],
            reverse=True,
        )
        findings = {
            "selected_regime": ctx.regime.selected_regime.value,
            "confidence": round(ctx.regime.confidence, 4),
            "is_no_trade": ctx.regime.is_no_trade,
            "no_trade_reasons": list(ctx.regime.no_trade_reasons),
            "dwell_bars": ctx.regime.dwell_bars,
            "top_3_regimes": probs_sorted[:3],
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="regime_state",
            source_name=f"{ctx.symbol}:{ctx.timeframe.value}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = (
            "HIGH" if ctx.regime.is_no_trade or ctx.regime.confidence < 0.45 else "LOW"
        )
        reasons = list(ctx.regime.no_trade_reasons)
        if ctx.regime.confidence < 0.45:
            reasons.append("Low regime classification margin (< 0.45)")
        summary = (
            f"Regime for {ctx.symbol} is {ctx.regime.selected_regime.value} "
            f"(confidence={ctx.regime.confidence:.2f}, no_trade={ctx.regime.is_no_trade}) [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            unc,
            reasons,
            summary,
            [f"regime={ctx.regime.selected_regime.value}", f"no_trade={ctx.regime.is_no_trade}"],
        )


class ForexMacroEconomist(BaseLogicalAgent):
    """4. Evaluates point-in-time central bank policy rates and yield differentials for FX pairs."""

    agent_id: ClassVar[str] = "ForexMacroEconomist"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        pit_points = ctx.pit_macro()
        spec = ctx.resolve_spec()
        base_ccy = spec.base_currency if spec else ctx.symbol[:3].upper()
        quote_ccy = spec.quote_currency if spec else ctx.symbol[3:6].upper()

        latest_by_ccy: dict[str, MacroSeriesPoint] = {}
        for pt in pit_points:
            if "RATE" in pt.series_id or "FED_FUNDS" in pt.series_id or "ECB_DFR" in pt.series_id:
                latest_by_ccy[pt.currency.upper()] = pt

        base_pt = latest_by_ccy.get(base_ccy)
        quote_pt = latest_by_ccy.get(quote_ccy)
        rate_diff = (
            round(base_pt.value - quote_pt.value, 4)
            if base_pt is not None and quote_pt is not None
            else None
        )
        carry_bias = "NEUTRAL"
        if rate_diff is not None:
            if rate_diff > 0.25:
                carry_bias = "BULLISH_BASE_CARRY"
            elif rate_diff < -0.25:
                carry_bias = "BEARISH_BASE_CARRY"

        findings = {
            "base_currency": base_ccy,
            "quote_currency": quote_ccy,
            "base_rate": base_pt.value if base_pt else None,
            "quote_rate": quote_pt.value if quote_pt else None,
            "rate_differential_pct": rate_diff,
            "carry_bias": carry_bias,
            "pit_series_count": len(pit_points),
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="macro_series",
            source_name=f"fx_macro:{ctx.symbol}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        if rate_diff is None:
            return (
                findings,
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                [f"Missing point-in-time policy rate series for {base_ccy} or {quote_ccy}"],
                f"Point-in-time FX policy rate differential unavailable for {ctx.symbol} [{ev.evidence_id}].",
                [f"pit_series_count={len(pit_points)}"],
            )
        summary = (
            f"FX macro carry for {ctx.symbol}: {base_ccy}={base_pt.value}% vs {quote_ccy}={quote_pt.value}% "  # type: ignore[union-attr]
            f"(diff={rate_diff:+.2f}%, bias={carry_bias}) [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            "LOW",
            [],
            summary,
            [f"rate_diff={rate_diff}", f"carry_bias={carry_bias}"],
        )


class GoldMacroAnalyst(BaseLogicalAgent):
    """5. Evaluates XAUUSD real-yield and USD/DXY proxy drivers using point-in-time macro data."""

    agent_id: ClassVar[str] = "GoldMacroAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        pit_points = ctx.pit_macro()
        real_yields = [p for p in pit_points if "REAL_YIELD" in p.series_id.upper()]
        latest_ry = real_yields[-1] if real_yields else None
        prev_ry = real_yields[-2] if len(real_yields) >= 2 else None

        ry_delta: float | None = None
        if latest_ry is not None:
            ref = prev_ry.value if prev_ry is not None else latest_ry.previous
            if ref is not None:
                ry_delta = round(latest_ry.value - ref, 4)

        gold_bias = "NEUTRAL"
        if ry_delta is not None:
            if ry_delta < -0.02:
                gold_bias = "BULLISH_GOLD_LOWER_REAL_YIELDS"
            elif ry_delta > 0.02:
                gold_bias = "BEARISH_GOLD_RISING_REAL_YIELDS"

        findings = {
            "symbol": ctx.symbol,
            "is_gold_pair": ctx.symbol.upper().startswith("XAU"),
            "us_real_yield": latest_ry.value if latest_ry else None,
            "us_real_yield_delta": ry_delta,
            "gold_macro_bias": gold_bias,
            "gold_intel": dict(ctx.gold_intel),
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="gold_macro",
            source_name=f"gold_macro:{ctx.symbol}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        if latest_ry is None and not ctx.gold_intel:
            return (
                findings,
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                ["No point-in-time US real-yield series or gold_intel supplied"],
                f"Gold macro drivers unavailable as of {ctx.as_of_utc.isoformat()} [{ev.evidence_id}].",
                ["Missing real-yield macro series"],
            )
        summary = (
            f"Gold macro assessment: US real yield={findings['us_real_yield']} "
            f"(delta={ry_delta}), bias={gold_bias} [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            "LOW" if ry_delta is not None else "MEDIUM",
            [] if ry_delta is not None else ["Single real-yield observation; delta unavailable"],
            summary,
            [f"gold_macro_bias={gold_bias}", f"us_real_yield={findings['us_real_yield']}"],
        )


class CalendarEventAnalyst(BaseLogicalAgent):
    """6. Assesses high-impact economic announcements and blackout windows without lookahead."""

    agent_id: ClassVar[str] = "CalendarEventAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        events = ctx.pit_calendar()
        cutoff = ensure_utc(ctx.as_of_utc)
        spec = ctx.resolve_spec()
        relevant_ccys = (
            {spec.base_currency, spec.quote_currency, "USD"}
            if spec
            else {ctx.symbol[:3].upper(), ctx.symbol[3:6].upper(), "USD"}
        )

        upcoming_high: list[dict[str, Any]] = []
        recent_surprises: list[dict[str, Any]] = []
        in_blackout = False

        for ev_item in events:
            if ev_item.currency.upper() not in relevant_ccys:
                continue
            delta_min = (ev_item.release_time_utc - cutoff).total_seconds() / 60.0
            if ev_item.impact == "HIGH" and -30.0 <= delta_min <= 60.0:
                in_blackout = True
            if 0.0 <= delta_min <= 24.0 * 60.0 and ev_item.impact in ("HIGH", "MEDIUM"):
                upcoming_high.append(
                    {
                        "event_id": ev_item.event_id,
                        "currency": ev_item.currency,
                        "title": sanitize_untrusted_text(ev_item.title, max_length=120),
                        "impact": ev_item.impact,
                        "minutes_until": round(delta_min, 1),
                    }
                )
            elif -24.0 * 60.0 <= delta_min < 0.0 and ev_item.actual is not None and ev_item.forecast is not None:
                recent_surprises.append(
                    {
                        "event_id": ev_item.event_id,
                        "currency": ev_item.currency,
                        "surprise": round(ev_item.actual - ev_item.forecast, 4),
                    }
                )

        findings = {
            "relevant_currencies": sorted(relevant_ccys),
            "in_high_impact_blackout": in_blackout,
            "upcoming_events": upcoming_high,
            "recent_surprises": recent_surprises,
            "total_pit_events": len(events),
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="economic_calendar",
            source_name=f"calendar:{ctx.symbol}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
            untrusted=True,
        )
        unc: UncertaintyLevel = "HIGH" if in_blackout else ("LOW" if events else "INSUFFICIENT_EVIDENCE")
        reasons = (
            ["High-impact calendar blackout window active"]
            if in_blackout
            else ([] if events else ["No calendar events provided"])
        )
        summary = (
            f"Calendar check for {ctx.symbol}: blackout={in_blackout}, "
            f"upcoming_24h={len(upcoming_high)}, recent_surprises={len(recent_surprises)} [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            unc,
            reasons,
            summary,
            [f"blackout={in_blackout}", f"upcoming={len(upcoming_high)}"],
        )


class SentimentNewsAnalyst(BaseLogicalAgent):
    """7. Sanitizes untrusted news/headlines and extracts bounded sentiment tone."""

    agent_id: ClassVar[str] = "SentimentNewsAnalyst"

    _BULL_TOKENS = ("hawkish", "rally", "surge", "beat", "strong", "gain", "bullish", "expansion")
    _BEAR_TOKENS = ("dovish", "drop", "slump", "miss", "weak", "loss", "bearish", "recession")

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        if not ctx.news_items:
            ev = store.publish(
                run_id=ctx.run_id,
                source_type="news_sentiment",
                source_name=ctx.symbol,
                payload={"item_count": 0},
                as_of_utc=ctx.as_of_utc,
                untrusted=True,
            )
            return (
                {"item_count": 0, "sentiment_score": 0.0, "tone": "NEUTRAL"},
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                ["No news items supplied"],
                f"No external news headlines available for {ctx.symbol} [{ev.evidence_id}].",
                ["item_count=0"],
            )

        sanitized_items: list[dict[str, Any]] = []
        bull_hits = 0
        bear_hits = 0
        filtered_directives = 0

        for item in ctx.news_items:
            safe_item = sanitize_untrusted_payload(item)
            text = f"{safe_item.get('title', '')} {safe_item.get('body', '')}".lower()
            if "[filtered_directive]" in text:
                filtered_directives += 1
            bull_hits += sum(1 for t in self._BULL_TOKENS if t in text)
            bear_hits += sum(1 for t in self._BEAR_TOKENS if t in text)
            sanitized_items.append(safe_item)

        denom = bull_hits + bear_hits
        score = round((bull_hits - bear_hits) / denom, 4) if denom > 0 else 0.0
        tone = "BULLISH" if score > 0.2 else ("BEARISH" if score < -0.2 else "NEUTRAL")
        findings = {
            "item_count": len(sanitized_items),
            "bull_hits": bull_hits,
            "bear_hits": bear_hits,
            "sentiment_score": score,
            "tone": tone,
            "injection_directives_filtered": filtered_directives,
            "sanitized_headlines": [it.get("title", "") for it in sanitized_items[:5]],
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="news_sentiment",
            source_name=f"news:{ctx.symbol}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
            untrusted=True,
        )
        unc: UncertaintyLevel = "HIGH" if filtered_directives > 0 else "MEDIUM"
        reasons = ["Untrusted text; headline tone is noisy"]
        if filtered_directives > 0:
            reasons.append(f"Filtered {filtered_directives} prompt-injection pattern(s) in external news")
        summary = (
            f"Sanitized news sentiment for {ctx.symbol}: tone={tone}, score={score:+.2f} "
            f"across {len(sanitized_items)} items [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            unc,
            reasons,
            summary,
            [f"tone={tone}", f"filtered={filtered_directives}"],
        )


class SessionLiquidityAnalyst(BaseLogicalAgent):
    """8. Analyzes Asia/London/New York liquidity sessions and sweep footprints."""

    agent_id: ClassVar[str] = "SessionLiquidityAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        session = classify_market_session(ctx.as_of_utc)
        bars = ctx.closed_bars()
        asia_bars = [b for b in bars if classify_market_session(b.open_time_utc) == MarketSession.ASIA]
        ldn_bars = [
            b
            for b in bars
            if classify_market_session(b.open_time_utc)
            in (MarketSession.LONDON, MarketSession.OVERLAP_LDN_NY)
        ]

        asia_high = max((b.high for b in asia_bars), default=None)
        asia_low = min((b.low for b in asia_bars), default=None)
        sweep_note = "NONE"
        if bars and asia_high is not None and asia_low is not None:
            last_bar = bars[-1]
            if last_bar.high > asia_high and last_bar.close < asia_high:
                sweep_note = "ASIA_HIGH_SWEEP_REJECTED"
            elif last_bar.low < asia_low and last_bar.close > asia_low:
                sweep_note = "ASIA_LOW_SWEEP_REJECTED"

        findings = {
            "active_session": session.value,
            "is_liquid_session": session in (MarketSession.LONDON, MarketSession.NEW_YORK, MarketSession.OVERLAP_LDN_NY),
            "asia_high": asia_high,
            "asia_low": asia_low,
            "london_bars_count": len(ldn_bars),
            "sweep_footprint": sweep_note,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="session_liquidity",
            source_name=f"{ctx.symbol}:{session.value}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if bars else "MEDIUM"
        reasons = [] if bars else ["No closed bars to measure session range"]
        summary = (
            f"Session {session.value} for {ctx.symbol}: liquid={findings['is_liquid_session']}, "
            f"sweep={sweep_note} [{ev.evidence_id}]."
        )
        return (
            findings,
            [ev.evidence_id],
            unc,
            reasons,
            summary,
            [f"session={session.value}", f"sweep={sweep_note}"],
        )


def _gather_prior_evidence(ctx: AgentContext, agent_names: Sequence[str]) -> tuple[list[str], dict[str, dict[str, Any]]]:
    eids: list[str] = []
    summaries: dict[str, dict[str, Any]] = {}
    for name in agent_names:
        rep = ctx.prior_reports.get(name)
        if rep is not None:
            for eid in rep.evidence_ids:
                if eid not in eids:
                    eids.append(eid)
            summaries[name] = {
                "uncertainty": rep.uncertainty,
                "findings": rep.structured_findings,
            }
    return eids, summaries


class BullThesisResearcher(BaseLogicalAgent):
    """9. Builds a falsifiable bullish thesis citing prior EvidenceStore IDs."""

    agent_id: ClassVar[str] = "BullThesisResearcher"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        prior_ids, prior_map = _gather_prior_evidence(
            ctx,
            (
                "MarketStructureAnalyst",
                "TechnicalIndicatorAnalyst",
                "RegimeClassificationAnalyst",
                "ForexMacroEconomist",
                "GoldMacroAnalyst",
                "SentimentNewsAnalyst",
            ),
        )
        bull_drivers: list[str] = []
        ms = prior_map.get("MarketStructureAnalyst", {}).get("findings", {})
        if ms.get("structure_bias") == "BULLISH" or ms.get("bos_bullish"):
            bull_drivers.append("Bullish market structure / BOS")
        ta = prior_map.get("TechnicalIndicatorAnalyst", {}).get("findings", {})
        if ta.get("trend_alignment") == "BULLISH":
            bull_drivers.append("Bullish EMA trend alignment")
        reg = prior_map.get("RegimeClassificationAnalyst", {}).get("findings", {})
        if reg.get("selected_regime") in ("STRONG_BULL_TREND", "BREAKOUT_TRANSITION"):
            bull_drivers.append(f"Supportive regime: {reg.get('selected_regime')}")
        fxm = prior_map.get("ForexMacroEconomist", {}).get("findings", {})
        if fxm.get("carry_bias") == "BULLISH_BASE_CARRY":
            bull_drivers.append("Positive FX carry differential")
        gm = prior_map.get("GoldMacroAnalyst", {}).get("findings", {})
        if gm.get("gold_macro_bias") == "BULLISH_GOLD_LOWER_REAL_YIELDS":
            bull_drivers.append("Declining US real yields supporting XAUUSD")

        score = min(1.0, len(bull_drivers) / 3.0)
        findings = {
            "thesis_side": "BULL",
            "driver_count": len(bull_drivers),
            "bull_drivers": bull_drivers,
            "thesis_strength": round(score, 3),
            "supporting_prior_ids": prior_ids,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="bull_thesis",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        all_ids = [*prior_ids, ev.evidence_id]
        unc: UncertaintyLevel = "LOW" if len(bull_drivers) >= 2 else ("MEDIUM" if bull_drivers else "HIGH")
        reasons = [] if bull_drivers else ["No deterministic bullish drivers identified"]
        cite_str = ", ".join(all_ids)
        summary = (
            f"Bull thesis for {ctx.symbol}: {len(bull_drivers)} driver(s) ({'; '.join(bull_drivers) or 'none'}) "
            f"[{cite_str}]."
        )
        return findings, all_ids, unc, reasons, summary, bull_drivers or ["No bull drivers"]


class BearThesisResearcher(BaseLogicalAgent):
    """10. Builds a falsifiable bearish thesis citing prior EvidenceStore IDs."""

    agent_id: ClassVar[str] = "BearThesisResearcher"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        prior_ids, prior_map = _gather_prior_evidence(
            ctx,
            (
                "MarketStructureAnalyst",
                "TechnicalIndicatorAnalyst",
                "RegimeClassificationAnalyst",
                "ForexMacroEconomist",
                "GoldMacroAnalyst",
                "SentimentNewsAnalyst",
            ),
        )
        bear_drivers: list[str] = []
        ms = prior_map.get("MarketStructureAnalyst", {}).get("findings", {})
        if ms.get("structure_bias") == "BEARISH" or ms.get("bos_bearish"):
            bear_drivers.append("Bearish market structure / BOS")
        ta = prior_map.get("TechnicalIndicatorAnalyst", {}).get("findings", {})
        if ta.get("trend_alignment") == "BEARISH":
            bear_drivers.append("Bearish EMA trend alignment")
        reg = prior_map.get("RegimeClassificationAnalyst", {}).get("findings", {})
        if reg.get("selected_regime") in ("STRONG_BEAR_TREND", "CHOPPY_WHIPSAW"):
            bear_drivers.append(f"Adverse/bearish regime: {reg.get('selected_regime')}")
        fxm = prior_map.get("ForexMacroEconomist", {}).get("findings", {})
        if fxm.get("carry_bias") == "BEARISH_BASE_CARRY":
            bear_drivers.append("Negative FX carry differential")
        gm = prior_map.get("GoldMacroAnalyst", {}).get("findings", {})
        if gm.get("gold_macro_bias") == "BEARISH_GOLD_RISING_REAL_YIELDS":
            bear_drivers.append("Rising US real yields pressuring XAUUSD")

        score = min(1.0, len(bear_drivers) / 3.0)
        findings = {
            "thesis_side": "BEAR",
            "driver_count": len(bear_drivers),
            "bear_drivers": bear_drivers,
            "thesis_strength": round(score, 3),
            "supporting_prior_ids": prior_ids,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="bear_thesis",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        all_ids = [*prior_ids, ev.evidence_id]
        unc: UncertaintyLevel = "LOW" if len(bear_drivers) >= 2 else ("MEDIUM" if bear_drivers else "HIGH")
        reasons = [] if bear_drivers else ["No deterministic bearish drivers identified"]
        cite_str = ", ".join(all_ids)
        summary = (
            f"Bear thesis for {ctx.symbol}: {len(bear_drivers)} driver(s) ({'; '.join(bear_drivers) or 'none'}) "
            f"[{cite_str}]."
        )
        return findings, all_ids, unc, reasons, summary, bear_drivers or ["No bear drivers"]


class ThesisDebateModerator(BaseLogicalAgent):
    """11. Neutrally synthesizes Bull vs Bear theses, contradictions, and evidence gaps."""

    agent_id: ClassVar[str] = "ThesisDebateModerator"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        prior_ids, prior_map = _gather_prior_evidence(
            ctx, ("BullThesisResearcher", "BearThesisResearcher")
        )
        bull_n = int(prior_map.get("BullThesisResearcher", {}).get("findings", {}).get("driver_count", 0))
        bear_n = int(prior_map.get("BearThesisResearcher", {}).get("findings", {}).get("driver_count", 0))

        if bull_n > bear_n:
            leaning = "BULLISH"
        elif bear_n > bull_n:
            leaning = "BEARISH"
        else:
            leaning = "CONTESTED_NEUTRAL"

        contested = bull_n > 0 and bear_n > 0
        findings = {
            "bull_driver_count": bull_n,
            "bear_driver_count": bear_n,
            "net_leaning": leaning,
            "is_contested": contested,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="thesis_debate",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        all_ids = [*prior_ids, ev.evidence_id]
        unc: UncertaintyLevel = "HIGH" if contested or leaning == "CONTESTED_NEUTRAL" else "MEDIUM"
        reasons = ["Conflicting bull and bear evidence"] if contested else []
        summary = (
            f"Debate synthesis for {ctx.symbol}: leaning={leaning} "
            f"(bull={bull_n}, bear={bear_n}) [{ev.evidence_id}]."
        )
        return findings, all_ids, unc, reasons, summary, [f"leaning={leaning}"]


class StrategyFitEvaluator(BaseLogicalAgent):
    """12. Matches candidate research strategies against current regime and signal status."""

    agent_id: ClassVar[str] = "StrategyFitEvaluator"

    _TREND_STRATEGIES = {"ts_momentum", "ma_trend_following", "donchian_breakout", "gold_macro_trend"}
    _RANGE_STRATEGIES = {"stat_mean_reversion", "liquidity_sweep_structure"}
    _BREAKOUT_STRATEGIES = {"vol_expansion_breakout", "london_session_breakout", "donchian_breakout"}

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        regime_name = ctx.regime.selected_regime.value if ctx.regime else "UNKNOWN"
        is_no_trade = bool(ctx.regime.is_no_trade) if ctx.regime else False
        active_sigs = [
            s
            for s in ctx.candidate_signals
            if s.action in (SignalAction.BUY, SignalAction.SELL)
        ]

        fit_scores: dict[str, str] = {}
        for sig in ctx.candidate_signals:
            sid = sig.strategy_id
            if is_no_trade:
                fit_scores[sid] = "BLOCKED_NO_TRADE"
            elif regime_name in ("STRONG_BULL_TREND", "STRONG_BEAR_TREND", "WEAK_TREND_DRIFT"):
                fit_scores[sid] = "HIGH_FIT" if sid in self._TREND_STRATEGIES else "LOW_FIT"
            elif regime_name == "RANGING_MEAN_REVERSION":
                fit_scores[sid] = "HIGH_FIT" if sid in self._RANGE_STRATEGIES else "LOW_FIT"
            elif regime_name in ("LOW_VOL_COMPRESSION", "BREAKOUT_TRANSITION", "HIGH_VOL_EXPANSION"):
                fit_scores[sid] = "HIGH_FIT" if sid in self._BREAKOUT_STRATEGIES else "MODERATE_FIT"
            else:
                fit_scores[sid] = "MODERATE_FIT"

        findings = {
            "regime": regime_name,
            "is_no_trade": is_no_trade,
            "candidate_count": len(ctx.candidate_signals),
            "directional_count": len(active_sigs),
            "strategy_fit": fit_scores,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="strategy_fit",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if ctx.regime and ctx.candidate_signals else "MEDIUM"
        reasons = [] if ctx.candidate_signals else ["No candidate signals supplied for fit evaluation"]
        summary = (
            f"Strategy fit in {regime_name}: evaluated {len(ctx.candidate_signals)} candidate(s), "
            f"{len(active_sigs)} directional [{ev.evidence_id}]."
        )
        return findings, [ev.evidence_id], unc, reasons, summary, [f"regime={regime_name}"]


class ExecutionCostAnalyst(BaseLogicalAgent):
    """13. Evaluates spread-to-ATR ratio, expected slippage, commission, and overnight swap drag."""

    agent_id: ClassVar[str] = "ExecutionCostAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        bars = ctx.closed_bars()
        spec = ctx.resolve_spec()
        atr = _atr_last(bars, 14) if bars else None
        pip_size = spec.pip_size if spec else (0.01 if "JPY" in ctx.symbol.upper() else 0.0001)
        spread_pips = (
            bars[-1].spread_pips
            if bars and bars[-1].spread_pips > 0
            else (spec.default_spread_pips if spec else 1.5)
        )
        spread_price = spread_pips * pip_size
        spread_atr_ratio = round(spread_price / atr, 4) if atr and atr > 0 else None
        cost_grade = "ACCEPTABLE"
        if spread_atr_ratio is not None and spread_atr_ratio > 0.25:
            cost_grade = "ELEVATED_DRAG"

        findings = {
            "spread_pips": round(spread_pips, 3),
            "atr_price": round(atr, 6) if atr is not None else None,
            "spread_atr_ratio": spread_atr_ratio,
            "commission_per_lot": spec.commission_per_lot if spec else None,
            "swap_long_points": spec.swap_long_points if spec else None,
            "swap_short_points": spec.swap_short_points if spec else None,
            "cost_grade": cost_grade,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="execution_costs",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if spread_atr_ratio is not None else "MEDIUM"
        reasons = [] if spread_atr_ratio is not None else ["ATR unavailable for spread-to-ATR ratio"]
        summary = (
            f"Execution cost for {ctx.symbol}: spread={spread_pips:.2f} pips, "
            f"spread/ATR={spread_atr_ratio}, grade={cost_grade} [{ev.evidence_id}]."
        )
        return findings, [ev.evidence_id], unc, reasons, summary, [f"cost_grade={cost_grade}"]


class CorrelationExposureAnalyst(BaseLogicalAgent):
    """14. Analyzes USD/XAU cluster concentration and cross-pair return correlations."""

    agent_id: ClassVar[str] = "CorrelationExposureAnalyst"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        open_positions = ctx.portfolio_state.get("open_positions", [])
        usd_linked_count = 0
        xau_exposed = False
        for pos in open_positions:
            sym = str(pos.get("symbol", "")).upper()
            if "USD" in sym:
                usd_linked_count += 1
            if "XAU" in sym:
                xau_exposed = True

        pair_corrs: dict[str, float] = {}
        target_bars = ctx.closed_bars()
        if len(target_bars) >= 15 and ctx.cross_bars:
            t_ret = np.diff(np.log([b.close for b in target_bars[-30:]]))
            for cross_sym, c_bars in ctx.cross_bars.items():
                closed_c = ctx.closed_bars(c_bars)
                if len(closed_c) >= 15:
                    c_ret = np.diff(np.log([b.close for b in closed_c[-30:]]))
                    m = min(len(t_ret), len(c_ret))
                    if m >= 10 and np.std(t_ret[-m:]) > 0 and np.std(c_ret[-m:]) > 0:
                        corr = float(np.corrcoef(t_ret[-m:], c_ret[-m:])[0, 1])
                        if math.isfinite(corr):
                            pair_corrs[cross_sym] = round(corr, 4)

        findings = {
            "open_positions_count": len(open_positions),
            "usd_cluster_count": usd_linked_count,
            "xau_exposed": xau_exposed,
            "pairwise_return_correlations": pair_corrs,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="correlation_exposure",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if pair_corrs or open_positions else "MEDIUM"
        reasons = [] if pair_corrs else ["No cross_bars provided for empirical pair correlation"]
        summary = (
            f"Correlation/exposure for {ctx.symbol}: open_positions={len(open_positions)}, "
            f"usd_cluster={usd_linked_count}, cross_corrs={len(pair_corrs)} [{ev.evidence_id}]."
        )
        return findings, [ev.evidence_id], unc, reasons, summary, [f"usd_cluster={usd_linked_count}"]


class DevilsAdvocateRiskReviewer(BaseLogicalAgent):
    """15. Adversarial pre-mortem reviewer (strictly advisory; zero RiskEngine veto override)."""

    agent_id: ClassVar[str] = "DevilsAdvocateRiskReviewer"
    advisory_only: ClassVar[bool] = True
    can_override_risk: ClassVar[bool] = False

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        prior_ids, prior_map = _gather_prior_evidence(
            ctx,
            (
                "RegimeClassificationAnalyst",
                "CalendarEventAnalyst",
                "ExecutionCostAnalyst",
                "CorrelationExposureAnalyst",
                "ThesisDebateModerator",
            ),
        )
        failure_modes: list[str] = []
        if prior_map.get("CalendarEventAnalyst", {}).get("findings", {}).get("in_high_impact_blackout"):
            failure_modes.append("Active high-impact economic calendar blackout risk")
        if prior_map.get("RegimeClassificationAnalyst", {}).get("findings", {}).get("is_no_trade"):
            failure_modes.append("Deterministic regime engine flagged NO_TRADE")
        if prior_map.get("ExecutionCostAnalyst", {}).get("findings", {}).get("cost_grade") == "ELEVATED_DRAG":
            failure_modes.append("Elevated spread-to-ATR execution cost drag")
        if prior_map.get("ThesisDebateModerator", {}).get("findings", {}).get("is_contested"):
            failure_modes.append("Contested Bull vs Bear evidence increases whipsaw risk")
        if not failure_modes:
            failure_modes.append("Standard adverse-excursion / regime-shift tail risk")

        findings = {
            "advisory_only": True,
            "can_override_risk": False,
            "identified_failure_modes": failure_modes,
            "premortem_severity": "HIGH" if len(failure_modes) >= 2 else "MODERATE",
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="devils_advocate_risk",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        all_ids = [*prior_ids, ev.evidence_id]
        summary = (
            f"Advisory pre-mortem for {ctx.symbol} (zero risk-override authority): "
            f"{len(failure_modes)} failure mode(s) flagged [{ev.evidence_id}]."
        )
        return (
            findings,
            all_ids,
            "MEDIUM",
            failure_modes,
            summary,
            failure_modes,
        )


class PostTradeJournalReviewer(BaseLogicalAgent):
    """16. Reviews closed trade journal entries for R-multiple expectancy, slippage, and tags."""

    agent_id: ClassVar[str] = "PostTradeJournalReviewer"

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        if not ctx.trade_journal:
            ev = store.publish(
                run_id=ctx.run_id,
                source_type="trade_journal",
                source_name=ctx.symbol,
                payload={"trade_count": 0},
                as_of_utc=ctx.as_of_utc,
            )
            return (
                {"trade_count": 0, "win_rate": None, "avg_pnl_acct": None},
                [ev.evidence_id],
                "INSUFFICIENT_EVIDENCE",
                ["No closed trade journal records provided"],
                f"No closed trade journal entries to review for {ctx.symbol} [{ev.evidence_id}].",
                ["trade_count=0"],
            )

        pnls = [float(t.get("realized_pnl_acct", 0.0)) for t in ctx.trade_journal]
        wins = sum(1 for p in pnls if p > 0)
        win_rate = round(wins / len(pnls), 4)
        avg_pnl = round(sum(pnls) / len(pnls), 4)
        total_pnl = round(sum(pnls), 4)
        findings = {
            "trade_count": len(pnls),
            "wins": wins,
            "losses": len(pnls) - wins,
            "win_rate": win_rate,
            "avg_pnl_acct": avg_pnl,
            "total_pnl_acct": total_pnl,
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="trade_journal",
            source_name=ctx.symbol,
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        unc: UncertaintyLevel = "LOW" if len(pnls) >= 20 else "MEDIUM"
        reasons = [] if len(pnls) >= 20 else [f"Small post-trade sample (n={len(pnls)} < 20)"]
        summary = (
            f"Post-trade review: {len(pnls)} trades, win_rate={win_rate:.1%}, "
            f"total_pnl={total_pnl:+.2f} [{ev.evidence_id}]."
        )
        return findings, [ev.evidence_id], unc, reasons, summary, [f"win_rate={win_rate}"]


class ResearchHypothesisSynthesizer(BaseLogicalAgent):
    """17. Lab-only proposal agent generating bounded research hypotheses (zero Core access)."""

    agent_id: ClassVar[str] = "ResearchHypothesisSynthesizer"
    lab_only: ClassVar[bool] = True

    def analyze_deterministic(
        self, ctx: AgentContext, store: EvidenceStore
    ) -> tuple[dict[str, Any], list[str], UncertaintyLevel, list[str], str, list[str]]:
        prior_ids, prior_map = _gather_prior_evidence(
            ctx,
            ("RegimeClassificationAnalyst", "StrategyFitEvaluator", "PostTradeJournalReviewer"),
        )
        journal_findings = prior_map.get("PostTradeJournalReviewer", {}).get("findings", {})
        trade_count = int(journal_findings.get("trade_count", 0))
        regime_name = (
            prior_map.get("RegimeClassificationAnalyst", {})
            .get("findings", {})
            .get("selected_regime", "UNKNOWN")
        )

        proposals: list[dict[str, Any]] = []
        if trade_count >= 30 and (journal_findings.get("avg_pnl_acct") or 0.0) <= 0.0:
            proposals.append(
                {
                    "hypothesis_id": f"hyp_{ctx.symbol.lower()}_regime_filter",
                    "target_scope": "LAB_EXPERIMENT_ONLY",
                    "description": f"Test tightening regime filter around {regime_name} with purged CV",
                    "requires_human_approval": True,
                }
            )
        elif ctx.lab_mode:
            proposals.append(
                {
                    "hypothesis_id": f"hyp_{ctx.symbol.lower()}_cost_sensitivity",
                    "target_scope": "LAB_EXPERIMENT_ONLY",
                    "description": "Evaluate 1.5x-2.0x spread/slippage cost stress across walk-forward folds",
                    "requires_human_approval": True,
                }
            )

        findings = {
            "lab_only": True,
            "core_access": False,
            "auto_modify_production_code": False,
            "sample_size_observed": trade_count,
            "min_sample_for_diagnosis": 30,
            "proposals": proposals,
            "conclusion": "PROPOSE_LAB_EXPERIMENTS" if proposals else "NO_CHANGE_JUSTIFIED",
        }
        ev = store.publish(
            run_id=ctx.run_id,
            source_type="research_hypothesis",
            source_name=f"lab:{ctx.symbol}",
            payload=findings,
            as_of_utc=ctx.as_of_utc,
        )
        all_ids = [*prior_ids, ev.evidence_id]
        unc: UncertaintyLevel = "LOW" if trade_count >= 30 else "MEDIUM"
        reasons = (
            []
            if trade_count >= 30
            else ["Sample size < 30 trades; Lab avoids overfitting to small sample"]
        )
        summary = (
            f"Lab hypothesis synthesis (zero Core access): {findings['conclusion']}, "
            f"proposals={len(proposals)} [{ev.evidence_id}]."
        )
        return findings, all_ids, unc, reasons, summary, [f"conclusion={findings['conclusion']}"]


ALL_AGENT_CLASSES: tuple[type[BaseLogicalAgent], ...] = (
    MarketStructureAnalyst,
    TechnicalIndicatorAnalyst,
    RegimeClassificationAnalyst,
    ForexMacroEconomist,
    GoldMacroAnalyst,
    CalendarEventAnalyst,
    SentimentNewsAnalyst,
    SessionLiquidityAnalyst,
    BullThesisResearcher,
    BearThesisResearcher,
    ThesisDebateModerator,
    StrategyFitEvaluator,
    ExecutionCostAnalyst,
    CorrelationExposureAnalyst,
    DevilsAdvocateRiskReviewer,
    PostTradeJournalReviewer,
    ResearchHypothesisSynthesizer,
)

AGENT_IDS: tuple[str, ...] = tuple(cls.agent_id for cls in ALL_AGENT_CLASSES)


def build_default_agent_registry(gateway: LLMGateway | None = None) -> dict[str, BaseLogicalAgent]:
    """Instantiate all 17 logical agents sharing a configured LLMGateway."""
    gw = gateway or LLMGateway()
    return {cls.agent_id: cls(gateway=gw) for cls in ALL_AGENT_CLASSES}


def build_research_workflow(
    gateway: LLMGateway | None = None,
    *,
    include_lab_synthesizer: bool = True,
) -> WorkflowGraph:
    """Wire all 17 logical agents into a deterministic DAG WorkflowGraph."""
    registry = build_default_agent_registry(gateway)
    graph = WorkflowGraph(name="ultron_17_agent_analysis", max_steps=32, max_tokens=64_000)

    def _make_handler(agent: BaseLogicalAgent) -> Any:
        def _handler(state: WorkflowState) -> WorkflowState:
            ctx_raw = state.data["context"]
            store: EvidenceStore = state.data["evidence_store"]
            ctx = ctx_raw if isinstance(ctx_raw, AgentContext) else AgentContext.model_validate(ctx_raw)
            ctx = ctx.model_copy(update={"prior_reports": dict(state.reports)})
            report = agent.run(ctx, store)
            state.reports[agent.agent_id] = report
            state.total_tokens += int(report.token_usage.get("total_tokens", 0))
            return state

        return _handler

    # Tier 1: Domain & Market Analysts (run from deterministic context)
    tier1 = (
        "MarketStructureAnalyst",
        "TechnicalIndicatorAnalyst",
        "RegimeClassificationAnalyst",
        "ForexMacroEconomist",
        "GoldMacroAnalyst",
        "CalendarEventAnalyst",
        "SentimentNewsAnalyst",
        "SessionLiquidityAnalyst",
        "ExecutionCostAnalyst",
        "CorrelationExposureAnalyst",
        "StrategyFitEvaluator",
        "PostTradeJournalReviewer",
    )
    for aid in AGENT_IDS:
        if aid == "ResearchHypothesisSynthesizer" and not include_lab_synthesizer:
            continue
        graph.add_node(aid, _make_handler(registry[aid]))

    # Chain Tier 1 sequentially for deterministic evidence numbering e1..eN
    for prev_id, nxt_id in zip(tier1, tier1[1:], strict=False):
        graph.add_edge(prev_id, nxt_id)

    # Tier 2: Bull & Bear Thesis Researchers -> Debate Moderator -> Devil's Advocate -> Lab Synthesizer
    graph.add_edge(tier1[-1], "BullThesisResearcher")
    graph.add_edge("BullThesisResearcher", "BearThesisResearcher")
    graph.add_edge("BearThesisResearcher", "ThesisDebateModerator")
    graph.add_edge("ThesisDebateModerator", "DevilsAdvocateRiskReviewer")
    if include_lab_synthesizer:
        graph.add_edge("DevilsAdvocateRiskReviewer", "ResearchHypothesisSynthesizer")

    graph.set_entry_point(tier1[0])
    return graph


def run_multi_agent_analysis(
    ctx: AgentContext,
    *,
    gateway: LLMGateway | None = None,
    store: EvidenceStore | None = None,
    include_lab_synthesizer: bool = True,
) -> tuple[WorkflowExecutionResult, EvidenceStore, dict[str, AgentReport]]:
    """Execute the 17-agent workflow end-to-end and return execution result, EvidenceStore, and reports."""
    ev_store = store or EvidenceStore()
    graph = build_research_workflow(
        gateway=gateway,
        include_lab_synthesizer=include_lab_synthesizer,
    )
    initial_state = WorkflowState(
        run_id=ctx.run_id,
        data={"context": ctx, "evidence_store": ev_store},
    )
    result = graph.run(initial_state)
    final_store = result.data.get("evidence_store", ev_store)
    reports: dict[str, AgentReport] = {
        k: (v if isinstance(v, AgentReport) else AgentReport.model_validate(v))
        for k, v in result.reports.items()
    }
    return result, final_store, reports
