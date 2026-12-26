import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { CLOSED_UNIVERSE_SYMBOLS, SUPPORTED_TIMEFRAMES, type Timeframe } from '../types/lab';

export const FeatureIndicatorLabPage: React.FC = () => {
  const { selectedSymbol, setSelectedSymbol, selectedTimeframe, setSelectedTimeframe } = useLabContext();
  const [data, setData] = useState<{ indicators: Record<string, unknown> | null } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await labApi.getIntelligence(selectedSymbol, selectedTimeframe);
      setData(res);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load feature indicators',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol, selectedTimeframe]);

  useEffect(() => {
    void load();
  }, [load]);

  const indicators = data?.indicators ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Feature &amp; Indicator Lab</h1>
          <p className="text-xs text-slate-400">
            Causal zero-lookahead TA indicators (EMA, Wilder ATR, RSI, ADX, Kaufman ER, realized vol, z-score)
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Feature lab symbol"
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <select
            aria-label="Feature lab timeframe"
            value={selectedTimeframe}
            onChange={(e) => setSelectedTimeframe(e.target.value as Timeframe)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {SUPPORTED_TIMEFRAMES.map((tf) => (
              <option key={tf} value={tf}>{tf}</option>
            ))}
          </select>
        </div>
      </div>

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void load()}
        />
      )}
      {!loading && !error && !indicators && (
        <LabEmptyState title="No Feature Snapshot" description="Select a populated dataset symbol/timeframe." />
      )}
      {!loading && !error && indicators && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs font-mono tabular-nums">
          {Object.entries(indicators).map(([k, v]) => (
            <div key={k} className="p-3.5 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-slate-400 block">{k}</span>
              <strong className="text-slate-100 text-sm mt-1 block">
                {typeof v === 'number' ? v.toFixed(5) : String(v ?? '—')}
              </strong>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
