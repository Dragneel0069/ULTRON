import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { MetricCard } from '../components/MetricCard';
import { CANDIDATE_STRATEGY_IDS, CLOSED_UNIVERSE_SYMBOLS, type ValidationSuiteResult } from '../types/lab';
import { formatMetricValue } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const WalkForwardCvPage: React.FC = () => {
  const { timezone, selectedSymbol, setSelectedSymbol, selectedTimeframe } = useLabContext();
  const [strategyId, setStrategyId] = useState<string>('ts_momentum');
  const [suite, setSuite] = useState<ValidationSuiteResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await labApi.runValidationSuite(strategyId, selectedSymbol, selectedTimeframe);
      setSuite(res);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load walk-forward & CV',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol, selectedTimeframe, strategyId]);

  useEffect(() => {
    void load();
  }, [load]);

  const wf = suite?.walk_forward ?? null;
  const pcv = suite?.purged_cv ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Walk-Forward &amp; Purged Cross-Validation</h1>
          <p className="text-xs text-slate-400">
            Anchored/rolling out-of-sample walk-forward folds and purged/embargoed CV preventing label overlap leakage
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="WF strategy"
            value={strategyId}
            onChange={(e) => setStrategyId(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CANDIDATE_STRATEGY_IDS.map((id) => (
              <option key={id} value={id}>{id}</option>
            ))}
          </select>
          <select
            aria-label="WF symbol"
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>{s}</option>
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
      {!loading && !error && !wf && !pcv && (
        <LabEmptyState title="No Walk-Forward Data" description="Run validation suite to generate OOS folds." />
      )}

      {!loading && !error && wf && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-4">
          <div className="flex flex-wrap justify-between items-center text-xs font-mono">
            <h2 className="text-sm font-sans font-semibold text-slate-200">
              Walk-Forward ({wf.window_type}) — Positive Folds: {wf.positive_folds}/{wf.total_folds}
            </h2>
            <span className="text-slate-400">
              Stitched OOS Sharpe: {formatMetricValue(wf.stitched_oos_metrics.sharpe_ratio)}
            </span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <MetricCard label="Stitched Return" metric={wf.stitched_oos_metrics.total_return_pct} suffix="%" />
            <MetricCard label="Stitched Sharpe" metric={wf.stitched_oos_metrics.sharpe_ratio} />
            <MetricCard label="Stitched Max DD" metric={wf.stitched_oos_metrics.max_drawdown_pct} suffix="%" />
            <MetricCard label="Stitched PF" metric={wf.stitched_oos_metrics.profit_factor} />
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left font-mono tabular-nums">
              <thead className="text-slate-400 border-b border-[#1F2937]">
                <tr>
                  <th className="py-2 pr-3">Fold</th>
                  <th className="py-2 pr-3">OOS Window</th>
                  <th className="py-2 pr-3 text-right">Trades</th>
                  <th className="py-2 pr-3 text-right">OOS Return</th>
                  <th className="py-2">OOS Sharpe</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1F2937]">
                {wf.folds.map((f) => (
                  <tr key={f.fold_index}>
                    <td className="py-2 pr-3">#{f.fold_index}</td>
                    <td className="py-2 pr-3 text-slate-300">
                      {formatTimestamp(f.test_start_utc, timezone, false)} → {formatTimestamp(f.test_end_utc, timezone, false)}
                    </td>
                    <td className="py-2 pr-3 text-right">{f.oos_trades_count}</td>
                    <td className="py-2 pr-3 text-right">{formatMetricValue(f.oos_metrics.total_return_pct, 2, '%')}</td>
                    <td className="py-2">{formatMetricValue(f.oos_metrics.sharpe_ratio)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {!loading && !error && pcv && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-200">
            Purged &amp; Embargoed CV ({pcv.n_folds} folds · purge={pcv.purge_bars} bars · embargo={pcv.embargo_bars} bars)
          </h2>
          <p className="text-xs font-mono text-slate-300">
            Mean OOS Sharpe: {formatMetricValue(pcv.mean_oos_sharpe)} · Mean OOS Return: {pcv.mean_oos_return_pct.toFixed(2)}%
          </p>
        </section>
      )}
    </div>
  );
};
