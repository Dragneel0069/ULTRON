"""Signal arbitration, SignalAction<->SignalStatus invariant checks, and correlation deduplication."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import uuid4

import numpy as np
from pydantic import BaseModel, Field

from ultron_common.enums import MarketRegime, SignalAction, SignalStatus, Timeframe
from ultron_common.schemas import Signal
from ultron_common.time_utils import now_utc


def validate_signal_invariants(signal: Signal) -> tuple[bool, str | None]:
    """Explicitly verify SignalAction <-> SignalStatus pairing and price invariants."""
    a, s = signal.action, signal.status
    if s in (SignalStatus.BLOCKED, SignalStatus.INSUFFICIENT_DATA) and a != SignalAction.NO_TRADE:
        return False, f"Status {s.value} requires action NO_TRADE, got {a.value}"
    if s == SignalStatus.REJECTED and a != SignalAction.REJECTED:
        return False, f"Status REJECTED requires action REJECTED, got {a.value}"
    if s == SignalStatus.EXPIRED and a != SignalAction.EXPIRED:
        return False, f"Status EXPIRED requires action EXPIRED, got {a.value}"
    if s == SignalStatus.ACTIVE and a not in (SignalAction.BUY, SignalAction.SELL, SignalAction.HOLD):
        return False, f"Status ACTIVE requires BUY/SELL/HOLD, got {a.value}"
    if s in (SignalStatus.EXECUTED, SignalStatus.CANCELLED) and a not in (
        SignalAction.BUY,
        SignalAction.SELL,
    ):
        return False, f"Status {s.value} requires BUY/SELL, got {a.value}"
    if (
        a in (SignalAction.BUY, SignalAction.SELL)
        and signal.entry_price is not None
        and signal.stop_loss is not None
    ):
        if a == SignalAction.BUY and signal.stop_loss >= signal.entry_price:
            return False, "BUY signal stop_loss must be < entry_price"
        if a == SignalAction.SELL and signal.stop_loss <= signal.entry_price:
            return False, "SELL signal stop_loss must be > entry_price"
    return True, None


def pairwise_pearson_correlation(a: Sequence[float], b: Sequence[float]) -> float | None:
    """Compute Pearson return correlation over aligned suffix length; None if insufficient/zero-var."""
    n = min(len(a), len(b))
    if n < 5:
        return None
    xa = np.asarray(a[-n:], dtype=float)
    xb = np.asarray(b[-n:], dtype=float)
    mask = np.isfinite(xa) & np.isfinite(xb)
    if int(np.sum(mask)) < 5:
        return None
    xa = xa[mask]
    xb = xb[mask]
    sa = float(np.std(xa, ddof=1))
    sb = float(np.std(xb, ddof=1))
    if sa <= 1e-12 or sb <= 1e-12:
        return None
    corr = float(np.corrcoef(xa, xb)[0, 1])
    return corr if math.isfinite(corr) else None


def _evidence_score(sig: Signal) -> tuple[int, int, float, str]:
    """Deterministic ranking key for choosing a cluster's max-evidence representative.

    Prioritizes explicit stop-loss/take-profit completeness and metadata depth over raw confidence,
    and NEVER translates confidence into position size or probability of profit.
    """
    has_brackets = int(sig.stop_loss is not None and sig.take_profit is not None)
    has_sl = int(sig.stop_loss is not None)
    meta_richness = len(sig.metadata)
    return (has_brackets, has_sl, float(meta_richness) + 0.01 * sig.confidence, sig.strategy_id)


class CorrelationClusterRecord(BaseModel):
    """Audit record of correlated strategy votes collapsed to a single independent vote."""

    cluster_id: str
    symbol: str
    direction: SignalAction
    representative_signal_id: str
    representative_strategy_id: str
    member_strategy_ids: list[str]
    dropped_signal_ids: list[str]
    max_pairwise_rho: float | None = None


class SymbolArbitrationOutcome(BaseModel):
    """Per-symbol arbitration outcome with deduplicated independent evidence counts."""

    symbol: str
    resolved_signal: Signal
    independent_buy_votes: int = 0
    independent_sell_votes: int = 0
    raw_buy_count: int = 0
    raw_sell_count: int = 0
    clusters: list[CorrelationClusterRecord] = Field(default_factory=list)
    dropped_correlated_signal_ids: list[str] = Field(default_factory=list)
    rejected_invalid_signal_ids: list[str] = Field(default_factory=list)
    conflict_detected: bool = False
    confidence_used_for_sizing: bool = False
    confidence_treated_as_pop: bool = False


class ArbitrationBatchResult(BaseModel):
    """Result of arbitraging a batch of signals across one or more symbols."""

    outcomes_by_symbol: dict[str, SymbolArbitrationOutcome] = Field(default_factory=dict)
    resolved_signals: list[Signal] = Field(default_factory=list)
    decided_at_utc: datetime = Field(default_factory=now_utc)


class SignalArbitrator:
    """Resolves multi-strategy conflicts and deduplicates correlated strategies (rho >= 0.75)."""

    def __init__(
        self,
        *,
        correlation_threshold: float = 0.75,
        require_unanimous_direction: bool = False,
    ) -> None:
        if not (0.0 < correlation_threshold <= 1.0):
            raise ValueError("correlation_threshold must be in (0, 1]")
        self.correlation_threshold = correlation_threshold
        self.require_unanimous_direction = require_unanimous_direction

    def arbitrate(
        self,
        signals: Sequence[Signal],
        *,
        strategy_returns: Mapping[str, Sequence[float]] | None = None,
    ) -> ArbitrationBatchResult:
        grouped: dict[str, list[Signal]] = defaultdict(list)
        for sig in signals:
            grouped[sig.symbol.strip().upper()].append(sig)

        outcomes: dict[str, SymbolArbitrationOutcome] = {}
        resolved: list[Signal] = []
        ret_map = strategy_returns or {}

        for symbol in sorted(grouped.keys()):
            outcome = self._arbitrate_symbol(symbol, grouped[symbol], ret_map)
            outcomes[symbol] = outcome
            resolved.append(outcome.resolved_signal)

        return ArbitrationBatchResult(
            outcomes_by_symbol=outcomes,
            resolved_signals=resolved,
            decided_at_utc=now_utc(),
        )

    def _arbitrate_symbol(
        self,
        symbol: str,
        symbol_signals: list[Signal],
        strategy_returns: Mapping[str, Sequence[float]],
    ) -> SymbolArbitrationOutcome:
        valid_directional: list[Signal] = []
        invalid_ids: list[str] = []
        non_directional: list[Signal] = []

        for sig in symbol_signals:
            ok, _err = validate_signal_invariants(sig)
            if not ok:
                invalid_ids.append(sig.signal_id)
                continue
            if sig.status == SignalStatus.ACTIVE and sig.action in (
                SignalAction.BUY,
                SignalAction.SELL,
            ):
                valid_directional.append(sig)
            else:
                non_directional.append(sig)

        if not valid_directional:
            fallback_sig = self._build_no_trade_signal(
                symbol=symbol,
                reference=symbol_signals[0] if symbol_signals else None,
                status=SignalStatus.REJECTED if invalid_ids and not non_directional else SignalStatus.BLOCKED,
                action=SignalAction.REJECTED if invalid_ids and not non_directional else SignalAction.NO_TRADE,
                reason=(
                    "All directional signals failed invariant validation"
                    if invalid_ids and not non_directional
                    else "No active directional BUY/SELL signals to arbitrate"
                ),
                extra_meta={
                    "rejected_invalid_signal_ids": invalid_ids,
                    "confidence_used_for_sizing": False,
                    "confidence_treated_as_pop": False,
                },
            )
            return SymbolArbitrationOutcome(
                symbol=symbol,
                resolved_signal=fallback_sig,
                rejected_invalid_signal_ids=invalid_ids,
            )

        buys = [s for s in valid_directional if s.action == SignalAction.BUY]
        sells = [s for s in valid_directional if s.action == SignalAction.SELL]

        buy_reps, buy_clusters, buy_dropped = self._deduplicate_direction(
            symbol, SignalAction.BUY, buys, strategy_returns
        )
        sell_reps, sell_clusters, sell_dropped = self._deduplicate_direction(
            symbol, SignalAction.SELL, sells, strategy_returns
        )

        all_clusters = buy_clusters + sell_clusters
        all_dropped = buy_dropped + sell_dropped
        conflict = len(buy_reps) > 0 and len(sell_reps) > 0

        if conflict and (
            self.require_unanimous_direction or len(buy_reps) == len(sell_reps)
        ):
            blocked = self._build_no_trade_signal(
                symbol=symbol,
                reference=valid_directional[0],
                status=SignalStatus.BLOCKED,
                action=SignalAction.NO_TRADE,
                reason=(
                    f"Opposing independent signals on {symbol}: "
                    f"{len(buy_reps)} BUY cluster(s) vs {len(sell_reps)} SELL cluster(s)"
                ),
                extra_meta={
                    "independent_buy_votes": len(buy_reps),
                    "independent_sell_votes": len(sell_reps),
                    "dropped_correlated_signal_ids": all_dropped,
                    "confidence_used_for_sizing": False,
                    "confidence_treated_as_pop": False,
                },
            )
            return SymbolArbitrationOutcome(
                symbol=symbol,
                resolved_signal=blocked,
                independent_buy_votes=len(buy_reps),
                independent_sell_votes=len(sell_reps),
                raw_buy_count=len(buys),
                raw_sell_count=len(sells),
                clusters=all_clusters,
                dropped_correlated_signal_ids=all_dropped,
                rejected_invalid_signal_ids=invalid_ids,
                conflict_detected=True,
            )

        winning_reps = buy_reps if len(buy_reps) > len(sell_reps) else sell_reps
        winner = max(winning_reps, key=_evidence_score)
        enriched_meta = {
            **winner.metadata,
            "arbitrated_independent_votes": len(winning_reps),
            "opposing_independent_votes": (
                len(sell_reps) if winner.action == SignalAction.BUY else len(buy_reps)
            ),
            "dropped_correlated_signal_ids": all_dropped,
            "confidence_used_for_sizing": False,
            "confidence_treated_as_pop": False,
        }
        resolved_winner = winner.model_copy(update={"metadata": enriched_meta})

        return SymbolArbitrationOutcome(
            symbol=symbol,
            resolved_signal=resolved_winner,
            independent_buy_votes=len(buy_reps),
            independent_sell_votes=len(sell_reps),
            raw_buy_count=len(buys),
            raw_sell_count=len(sells),
            clusters=all_clusters,
            dropped_correlated_signal_ids=all_dropped,
            rejected_invalid_signal_ids=invalid_ids,
            conflict_detected=conflict,
        )

    def _deduplicate_direction(
        self,
        symbol: str,
        direction: SignalAction,
        sigs: list[Signal],
        strategy_returns: Mapping[str, Sequence[float]],
    ) -> tuple[list[Signal], list[CorrelationClusterRecord], list[str]]:
        if not sigs:
            return [], [], []
        if len(sigs) == 1:
            s = sigs[0]
            return (
                [s],
                [
                    CorrelationClusterRecord(
                        cluster_id=f"{symbol}:{direction.value}:c1",
                        symbol=symbol,
                        direction=direction,
                        representative_signal_id=s.signal_id,
                        representative_strategy_id=s.strategy_id,
                        member_strategy_ids=[s.strategy_id],
                        dropped_signal_ids=[],
                        max_pairwise_rho=None,
                    )
                ],
                [],
            )

        n = len(sigs)
        parent = list(range(n))
        cluster_max_rho: dict[tuple[int, int], float] = {}

        def find(x: int) -> int:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(a: int, b: int) -> None:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(n):
            for j in range(i + 1, n):
                si, sj = sigs[i], sigs[j]
                if si.strategy_id == sj.strategy_id:
                    union(i, j)
                    cluster_max_rho[(i, j)] = 1.0
                    continue
                ra = strategy_returns.get(si.strategy_id)
                rb = strategy_returns.get(sj.strategy_id)
                if ra is not None and rb is not None:
                    rho = pairwise_pearson_correlation(ra, rb)
                    if rho is not None and rho >= self.correlation_threshold:
                        union(i, j)
                        cluster_max_rho[(i, j)] = rho

        comp_members: dict[int, list[int]] = defaultdict(list)
        for idx in range(n):
            comp_members[find(idx)].append(idx)

        representatives: list[Signal] = []
        clusters: list[CorrelationClusterRecord] = []
        dropped_all: list[str] = []

        for c_num, (_root, member_indices) in enumerate(sorted(comp_members.items()), start=1):
            members = [sigs[idx] for idx in member_indices]
            rep = max(members, key=_evidence_score)
            dropped = [m.signal_id for m in members if m.signal_id != rep.signal_id]
            max_rho: float | None = None
            for i_pos, idx_a in enumerate(member_indices):
                for idx_b in member_indices[i_pos + 1 :]:
                    key = (min(idx_a, idx_b), max(idx_a, idx_b))
                    if key in cluster_max_rho:
                        r = cluster_max_rho[key]
                        max_rho = r if max_rho is None else max(max_rho, r)

            representatives.append(rep)
            dropped_all.extend(dropped)
            clusters.append(
                CorrelationClusterRecord(
                    cluster_id=f"{symbol}:{direction.value}:c{c_num}",
                    symbol=symbol,
                    direction=direction,
                    representative_signal_id=rep.signal_id,
                    representative_strategy_id=rep.strategy_id,
                    member_strategy_ids=[m.strategy_id for m in members],
                    dropped_signal_ids=dropped,
                    max_pairwise_rho=round(max_rho, 4) if max_rho is not None else None,
                )
            )

        return representatives, clusters, dropped_all

    @staticmethod
    def _build_no_trade_signal(
        *,
        symbol: str,
        reference: Signal | None,
        status: SignalStatus,
        action: SignalAction,
        reason: str,
        extra_meta: dict[str, Any],
    ) -> Signal:
        return Signal(
            signal_id=str(uuid4()),
            strategy_id="signal_arbitrator",
            strategy_version="0.1.0",
            symbol=symbol,
            timeframe=reference.timeframe if reference else Timeframe.H1,
            ts_utc=reference.ts_utc if reference else now_utc(),
            action=action,
            status=status,
            confidence=0.0,
            regime=reference.regime if reference else MarketRegime.NO_TRADE,
            reason=reason,
            signal_fingerprint=f"arb:{symbol}:{status.value}",
            metadata=extra_meta,
        )
