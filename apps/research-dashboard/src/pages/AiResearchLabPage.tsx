import React, { useCallback, useEffect, useState } from 'react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';

export const AiResearchLabPage: React.FC = () => {
  const { selectedSymbol } = useLabContext();
  const [reports, setReports] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await labApi.getAiResearchReports(selectedSymbol);
      setReports(res.reports);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load AI research lab',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">AI Research &amp; Prompt Lab</h1>
        <p className="text-xs text-slate-400">
          ResearchHypothesisSynthesizer outputs, immutable prompt_version tags, evidence citations, and zero-Core isolation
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
      {!loading && !error && reports.length === 0 && (
        <LabEmptyState title="No AI Research Reports" description="Trigger agent analysis or self-improvement hypothesis synthesis." />
      )}

      {!loading && !error && reports.length > 0 && (
        <div className="space-y-3">
          {reports.map((rep, i) => (
            <article key={`${String(rep.run_id ?? i)}-${String(rep.agent_id ?? i)}`} className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] text-xs space-y-1.5">
              <div className="flex justify-between font-mono">
                <strong className="text-violet-300">{String(rep.agent_id ?? 'Agent')}</strong>
                <span className="text-slate-400">
                  v:{String(rep.prompt_version ?? '—')} · {String(rep.uncertainty ?? '—')}
                </span>
              </div>
              <p className="text-slate-200">{String(rep.summary ?? '')}</p>
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
