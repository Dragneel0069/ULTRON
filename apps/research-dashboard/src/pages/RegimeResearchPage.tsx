import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { formatMetricValue } from '../utils/format';

export const RegimeResearchPage: React.FC = () => {
  const { selectedSymbol, selectedTimeframe } = useLabContext();
  const [regimeState, setRegimeState] = useState<Record<string, unknown> | null>(null);
  const [breakdown, setBreakdown] = useState<
    Array<{
      regime: string;
      trades_count: number;
      win_rate_pct: { value: number | null; status: 'OK' | 'INSUFFICIENT_DATA' | 'NOT_APPLICABLE'; reason: string };
      net_pnl_acct: number;
      profit_factor: { value: number | null; status: 'OK' | 'INSUFFICIENT_DATA' | 'NOT_APPLICABLE'; reason: string };
    }>
  >([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [intel, val] = await Promise.all([
        labApi.getIntelligence(selectedSymbol, selectedTimeframe),
        labApi.runValidationSuite('ts_momentum', selectedSymbol, selectedTimeframe).catch(() => null),
      ]);
      setRegimeState(intel.regime);
      setBreakdown(val?.regime_breakdown ?? []);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load regime research',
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

  const probs = (regimeState?.regime_probabilities as Record<string, number> | undefined) ?? {};

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">10-Regime Research &amp; Hysteresis</h1>
        <p className="text-xs text-slate-400">
          Probability distributions across all 10 quantitative regimes, dwell-bar hysteresis, and regime-specific performance attribution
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

      {!loading && !error && Object.keys(probs).length === 0 && (
        <LabEmptyState title="No Regime Probabilities" description="Run intelligence snapshot to classify market regimes." />
      )}

      {!loading && !error && Object.keys(probs).length > 0 && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
          <h2 className="text-sm font-semibold text-slate-200">
            Selected Regime: {String(regimeState?.selected_regime ?? 'NO_TRADE')}
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {Object.entries(probs).map(([name, prob]) => (
              <div key={name} className="space-y-1">
                <div className="flex justify-between text-xs font-mono">
                  <span>{name}</span>
                  <span>{(prob * 100).toFixed(1)}%</span>
                </div>
                <div className="h-2 rounded bg-[#0B0F17]">
                  <div
                    className="h-full rounded bg-violet-500"
                    style={{ width: `${Math.min(100, prob * 100)}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {!loading && !error && breakdown.length > 0 && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
          <h2 className="text-sm font-semibold text-slate-200 mb-3">Regime-Specific Strategy Breakdown</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left font-mono tabular-nums">
              <thead className="text-slate-400 border-b border-[#1F2937]">
                <tr>
                  <th className="py-2 pr-3">Regime</th>
                  <th className="py-2 pr-3 text-right">Trades</th>
                  <th className="py-2 pr-3 text-right">Win Rate</th>
                  <th className="py-2 pr-3 text-right">Profit Factor</th>
                  <th className="py-2 text-right">Net PnL</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1F2937]">
                {breakdown.map((row) => (
                  <tr key={row.regime}>
                    <td className="py-2 pr-3 text-slate-200">{row.regime}</td>
                    <td className="py-2 pr-3 text-right">{row.trades_count}</td>
                    <td className="py-2 pr-3 text-right">{formatMetricValue(row.win_rate_pct, 1, '%')}</td>
                    <td className="py-2 pr-3 text-right">{formatMetricValue(row.profit_factor, 2)}</td>
                    <td className={`py-2 text-right ${row.net_pnl_acct >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                      {row.net_pnl_acct.toFixed(2)}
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
