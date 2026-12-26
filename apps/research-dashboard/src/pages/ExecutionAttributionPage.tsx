import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import type { BacktestResult } from '../types/lab';
import { formatCurrency } from '../utils/format';

export const ExecutionAttributionPage: React.FC = () => {
  const [runs, setRuns] = useState<BacktestResult[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setRuns(await labApi.getBacktests());
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load execution attribution',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const latest = runs[0] ?? null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Execution &amp; Slippage Attribution</h1>
        <p className="text-xs text-slate-400">
          Transaction cost drag breakdown: spread drag, slippage drag, commissions, overnight swap, partial fills, and rejected orders
        </p>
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
      {!loading && !error && !latest && (
        <LabEmptyState title="No Execution Attribution Data" description="Run a backtest to inspect cost drag attribution." />
      )}

      {!loading && !error && latest && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4 text-xs font-mono tabular-nums">
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Commissions</span>
            <strong className="text-lg text-rose-300">
              {formatCurrency(latest.metrics?.total_commissions_acct ?? 0)}
            </strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Spread Drag</span>
            <strong className="text-lg text-rose-300">
              {formatCurrency(latest.metrics?.total_spread_drag_acct ?? 0)}
            </strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Slippage Drag</span>
            <strong className="text-lg text-rose-300">
              {formatCurrency(latest.metrics?.total_slippage_drag_acct ?? 0)}
            </strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Swap / Rollover</span>
            <strong className="text-lg text-amber-300">
              {formatCurrency(latest.metrics?.total_swap_drag_acct ?? 0)}
            </strong>
          </div>
          <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <span className="text-slate-400 block">Total Cost Drag</span>
            <strong className="text-lg text-rose-400">
              {formatCurrency(latest.metrics?.total_cost_drag_acct ?? 0)}
            </strong>
          </div>
        </div>
      )}
    </div>
  );
};
