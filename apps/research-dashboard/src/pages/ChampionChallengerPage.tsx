import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { RegistryStateBadge } from '../components/MetricCard';
import type { ShadowEvaluationDTO, StrategyVersionRecord } from '../types/lab';

export const ChampionChallengerPage: React.FC = () => {
  const [versions, setVersions] = useState<StrategyVersionRecord[]>([]);
  const [evaluations, setEvaluations] = useState<ShadowEvaluationDTO[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [reg, evals] = await Promise.all([
        labApi.getRegistryVersions(),
        labApi.getShadowEvaluations(),
      ]);
      setVersions(reg.versions);
      setEvaluations(evals);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load champion-challenger comparison',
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

  const champions = versions.filter((v) => v.state === 'LIVE_CHAMPION' || v.state === 'APPROVED');
  const challengers = versions.filter(
    (v) => v.state === 'SHADOW_ACTIVE' || v.state === 'PENDING_APPROVAL' || v.state === 'VALIDATED'
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Champion–Challenger Comparison</h1>
        <p className="text-xs text-slate-400">
          Side-by-side comparison of active Champions vs Shadow/Validated Challengers before RBAC promotion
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
      {!loading && !error && champions.length === 0 && challengers.length === 0 && (
        <LabEmptyState
          title="No Champion or Challenger Versions"
          description="Baseline starts with zero pre-approved champions; validate candidates in Backtest Studio first."
        />
      )}

      {!loading && !error && (champions.length > 0 || challengers.length > 0) && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
            <h2 className="text-sm font-semibold text-emerald-300">Champions / Approved ({champions.length})</h2>
            {champions.length === 0 ? (
              <p className="text-xs text-slate-400">No LIVE_CHAMPION or APPROVED versions yet.</p>
            ) : (
              champions.map((c) => (
                <div key={c.version_id} className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] text-xs font-mono">
                  <div className="flex justify-between">
                    <strong>{c.strategy_id} v{c.version}</strong>
                    <RegistryStateBadge state={c.state} />
                  </div>
                  <div className="text-slate-400 mt-1">{JSON.stringify(c.validation_metrics)}</div>
                </div>
              ))
            )}
          </section>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
            <h2 className="text-sm font-semibold text-violet-300">Challengers ({challengers.length})</h2>
            {challengers.length === 0 ? (
              <p className="text-xs text-slate-400">No challengers currently in shadow or approval queue.</p>
            ) : (
              challengers.map((c) => {
                const ev = evaluations.find((e) => e.version_id === c.version_id);
                return (
                  <div key={c.version_id} className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] text-xs font-mono">
                    <div className="flex justify-between">
                      <strong>{c.strategy_id} v{c.version}</strong>
                      <RegistryStateBadge state={c.state} />
                    </div>
                    {ev && (
                      <div className="text-amber-300 mt-1">
                        Shadow: trades={ev.trades_count}, pnl={ev.net_pnl_acct.toFixed(2)}, rec={ev.recommendation}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </section>
        </div>
      )}
    </div>
  );
};
