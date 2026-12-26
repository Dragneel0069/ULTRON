import React, { useCallback, useEffect, useState } from 'react';
import { Lock } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { MetricCard } from '../components/MetricCard';
import type { BacktestResult, HoldoutSlice, ValidationSuiteResult } from '../types/lab';
import { formatTimestamp } from '../utils/timezone';

export const OverfittingValidationPage: React.FC = () => {
  const { timezone, selectedSymbol, selectedTimeframe } = useLabContext();
  const [backtests, setBacktests] = useState<BacktestResult[]>([]);
  const [holdouts, setHoldouts] = useState<HoldoutSlice[]>([]);
  const [suite, setSuite] = useState<ValidationSuiteResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [bt, hl, val] = await Promise.all([
        labApi.getBacktests(),
        labApi.getHoldoutLocks().catch(() => [] as HoldoutSlice[]),
        labApi.runValidationSuite('ts_momentum', selectedSymbol, selectedTimeframe).catch(() => null),
      ]);
      setBacktests(bt);
      setHoldouts(hl);
      setSuite(val);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load overfitting diagnostics',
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

  const latest = backtests[0] ?? null;
  const dsrMetric = suite?.dsr ?? latest?.metrics.deflated_sharpe_ratio;
  const pboMetric = suite?.pbo ?? latest?.metrics.probability_of_backtest_overfitting;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Overfitting &amp; Statistical Validation (DSR / PBO)</h1>
        <p className="text-xs text-slate-400">
          Deflated Sharpe Ratio, Probability of Backtest Overfitting (CSCV), parameter stability, and locked final holdout governance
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

      {!loading && !error && (
        <div className="space-y-6">
          {latest && dsrMetric && pboMetric ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <MetricCard label="Deflated Sharpe (DSR)" metric={dsrMetric} />
              <MetricCard label="PBO (CSCV)" metric={pboMetric} />
              <MetricCard label="Sharpe Ratio" metric={latest.metrics.sharpe_ratio} />
              <MetricCard label="Tail Ratio" metric={latest.metrics.tail_ratio} />
            </div>
          ) : (
            <LabEmptyState
              title="No Overfitting Metrics Yet"
              description="Run a backtest with >= 20 trades to compute guarded DSR and PBO metrics."
            />
          )}

          {suite?.parameter_stability && (
            <section className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] text-xs font-mono">
              <h2 className="text-sm font-sans font-semibold text-slate-200 mb-2">Parameter Plateau Stability</h2>
              <p className="text-slate-300">
                Plateau Ratio: {(suite.parameter_stability.plateau_ratio * 100).toFixed(1)}% (threshold{' '}
                {(suite.parameter_stability.threshold_ratio * 100).toFixed(1)}%) —{' '}
                <strong className={suite.parameter_stability.is_stable ? 'text-emerald-400' : 'text-rose-400'}>
                  {suite.parameter_stability.is_stable ? 'STABLE PLATEAU' : 'SHARP PEAK / OVERFIT RISK'}
                </strong>
              </p>
            </section>
          )}

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
            <div className="flex items-center gap-2">
              <Lock className="w-4 h-4 text-amber-400" />
              <h2 className="text-sm font-semibold text-slate-200">
                Locked Final Holdout Slices ({holdouts.length})
              </h2>
            </div>
            {holdouts.length === 0 ? (
              <p className="text-xs text-slate-400">
                No final holdout slices locked yet. Holdouts enforce HoldoutContaminationError if repeatedly tuned against.
              </p>
            ) : (
              <div className="space-y-2 text-xs font-mono">
                {holdouts.map((h) => (
                  <div
                    key={`${h.dataset_id}-${h.slice_sha256}`}
                    data-testid="holdout-lock-card"
                    className="p-3 rounded bg-[#0B0F17] border border-amber-500/35 flex flex-wrap justify-between gap-2"
                  >
                    <div>
                      <span className="text-amber-300 font-bold">
                        {h.locked ? 'LOCKED' : 'UNLOCKED'} · {h.symbol} ({h.timeframe})
                      </span>
                      <div className="text-slate-400">
                        {formatTimestamp(h.holdout_start_utc, timezone, false)} →{' '}
                        {formatTimestamp(h.holdout_end_utc, timezone, false)}
                      </div>
                    </div>
                    <div className="text-right text-slate-400">
                      <div>SHA-256: {h.slice_sha256.slice(0, 14)}…</div>
                      <div>Access Count: {h.access_count}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
};
