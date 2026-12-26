import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EquityCurveChart } from '../components/EquityCurveChart';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import type { EquityPoint, PortfolioSummary } from '../types/ultron';
import { formatCurrency, formatNumber, formatPct } from '../utils/format';

export const PerformanceAnalyticsPage: React.FC = () => {
  const { timezone } = useAppContext();
  const [summary, setSummary] = useState<PortfolioSummary | null>(null);
  const [curve, setCurve] = useState<EquityPoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, c] = await Promise.all([
        apiClient.getPortfolioSummary(),
        apiClient.getEquityCurve(),
      ]);
      setSummary(s);
      setCurve(c);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load performance analytics',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAnalytics();
  }, [loadAnalytics]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Performance Analytics</h1>
          <p className="text-xs text-slate-400">
            Account equity curve, drawdown profile, open risk exposure, and leverage telemetry
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadAnalytics()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadAnalytics()}
        />
      )}

      {!loading && !error && summary && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-xs font-mono tabular-nums">
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-slate-400 block">Realized PnL</span>
              <strong
                className={`text-lg ${
                  summary.account.realized_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                {formatCurrency(summary.account.realized_pnl, summary.account.account_currency, true)}
              </strong>
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-slate-400 block">Equity / Peak</span>
              <strong className="text-lg text-slate-100">
                {formatCurrency(summary.account.equity, summary.account.account_currency)} /{' '}
                {formatCurrency(summary.drawdown.peak_equity, summary.account.account_currency)}
              </strong>
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-slate-400 block">Open Risk / Leverage</span>
              <strong className="text-lg text-slate-100">
                {formatPct(summary.exposure.total_open_risk_pct)} / {formatNumber(summary.exposure.portfolio_leverage)}x
              </strong>
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-slate-400 block">Drawdown / Halt Limit</span>
              <strong className="text-lg text-rose-300">
                {formatPct(summary.drawdown.drawdown_pct)} / {formatPct(summary.drawdown.max_drawdown_halt_pct)}
              </strong>
            </div>
          </div>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">Equity Curve</h2>
            {curve.length === 0 ? (
              <EmptyState
                title="No Equity Curve Points"
                description="Portfolio snapshots will populate the equity curve once trading activity occurs."
              />
            ) : (
              <EquityCurveChart points={curve} timezone={timezone} />
            )}
          </section>
        </>
      )}
    </div>
  );
};
