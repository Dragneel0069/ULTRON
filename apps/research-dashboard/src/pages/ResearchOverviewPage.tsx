import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { RegistryStateBadge } from '../components/MetricCard';
import type {
  BacktestResult,
  ExperimentSummary,
  HoldoutSlice,
  StrategyVersionRecord,
} from '../types/lab';
import { formatTimestamp } from '../utils/timezone';

export const ResearchOverviewPage: React.FC = () => {
  const { timezone } = useLabContext();
  const [backtests, setBacktests] = useState<BacktestResult[]>([]);
  const [experiments, setExperiments] = useState<ExperimentSummary[]>([]);
  const [versions, setVersions] = useState<StrategyVersionRecord[]>([]);
  const [holdouts, setHoldouts] = useState<HoldoutSlice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [bt, exp, reg, hl] = await Promise.all([
        labApi.getBacktests(),
        labApi.getExperiments(),
        labApi.getRegistryVersions(),
        labApi.getHoldoutLocks().catch(() => [] as HoldoutSlice[]),
      ]);
      setBacktests(bt);
      setExperiments(exp);
      setVersions(reg.versions);
      setHoldouts(hl);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load Lab overview',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">ULTRON Lab — Research Overview</h1>
          <p className="text-xs text-slate-400">
            Isolated quantitative research, statistical validation, 6-layer self-improvement, and Champion–Challenger governance
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadOverview()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadOverview()}
        />
      )}

      {!loading && !error && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-[11px] uppercase text-slate-400">Backtest Runs</span>
              <p className="text-2xl font-mono font-bold tabular-nums text-slate-100 mt-1">
                {backtests.length}
              </p>
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-[11px] uppercase text-slate-400">Experiments Tracked</span>
              <p className="text-2xl font-mono font-bold tabular-nums text-violet-300 mt-1">
                {experiments.length}
              </p>
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-[11px] uppercase text-slate-400">Registry Versions</span>
              <p className="text-2xl font-mono font-bold tabular-nums text-slate-100 mt-1">
                {versions.length}
              </p>
            </div>
            <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937]">
              <span className="text-[11px] uppercase text-slate-400">Locked Final Holdouts</span>
              <p className="text-2xl font-mono font-bold tabular-nums text-amber-300 mt-1">
                {holdouts.filter((h) => h.locked).length}
              </p>
            </div>
          </div>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Strategy Registry Snapshot
            </h2>
            {versions.length === 0 ? (
              <LabEmptyState
                title="No Strategy Versions Registered"
                description="Candidate strategies start in RESEARCH_ONLY with zero pre-approved live champions."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Strategy</th>
                      <th className="py-2 pr-3">Version</th>
                      <th className="py-2 pr-3">State</th>
                      <th className="py-2 pr-3">Config SHA-256</th>
                      <th className="py-2">Created</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937] font-mono">
                    {versions.slice(0, 8).map((v) => (
                      <tr key={v.version_id}>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{v.strategy_id}</td>
                        <td className="py-2 pr-3">{v.version}</td>
                        <td className="py-2 pr-3">
                          <RegistryStateBadge state={v.state} />
                        </td>
                        <td className="py-2 pr-3 text-slate-400">{v.config_sha256.slice(0, 12)}…</td>
                        <td className="py-2 text-slate-400">{formatTimestamp(v.created_at_utc, timezone)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
};
