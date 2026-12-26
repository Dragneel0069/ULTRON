import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw, ShieldAlert } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { FeedStateBadge, OperatingModeBadge, SignalBadge } from '../components/StatusBadges';
import type { PortfolioSummary, PositionRecord, Signal } from '../types/ultron';
import { formatCurrency, formatPct, formatPrice } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const OverviewPage: React.FC = () => {
  const { timezone, operatingMode, feedState, killSwitchActive } = useAppContext();
  const [portfolio, setPortfolio] = useState<PortfolioSummary | null>(null);
  const [positions, setPositions] = useState<PositionRecord[]>([]);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [p, pos, sig] = await Promise.all([
        apiClient.getPortfolioSummary(),
        apiClient.getPositions(),
        apiClient.getSignals(),
      ]);
      setPortfolio(p);
      setPositions(pos);
      setSignals(sig.signals);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load overview telemetry',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const clusterRiskPct = portfolio?.exposure.cluster_risk_pct?.USD_XAU_CLUSTER ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Command Center Overview</h1>
          <p className="text-xs text-slate-400">
            Exclusive Forex &amp; Gold execution telemetry, portfolio exposure, and live signal pipeline
          </p>
        </div>
        <div className="flex items-center gap-2">
          <OperatingModeBadge mode={operatingMode} />
          <FeedStateBadge state={feedState} />
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E] text-slate-200"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {killSwitchActive && (
        <div
          role="alert"
          className="flex items-center gap-3 p-4 rounded-lg bg-red-950/40 border border-red-500/50 text-red-200"
        >
          <ShieldAlert className="w-5 h-5 text-red-400 shrink-0" />
          <div className="text-xs">
            <strong className="uppercase tracking-wider">Emergency Kill Switch Active:</strong> All new
            order submissions are suspended by ULTRON Risk until explicitly reset by an Operator or Admin.
          </div>
        </div>
      )}

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadData()}
        />
      )}

      {!loading && !error && portfolio && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Account Equity</p>
              <p className="text-2xl font-mono font-bold tabular-nums text-slate-100 mt-1">
                {formatCurrency(portfolio.account.equity, portfolio.account.account_currency)}
              </p>
              <p className="text-xs font-mono tabular-nums text-slate-400 mt-1">
                Balance: {formatCurrency(portfolio.account.balance, portfolio.account.account_currency)}
              </p>
            </div>

            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Unrealized PnL</p>
              <p
                className={`text-2xl font-mono font-bold tabular-nums mt-1 ${
                  portfolio.account.unrealized_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'
                }`}
              >
                {formatCurrency(portfolio.account.unrealized_pnl, portfolio.account.account_currency, true)}
              </p>
              <p className="text-xs font-mono tabular-nums text-slate-400 mt-1">
                Realized: {formatCurrency(portfolio.account.realized_pnl, portfolio.account.account_currency, true)}
              </p>
            </div>

            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Open Risk &amp; Drawdown</p>
              <p className="text-2xl font-mono font-bold tabular-nums text-amber-300 mt-1">
                {formatPct(portfolio.exposure.total_open_risk_pct)}
              </p>
              <p className="text-xs font-mono tabular-nums text-slate-400 mt-1">
                Drawdown: {formatPct(portfolio.drawdown.drawdown_pct)} · USD+XAU: {formatPct(clusterRiskPct)}
              </p>
            </div>

            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <p className="text-[11px] uppercase tracking-wider text-slate-400">Free Margin</p>
              <p className="text-2xl font-mono font-bold tabular-nums text-slate-100 mt-1">
                {formatCurrency(portfolio.account.free_margin, portfolio.account.account_currency)}
              </p>
              <p className="text-xs font-mono tabular-nums text-slate-400 mt-1">
                Used: {formatCurrency(portfolio.account.margin_used, portfolio.account.account_currency)}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
              <h2 className="text-sm font-semibold text-slate-200 mb-3">
                Open Positions ({positions.length})
              </h2>
              {positions.length === 0 ? (
                <EmptyState
                  title="No Open Positions"
                  description="No active Forex or Gold positions in the current account."
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="text-slate-400 border-b border-[#1F2937]">
                      <tr>
                        <th className="py-2 pr-3">Symbol</th>
                        <th className="py-2 pr-3">Side</th>
                        <th className="py-2 pr-3 text-right">Lots</th>
                        <th className="py-2 pr-3 text-right">Entry</th>
                        <th className="py-2 text-right">uPnL</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#1F2937] font-mono tabular-nums">
                      {positions.map((pos) => (
                        <tr key={pos.position_id}>
                          <td className="py-2 pr-3 font-semibold text-slate-100">{pos.symbol}</td>
                          <td
                            className={`py-2 pr-3 ${
                              pos.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'
                            }`}
                          >
                            {pos.side}
                          </td>
                          <td className="py-2 pr-3 text-right">{pos.lots.toFixed(2)}</td>
                          <td className="py-2 pr-3 text-right">{formatPrice(pos.entry_price, pos.symbol)}</td>
                          <td
                            className={`py-2 text-right ${
                              pos.unrealized_pnl_acct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                            }`}
                          >
                            {formatCurrency(pos.unrealized_pnl_acct, portfolio.account.account_currency, true)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
              <h2 className="text-sm font-semibold text-slate-200 mb-3">
                Recent Signals ({signals.length})
              </h2>
              {signals.length === 0 ? (
                <EmptyState
                  title="No Recent Signals"
                  description="Strategy arbitration has not emitted any signals in the current window."
                />
              ) : (
                <div className="space-y-2.5">
                  {signals.slice(0, 6).map((sig) => (
                    <div
                      key={sig.signal_id}
                      className="flex items-center justify-between gap-3 p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]"
                    >
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono font-semibold text-xs text-slate-100">
                            {sig.symbol}
                          </span>
                          <SignalBadge action={sig.action} status={sig.status} />
                          <span className="text-[11px] font-mono text-slate-400">{sig.strategy_id}</span>
                        </div>
                        <p className="text-[11px] text-slate-400 mt-0.5">{sig.reason || sig.regime}</p>
                      </div>
                      <span className="text-[11px] font-mono text-slate-400 whitespace-nowrap">
                        {formatTimestamp(sig.ts_utc, timezone)}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
};
