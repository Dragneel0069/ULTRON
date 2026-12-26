import React, { useCallback, useEffect, useState } from 'react';
import { Play, ShieldCheck } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { CANDIDATE_STRATEGY_IDS, type SelfImprovementReport } from '../types/lab';

export const SelfImprovementPage: React.FC = () => {
  const { selectedSymbol, selectedTimeframe } = useLabContext();
  const [cycles, setCycles] = useState<SelfImprovementReport[]>([]);
  const [strategyId, setStrategyId] = useState<string>('ts_momentum');
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCycles(await labApi.getSelfImprovementCycles());
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load 6-layer self-improvement cycles',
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

  const handleRunCycle = async () => {
    setRunning(true);
    setError(null);
    try {
      const rep = await labApi.runSelfImprovementCycle(
        strategyId,
        selectedSymbol,
        selectedTimeframe
      );
      setCycles((prev) => [rep, ...prev]);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Self-improvement cycle failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Self-Improvement Engine (6-Layer Diagnostics)</h1>
          <p className="text-xs text-slate-400">
            Trade Memory → Diagnosis (N &ge; 30) → Constrained Hypothesis → Isolated Experiment → Validation → Controlled Adaptation
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            aria-label="Self-improvement strategy"
            value={strategyId}
            onChange={(e) => setStrategyId(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CANDIDATE_STRATEGY_IDS.map((id) => (
              <option key={id} value={id}>{id}</option>
            ))}
          </select>
          <button
            type="button"
            data-testid="run-self-improvement-btn"
            onClick={() => void handleRunCycle()}
            disabled={running}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded bg-violet-600 hover:bg-violet-500 text-white disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            {running ? 'Evaluating 6 Layers...' : 'Run 6-Layer Cycle'}
          </button>
        </div>
      </div>

      <div className="p-3.5 rounded-lg bg-[#111827] border border-[#1F2937] flex items-start gap-2.5 text-xs text-slate-300">
        <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
        <span>
          <strong>Hard Guardrails:</strong> Never auto-rewrites production code, never auto-promotes to{' '}
          <code>LIVE_CHAMPION</code>, never modifies risk limits or AI permissions, and can conclude{' '}
          <code>NO_IMPROVEMENT_JUSTIFIED</code>.
        </span>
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
      {!loading && !error && cycles.length === 0 && (
        <LabEmptyState title="No Self-Improvement Cycles" description="Trigger a 6-layer diagnostic cycle above." />
      )}

      {!loading && !error && cycles.length > 0 && (
        <div className="space-y-4">
          {cycles.map((c) => {
            const sampleSize = c.diagnosis?.sample_size ?? c.diagnosis_sample_size ?? 0;
            const minReq = c.diagnosis?.min_sample_required ?? 30;
            const diagStatus = c.diagnosis?.status ?? (sampleSize < minReq ? 'INSUFFICIENT_SAMPLE' : 'DIAGNOSED');
            const hypCount = Array.isArray(c.hypotheses_tested)
              ? c.hypotheses_tested.length
              : Array.isArray(c.hypothesis)
                ? c.hypothesis.length
                : c.hypothesis && Object.keys(c.hypothesis).length > 0
                  ? 1
                  : 0;
            const reasons = c.reasons ?? [];

            return (
              <article key={c.cycle_id} className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-3 text-xs">
                <div className="flex flex-wrap justify-between gap-2">
                  <div>
                    <span className="font-mono font-bold text-slate-100">{c.strategy_id}</span>{' '}
                    <span className="font-mono text-slate-400">({c.cycle_id})</span>
                  </div>
                  <span className="px-2 py-0.5 rounded font-mono bg-amber-500/15 text-amber-300 border border-amber-500/40">
                    {c.outcome}
                  </span>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono tabular-nums">
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Sample Size</span>
                    <strong>{sampleSize} / {minReq}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Diagnosis Status</span>
                    <strong>{diagStatus}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Hypotheses Tested</span>
                    <strong>{hypCount}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Recommended Ver</span>
                    <strong>{c.recommended_version_id || 'NONE'}</strong>
                  </div>
                </div>
                {reasons.length > 0 && (
                  <p className="text-slate-300">Reasons: {reasons.join(' | ')}</p>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
