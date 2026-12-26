import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { ErrorState, LoadingState } from '../components/StateViews';
import { AdapterStatusBadge, FeedStateBadge, OperatingModeBadge } from '../components/StatusBadges';
import type { Mt5MarketWatch, ReadinessResponse, SystemHealthResponse } from '../types/ultron';
import { formatTimestamp } from '../utils/timezone';

export const SystemHealthPage: React.FC = () => {
  const { timezone, feedState, refreshHealth, localDesktop } = useAppContext();
  const [health, setHealth] = useState<SystemHealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [marketWatch, setMarketWatch] = useState<Mt5MarketWatch | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadHealth = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [res, readyRes, watch] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getReadiness().catch(() => null),
        localDesktop ? apiClient.getMt5MarketWatch().catch(() => null) : Promise.resolve(null),
      ]);
      setHealth(res);
      setReadiness(readyRes);
      setMarketWatch(watch);
      await refreshHealth();
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Health probe failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [refreshHealth, localDesktop]);

  useEffect(() => {
    void loadHealth();
  }, [loadHealth]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">System Health &amp; Provenance</h1>
          <p className="text-xs text-slate-400">
            API, Core/Lab databases, Cache/PubSub, broker adapter, MT5 bridge heartbeat, and feed freshness
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadHealth()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Probe Health
        </button>
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadHealth()}
        />
      )}

      {!loading && !error && health && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center gap-3 p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
            <OperatingModeBadge mode={health.operating_mode} />
            <FeedStateBadge state={feedState} />
            <span className="text-xs font-mono text-slate-300">
              Status: <strong className="uppercase">{health.status}</strong>
            </span>
            <span className="text-xs font-mono text-slate-400">
              Checked: {formatTimestamp(health.ts_utc, timezone)}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4 text-xs">
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2">
              <span className="text-slate-400 block">FastAPI Core Gateway</span>
              <AdapterStatusBadge status={health.status === 'ok' ? 'ONLINE' : 'OFFLINE'} />
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2">
              <span className="text-slate-400 block">Core Database</span>
              <AdapterStatusBadge status={readiness?.core_db ? 'ONLINE' : 'OFFLINE'} />
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2">
              <span className="text-slate-400 block">Lab Database</span>
              <AdapterStatusBadge status={readiness?.lab_db ? 'ONLINE' : 'OFFLINE'} />
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2">
              <span className="text-slate-400 block">Cache ({health.cache_backend})</span>
              <AdapterStatusBadge status="ONLINE" />
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2">
              <span className="text-slate-400 block">Broker ({health.broker.adapter_id})</span>
              <AdapterStatusBadge status={health.broker.status} />
            </div>
          </div>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Market Data &amp; External Adapters
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              {localDesktop && (
                <div className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] flex items-center justify-between gap-2">
                  <div>
                    <div className="font-mono font-semibold text-slate-100">MT5 demo chart connection</div>
                    <div className="text-[11px] text-slate-400">
                      {marketWatch ? `${marketWatch.symbols.length} visible supported instruments · Read-only charts` : 'Terminal unavailable'}
                    </div>
                  </div>
                  <AdapterStatusBadge status={marketWatch ? 'ONLINE' : 'OFFLINE'} />
                </div>
              )}
              {(health.data_adapters ?? []).map((adapter) => (
                <div
                  key={adapter.adapter_id}
                  className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] flex items-center justify-between gap-2"
                >
                  <div>
                    <div className="font-mono font-semibold text-slate-100">{adapter.adapter_id}</div>
                    <div className="text-[11px] text-slate-400">
                      {adapter.reason || (adapter.supports_live ? 'Live capable' : 'Local / historical')}
                    </div>
                  </div>
                  <AdapterStatusBadge status={adapter.status} />
                </div>
              ))}
            </div>
            <p className="text-[11px] font-mono text-slate-400 mt-4">
              Broker Last Heartbeat:{' '}
              {health.broker.last_heartbeat_utc
                ? formatTimestamp(health.broker.last_heartbeat_utc, timezone)
                : 'Not attached / OFFLINE'}{' '}
              · Approved Live Champions: {health.approved_manifests.approved_count} (
              {health.approved_manifests.has_live_champion ? 'READY' : 'NONE'})
            </p>
          </section>
        </div>
      )}
    </div>
  );
};
