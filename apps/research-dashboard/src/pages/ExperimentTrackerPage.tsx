import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import type { ExperimentSummary } from '../types/lab';

export const ExperimentTrackerPage: React.FC = () => {
  const [experiments, setExperiments] = useState<ExperimentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setExperiments(await labApi.getExperiments());
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load experiments',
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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Experiment Tracker</h1>
          <p className="text-xs text-slate-400">
            Reproducible MLflow/local experiment artifacts, trial counts, and best parameter configurations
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

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void load()}
        />
      )}
      {!loading && !error && experiments.length === 0 && (
        <LabEmptyState title="No Experiments Logged" description="Run an optimization sweep or self-improvement cycle." />
      )}

      {!loading && !error && experiments.length > 0 && (
        <div className="space-y-3">
          {experiments.map((exp) => {
            const trials = exp.trials ?? [];
            const total = exp.total_trials ?? trials.length;
            const completed =
              exp.completed_trials ?? trials.filter((t) => t.status === 'COMPLETED').length;
            const failed =
              exp.failed_trials ?? trials.filter((t) => t.status !== 'COMPLETED').length;
            return (
              <article key={exp.experiment_id} className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] text-xs space-y-2">
                <div className="flex flex-wrap justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold text-slate-100">{exp.name}</h2>
                    <p className="font-mono text-slate-400">
                      {exp.experiment_id} · {exp.strategy_id} · metric={exp.objective_metric}
                    </p>
                  </div>
                  <span className="px-2 py-0.5 h-fit rounded font-mono bg-violet-500/15 text-violet-300 border border-violet-500/40">
                    {exp.status}
                  </span>
                </div>
                <div className="flex flex-wrap gap-4 font-mono text-slate-300">
                  <span>Trials: {completed}/{total} (failed: {failed})</span>
                  {exp.artifact_path && <span>Artifact: {exp.artifact_path}</span>}
                  {exp.mlflow_run_id && <span>MLflow Run: {exp.mlflow_run_id}</span>}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
