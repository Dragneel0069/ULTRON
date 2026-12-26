import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { CLOSED_UNIVERSE_SYMBOLS } from '../types/lab';

export const SignalDiagnosticsPage: React.FC = () => {
  const { selectedSymbol, setSelectedSymbol } = useLabContext();
  const [signals, setSignals] = useState<Array<Record<string, unknown>>>([]);
  const [arbitration, setArbitration] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await labApi.getSignals(selectedSymbol);
      setSignals(res.signals);
      setArbitration(res.arbitration);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load signal diagnostics',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol]);

  useEffect(() => {
    void load();
  }, [load]);

  const countByStatus = signals.reduce<Record<string, number>>((acc, s) => {
    const k = String(s.status || 'UNKNOWN');
    acc[k] = (acc[k] || 0) + 1;
    return acc;
  }, {});
  const outcomesCount =
    arbitration && typeof arbitration.outcomes_by_symbol === 'object' && arbitration.outcomes_by_symbol
      ? Object.keys(arbitration.outcomes_by_symbol as Record<string, unknown>).length
      : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Signal Diagnostics &amp; Decay</h1>
          <p className="text-xs text-slate-400">
            Signal status distribution (ACTIVE / BLOCKED / INSUFFICIENT_DATA / REJECTED) and correlation deduplication
          </p>
        </div>
        <select
          aria-label="Signal diagnostics symbol"
          value={selectedSymbol}
          onChange={(e) => setSelectedSymbol(e.target.value)}
          className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
        >
          {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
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
      {!loading && !error && signals.length === 0 && (
        <LabEmptyState title="No Signal Samples" description="Run strategy evaluation or backtests to inspect signal decay." />
      )}

      {!loading && !error && signals.length > 0 && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono">
            {Object.entries(countByStatus).map(([status, count]) => (
              <div key={status} className="p-3 rounded-lg bg-[#111827] border border-[#1F2937]">
                <span className="text-slate-400 block">{status}</span>
                <strong className="text-lg text-slate-100">{count}</strong>
              </div>
            ))}
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] text-xs">
            <h2 className="text-sm font-semibold text-slate-200 mb-2">
              Arbitration &amp; Correlation Cluster Outcomes ({outcomesCount})
            </h2>
            <p className="text-slate-400">
              Pairwise return-correlated signals (&rho; &ge; 0.75) are deduplicated so correlated strategies never double-count evidence.
            </p>
          </div>
        </div>
      )}
    </div>
  );
};
