import React, { useCallback, useEffect, useState } from 'react';
import { Filter, RefreshCw } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { RegimeBadge, SignalBadge } from '../components/StatusBadges';
import {
  CLOSED_UNIVERSE_SYMBOLS,
  type ArbitrationBatchResult,
  type Signal,
  type SignalStatus,
} from '../types/ultron';
import { formatPrice } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const SignalCenterPage: React.FC = () => {
  const { timezone } = useAppContext();
  const [signals, setSignals] = useState<Signal[]>([]);
  const [arbitration, setArbitration] = useState<ArbitrationBatchResult | null>(null);
  const [symbolFilter, setSymbolFilter] = useState<string>('ALL');
  const [statusFilter, setStatusFilter] = useState<SignalStatus | 'ALL'>('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadSignals = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getSignals(symbolFilter === 'ALL' ? undefined : symbolFilter);
      setSignals(res.signals);
      setArbitration(res.arbitration);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load signals',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [symbolFilter]);

  useEffect(() => {
    void loadSignals();
  }, [loadSignals]);

  const filtered = signals.filter((s) =>
    statusFilter === 'ALL' ? true : s.status === statusFilter
  );
  const outcomes = arbitration ? Object.values(arbitration.outcomes_by_symbol ?? {}) : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Signal Center &amp; Arbitration</h1>
          <p className="text-xs text-slate-400">
            Standardized signals, correlation deduplication, and explicit BLOCKED/REJECTED veto reasons
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Filter className="w-3.5 h-3.5 text-slate-400" />
          <select
            aria-label="Filter signals by symbol"
            data-testid="signal-symbol-filter"
            value={symbolFilter}
            onChange={(e) => setSymbolFilter(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            <option value="ALL">ALL SYMBOLS</option>
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter signals by status"
            data-testid="signal-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as SignalStatus | 'ALL')}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            <option value="ALL">ALL STATUSES</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="EXECUTED">EXECUTED</option>
            <option value="BLOCKED">BLOCKED</option>
            <option value="REJECTED">REJECTED</option>
            <option value="INSUFFICIENT_DATA">INSUFFICIENT_DATA</option>
            <option value="EXPIRED">EXPIRED</option>
          </select>

          <button
            type="button"
            onClick={() => void loadSignals()}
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
          onRetry={() => void loadSignals()}
        />
      )}

      {!loading && !error && (
        <>
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Signals ({filtered.length})
            </h2>
            {filtered.length === 0 ? (
              <EmptyState
                title="No Matching Signals"
                description="No signals match the active symbol and status filters."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Time</th>
                      <th className="py-2 pr-3">Symbol</th>
                      <th className="py-2 pr-3">Strategy</th>
                      <th className="py-2 pr-3">Action / Status</th>
                      <th className="py-2 pr-3">Regime</th>
                      <th className="py-2 pr-3 text-right">Entry / SL / TP</th>
                      <th className="py-2">Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937]">
                    {filtered.map((sig) => (
                      <tr key={sig.signal_id}>
                        <td className="py-2.5 pr-3 font-mono text-slate-400 whitespace-nowrap">
                          {formatTimestamp(sig.ts_utc, timezone)}
                        </td>
                        <td className="py-2.5 pr-3 font-mono font-semibold text-slate-100">
                          {sig.symbol} <span className="text-slate-500">{sig.timeframe}</span>
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-slate-300">
                          {sig.strategy_id}{' '}
                          <span className="text-slate-500">v{sig.strategy_version}</span>
                        </td>
                        <td className="py-2.5 pr-3">
                          <SignalBadge action={sig.action} status={sig.status} />
                        </td>
                        <td className="py-2.5 pr-3">
                          <RegimeBadge regime={sig.regime} />
                        </td>
                        <td className="py-2.5 pr-3 font-mono tabular-nums text-right text-slate-300 whitespace-nowrap">
                          {formatPrice(sig.entry_price, sig.symbol)} /{' '}
                          {formatPrice(sig.stop_loss, sig.symbol)} /{' '}
                          {formatPrice(sig.take_profit, sig.symbol)}
                        </td>
                        <td className="py-2.5 text-slate-300 max-w-xs">{sig.reason || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Strategy Arbitration &amp; Correlation Deduplication ({outcomes.length})
            </h2>
            {outcomes.length === 0 ? (
              <EmptyState
                title="No Arbitration Logs"
                description="No conflict resolution or correlation deduplication events recorded yet."
              />
            ) : (
              <div className="space-y-2">
                {outcomes.map((item) => (
                  <div
                    key={item.symbol}
                    className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] text-xs flex flex-wrap justify-between gap-2"
                  >
                    <div>
                      <span className="font-mono font-semibold text-slate-100">{item.symbol}</span>{' '}
                      <span className="text-slate-300">
                        — {item.resolved_signal.action} ({item.resolved_signal.status}):{' '}
                        {item.resolved_signal.reason}
                      </span>
                      {item.clusters.length > 0 && (
                        <p className="text-[11px] font-mono text-amber-300 mt-1">
                          Deduplicated clusters:{' '}
                          {item.clusters
                            .map((c) => `${c.representative_strategy_id} (${c.member_strategy_ids.join(', ')})`)
                            .join('; ')}
                        </p>
                      )}
                      {item.rejected_invalid_signal_ids.length > 0 && (
                        <p className="text-[11px] font-mono text-rose-300 mt-0.5">
                          Rejected invalid signals: {item.rejected_invalid_signal_ids.join(', ')}
                        </p>
                      )}
                    </div>
                    <span className="text-[11px] font-mono text-slate-400">
                      {arbitration?.decided_at_utc
                        ? formatTimestamp(arbitration.decided_at_utc, timezone)
                        : '—'}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
};
