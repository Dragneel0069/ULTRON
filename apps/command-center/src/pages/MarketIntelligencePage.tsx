import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { FeedStateBadge, RegimeBadge } from '../components/StatusBadges';
import {
  CLOSED_UNIVERSE_SYMBOLS,
  SUPPORTED_TIMEFRAMES,
  type IntelligenceBundle,
  type Timeframe,
} from '../types/ultron';
import { formatNumber, formatPct, formatPrice } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const MarketIntelligencePage: React.FC = () => {
  const {
    timezone,
    selectedSymbol,
    setSelectedSymbol,
    selectedTimeframe,
    setSelectedTimeframe,
  } = useAppContext();
  const [intel, setIntel] = useState<IntelligenceBundle | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadIntel = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.getIntelligence(selectedSymbol, selectedTimeframe);
      setIntel(data);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load market intelligence',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol, selectedTimeframe]);

  useEffect(() => {
    void loadIntel();
  }, [loadIntel]);

  const regimeEntries = intel?.regime
    ? Object.entries(intel.regime.regime_probabilities).sort((a, b) => b[1] - a[1])
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Market Intelligence</h1>
          <p className="text-xs text-slate-400">
            Workspace data · Causal TA indicators, market structure, FX/Gold intel, and 10-regime probabilities
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Intelligence symbol"
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select
            aria-label="Intelligence timeframe"
            value={selectedTimeframe}
            onChange={(e) => setSelectedTimeframe(e.target.value as Timeframe)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {SUPPORTED_TIMEFRAMES.map((tf) => (
              <option key={tf} value={tf}>
                {tf}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void loadIntel()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadIntel()}
        />
      )}
      {!loading && !error && !intel && (
        <EmptyState title="No Intelligence Snapshot" description="Intelligence engine returned no data." />
      )}

      {!loading && !error && intel && (
        <div className="space-y-6">
          {/* 10-Regime Classifier */}
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-slate-200">10-Regime Probability Distribution</h2>
                <FeedStateBadge state={intel.feed_state} />
              </div>
              {intel.regime && (
                <div className="flex items-center gap-2 text-xs font-mono">
                  <RegimeBadge regime={intel.regime.selected_regime} isNoTrade={intel.regime.is_no_trade} />
                  <span className="text-slate-400">
                    Confidence: <strong className="text-slate-100">{formatPct(intel.regime.confidence * 100)}</strong>
                  </span>
                  <span className="text-slate-400">Dwell: {intel.regime.dwell_bars} bars</span>
                </div>
              )}
            </div>

            {intel.regime?.is_no_trade && intel.regime.no_trade_reasons.length > 0 && (
              <div className="mb-4 p-3 rounded bg-red-950/30 border border-red-500/40 text-xs text-red-200">
                NO_TRADE Reasons: {intel.regime.no_trade_reasons.join('; ')}
              </div>
            )}

            {regimeEntries.length === 0 ? (
              <EmptyState title="No Regime Data" description="Insufficient bars for 10-regime classification." />
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {regimeEntries.map(([name, prob]) => (
                  <div key={name} className="space-y-1">
                    <div className="flex justify-between text-xs font-mono">
                      <span className="text-slate-300">{name}</span>
                      <span className="tabular-nums text-slate-200">{(prob * 100).toFixed(1)}%</span>
                    </div>
                    <div className="h-2 rounded bg-[#0B0F17] overflow-hidden">
                      <div
                        className={`h-full rounded ${
                          name === intel.regime?.selected_regime ? 'bg-emerald-500' : 'bg-blue-500/60'
                        }`}
                        style={{ width: `${Math.min(100, Math.max(0, prob * 100))}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            {/* Causal Technical Indicators */}
            <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
              <h2 className="text-sm font-semibold text-slate-200 mb-3">Causal Technical Indicators</h2>
              {intel.indicators ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs font-mono tabular-nums">
                  <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">EMA 20 / 50</span>
                    <span className="text-slate-100">
                      {formatPrice(intel.indicators.ema_20, intel.symbol)} /{' '}
                      {formatPrice(intel.indicators.ema_50, intel.symbol)}
                    </span>
                  </div>
                  <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">RSI (14)</span>
                    <span className="text-slate-100">{formatNumber(intel.indicators.rsi_14, 2)}</span>
                  </div>
                  <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">ATR (14)</span>
                    <span className="text-slate-100">{formatPrice(intel.indicators.atr_14, intel.symbol)}</span>
                  </div>
                  <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">ADX (14)</span>
                    <span className="text-slate-100">{formatNumber(intel.indicators.adx_14, 2)}</span>
                  </div>
                  <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Kaufman ER</span>
                    <span className="text-slate-100">{formatNumber(intel.indicators.ker_10, 3)}</span>
                  </div>
                  <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Z-Score (20)</span>
                    <span className="text-slate-100">{formatNumber(intel.indicators.zscore_20, 2)}</span>
                  </div>
                </div>
              ) : (
                <EmptyState title="No Indicators" description="Insufficient closed bars for TA indicators." />
              )}
            </section>

            {/* Market Structure + FX/Gold Intel */}
            <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-200">Market Structure &amp; Macro Intel</h2>
                {intel.indicators && (
                  <span className="text-[11px] font-mono text-slate-400">
                    {formatTimestamp(intel.indicators.as_of_utc, timezone)}
                  </span>
                )}
              </div>

              {intel.market_structure && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs font-mono">
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Bias</span>
                    <strong className="text-slate-100">{intel.market_structure.bias}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Swings</span>
                    <strong className="text-slate-100">{intel.market_structure.swings.length}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">BOS/CHoCH</span>
                    <strong className="text-slate-100">{intel.market_structure.structure_breaks.length}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Active FVGs</span>
                    <strong className="text-slate-100">
                      {(intel.market_structure.fair_value_gaps ?? []).filter((f) => !f.mitigated).length}
                    </strong>
                  </div>
                </div>
              )}

              {intel.forex_intel?.currency_strength && (
                <div>
                  <h3 className="text-xs font-semibold text-slate-300 mb-2">
                    G10 Currency Strength ({intel.forex_intel.session_liquidity_state})
                  </h3>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(intel.forex_intel.currency_strength).map(([ccy, val]) => (
                      <span
                        key={ccy}
                        className="px-2 py-1 rounded bg-[#0B0F17] border border-[#1F2937] text-xs font-mono tabular-nums"
                      >
                        {ccy}:{' '}
                        <strong className={val >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                          {val >= 0 ? `+${val.toFixed(2)}` : val.toFixed(2)}
                        </strong>
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {intel.gold_intel && (
                <div className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] text-xs font-mono">
                  <span className="text-amber-300 font-semibold">XAUUSD Intelligence: </span>
                  <span className="text-slate-300">
                    Trend={intel.gold_intel.trend_state || 'N/A'} · RealYield=
                    {intel.gold_intel.real_yield_regime || 'N/A'}
                  </span>
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
};
