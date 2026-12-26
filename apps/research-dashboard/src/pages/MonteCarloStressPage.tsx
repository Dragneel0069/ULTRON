import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { CANDIDATE_STRATEGY_IDS, type ValidationSuiteResult } from '../types/lab';
import { formatMetricValue } from '../utils/format';

export const MonteCarloStressPage: React.FC = () => {
  const { selectedSymbol, selectedTimeframe } = useLabContext();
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
        message: err instanceof Error ? err.message : 'Failed to load Monte Carlo & stress results',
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

  const mc = suite?.monte_carlo ?? null;
  const bs = suite?.block_bootstrap ?? null;
  const cs = suite?.cost_stress ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Monte Carlo, Bootstrap &amp; Cost Stress Testing</h1>
          <p className="text-xs text-slate-400">
            Trade-order resampling, block bootstrap confidence intervals, and 1.5x/2x/3x transaction cost stress tests
          </p>
        </div>
        <select
          aria-label="MC strategy"
          value={strategyId}
          onChange={(e) => setStrategyId(e.target.value)}
          className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
        >
          {CANDIDATE_STRATEGY_IDS.map((id) => (
            <option key={id} value={id}>{id}</option>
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
      {!loading && !error && !mc && !cs && !bs && (
        <LabEmptyState title="No Stress Suite Data" description="Execute validation suite to inspect stress percentiles." />
      )}

      {!loading && !error && (mc || bs) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {mc && (
            <section className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-3 text-xs font-mono tabular-nums">
              <h2 className="text-sm font-sans font-semibold text-slate-200">
                Monte Carlo ({mc.simulations} sims, seed={mc.seed})
              </h2>
              <div className="grid grid-cols-2 gap-2">
                <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <span className="text-slate-400 block">Return p05 / p50 / p95</span>
                  <strong>{mc.return_p05_pct.toFixed(1)}% / {mc.return_p50_pct.toFixed(1)}% / {mc.return_p95_pct.toFixed(1)}%</strong>
                </div>
                <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <span className="text-slate-400 block">Max DD p50 / p95</span>
                  <strong className="text-rose-300">{mc.max_dd_p50_pct.toFixed(1)}% / {mc.max_dd_p95_pct.toFixed(1)}%</strong>
                </div>
              </div>
              <p className="text-slate-300">Probability of Loss: {mc.probability_of_loss_pct.toFixed(1)}%</p>
            </section>
          )}

          {bs && (
            <section className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-3 text-xs font-mono tabular-nums">
              <h2 className="text-sm font-sans font-semibold text-slate-200">
                Block Bootstrap (block={bs.block_size}, horizon={bs.horizon_days}d)
              </h2>
              <div className="grid grid-cols-2 gap-2">
                <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <span className="text-slate-400 block">Return p05 / p50 / p95</span>
                  <strong>{bs.return_p05_pct.toFixed(1)}% / {bs.return_p50_pct.toFixed(1)}% / {bs.return_p95_pct.toFixed(1)}%</strong>
                </div>
                <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <span className="text-slate-400 block">Max DD p50 / p95</span>
                  <strong className="text-rose-300">{bs.max_dd_p50_pct.toFixed(1)}% / {bs.max_dd_p95_pct.toFixed(1)}%</strong>
                </div>
              </div>
            </section>
          )}
        </div>
      )}

      {!loading && !error && cs && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
          <div className="flex items-center justify-between text-xs font-mono">
            <h2 className="text-sm font-sans font-semibold text-slate-200">Transaction Cost Stress Matrix</h2>
            <span>
              Survives 2x: <strong className={cs.survives_2x ? 'text-emerald-400' : 'text-rose-400'}>{String(cs.survives_2x)}</strong> ·
              Survives 3x: <strong className={cs.survives_3x ? 'text-emerald-400' : 'text-rose-400'}>{String(cs.survives_3x)}</strong>
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left font-mono tabular-nums">
              <thead className="text-slate-400 border-b border-[#1F2937]">
                <tr>
                  <th className="py-2 pr-3">Cost Multiplier</th>
                  <th className="py-2 pr-3 text-right">Net PnL</th>
                  <th className="py-2 pr-3 text-right">Return %</th>
                  <th className="py-2 pr-3 text-right">Sharpe</th>
                  <th className="py-2 text-right">Profitable</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1F2937]">
                {cs.levels.map((lvl) => (
                  <tr key={lvl.multiplier}>
                    <td className="py-2 pr-3">{lvl.multiplier.toFixed(1)}x</td>
                    <td className="py-2 pr-3 text-right">{lvl.net_pnl_acct.toFixed(2)}</td>
                    <td className="py-2 pr-3 text-right">{formatMetricValue(lvl.total_return_pct, 2, '%')}</td>
                    <td className="py-2 pr-3 text-right">{formatMetricValue(lvl.sharpe_ratio)}</td>
                    <td className={`py-2 text-right ${lvl.profitable ? 'text-emerald-400' : 'text-rose-400'}`}>
                      {lvl.profitable ? 'PASS' : 'FAIL'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
};
