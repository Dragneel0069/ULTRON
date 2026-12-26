import React, { useCallback, useEffect, useState } from 'react';
import { Play, RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { CANDIDATE_STRATEGY_IDS, CLOSED_UNIVERSE_SYMBOLS, type ExperimentSummary } from '../types/lab';

export const OptimizationSweepsPage: React.FC = () => {
  const [experiments, setExperiments] = useState<ExperimentSummary[]>([]);
  const [strategyId, setStrategyId] = useState<string>('ts_momentum');
  const [symbol, setSymbol] = useState<string>('XAUUSD');
  const [nTrials, setNTrials] = useState<number>(6);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await labApi.getExperiments();
      setExperiments(list);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load Optuna sweeps',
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

  const handleLaunchSweep = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunning(true);
    setError(null);
    try {
      const exp = await labApi.runOptimizationSweep({
        name: `${strategyId}_${symbol}_optuna`,
        strategy_id: strategyId,
        symbol,
        timeframe: '1h',
        n_trials: nTrials,
      });
      setExperiments((prev) => [exp, ...prev]);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Optuna sweep failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setRunning(false);
    }
  };

  const latest = experiments[0] ?? null;
  const trials = latest?.trials ?? [];
  const totalTrials = latest?.total_trials ?? trials.length;
  const completedTrials =
    latest?.completed_trials ?? trials.filter((t) => t.status === 'COMPLETED').length;
  const failedTrials =
    latest?.failed_trials ?? trials.filter((t) => t.status !== 'COMPLETED').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Optimization &amp; Parameter Sweeps</h1>
          <p className="text-xs text-slate-400">
            Optuna parameter sweeps logging EVERY trial (COMPLETED, FAILED, and TIMEOUT) to prevent survivorship distortion
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      <form
        onSubmit={(e) => void handleLaunchSweep(e)}
        className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] grid grid-cols-1 sm:grid-cols-4 gap-3 text-xs"
      >
        <select
          aria-label="Sweep strategy"
          value={strategyId}
          onChange={(e) => setStrategyId(e.target.value)}
          className="bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
        >
          {CANDIDATE_STRATEGY_IDS.map((id) => (
            <option key={id} value={id}>{id}</option>
          ))}
        </select>
        <select
          aria-label="Sweep symbol"
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
          className="bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
        >
          {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <input
          type="number"
          aria-label="Number of Optuna trials"
          min={1}
          max={200}
          value={nTrials}
          onChange={(e) => setNTrials(Number(e.target.value))}
          className="bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
        />
        <button
          type="submit"
          disabled={running}
          className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded bg-violet-600 hover:bg-violet-500 text-white font-semibold"
        >
          <Play className="w-3.5 h-3.5" />
          {running ? 'Running Sweep...' : 'Launch Optuna Sweep'}
        </button>
      </form>

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void load()}
        />
      )}
      {!loading && !error && !latest && (
        <LabEmptyState title="No Sweep Trials Recorded" description="Launch a parameter sweep above." />
      )}

      {!loading && !error && latest && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
          <div className="flex flex-wrap justify-between text-xs font-mono">
            <span className="text-slate-100 font-semibold">{latest.name}</span>
            <span>
              Total: {totalTrials} · Completed:{' '}
              <strong className="text-emerald-400">{completedTrials}</strong> · Failed:{' '}
              <strong className="text-rose-400">{failedTrials}</strong>
            </span>
          </div>

          {trials.length === 0 ? (
            <LabEmptyState title="No Trials Recorded" description="No trials found for this experiment." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left font-mono">
                <thead className="text-slate-400 border-b border-[#1F2937]">
                  <tr>
                    <th className="py-2 pr-3">#</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">Objective</th>
                    <th className="py-2 pr-3">Params</th>
                    <th className="py-2">Failure Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#1F2937]">
                  {trials.map((tr) => (
                    <tr key={tr.trial_id}>
                      <td className="py-2 pr-3">{tr.trial_number}</td>
                      <td className="py-2 pr-3">
                        <span
                          className={`px-2 py-0.5 rounded text-[11px] border ${
                            tr.status === 'COMPLETED'
                              ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
                              : 'bg-rose-500/15 text-rose-300 border-rose-500/40'
                          }`}
                        >
                          {tr.status}
                        </span>
                      </td>
                      <td className="py-2 pr-3 tabular-nums">
                        {tr.objective_value !== null && tr.objective_value !== undefined
                          ? tr.objective_value.toFixed(4)
                          : '—'}
                      </td>
                      <td className="py-2 pr-3 text-slate-300">{JSON.stringify(tr.params)}</td>
                      <td className="py-2 font-sans text-rose-300">{tr.failure_reason || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
    </div>
  );
};
