import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import type { StrategyCandidateMeta } from '../types/lab';

export const StrategyLibraryPage: React.FC = () => {
  const [strategies, setStrategies] = useState<StrategyCandidateMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await labApi.getStrategies();
      setStrategies(list);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load strategy library',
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
          <h1 className="text-xl font-bold text-slate-100">Strategy Library (10 Candidate Families)</h1>
          <p className="text-xs text-slate-400">
            Independently researched FX &amp; Gold strategies (strictly RESEARCH_ONLY until evidence-gated promotion)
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
      {!loading && !error && strategies.length === 0 && (
        <LabEmptyState title="No Strategy Plugins Loaded" description="Backend strategy registry returned 0 candidates." />
      )}

      {!loading && !error && strategies.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {strategies.map((st) => (
            <article key={st.strategy_id} className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">{st.strategy_id}</h2>
                  <p className="text-[11px] font-mono text-slate-400">
                    v{st.version} · {st.hypothesis_type}
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  {st.hypothesis_type === 'HYPOTHESIS_TESTABLE' && (
                    <span className="px-2 py-0.5 text-[10px] font-mono rounded bg-amber-500/15 text-amber-300 border border-amber-500/40">
                      HYPOTHESIS_TESTABLE
                    </span>
                  )}
                  <span className="px-2 py-0.5 text-[10px] font-mono rounded bg-violet-500/15 text-violet-300 border border-violet-500/40">
                    {st.research_only ? 'RESEARCH_ONLY' : 'APPROVED'}
                  </span>
                </div>
              </div>
              <div className="flex flex-wrap gap-2 text-[11px] font-mono text-slate-300">
                <span>Manifest: {st.approved_manifest_present ? 'APPROVED' : 'NONE'}</span>
                <span>· Paper: {st.paper_enabled ? 'ON' : 'OFF'}</span>
                <span>· Shadow: {st.shadow_enabled ? 'ON' : 'OFF'}</span>
              </div>
              <div className="text-[11px] font-mono text-slate-400">
                Required data: {(st.required_data ?? []).join(', ') || 'OHLCV bars'}
              </div>
              <div className="text-[11px] font-mono text-slate-400 truncate">
                Default params: {JSON.stringify(st.default_params ?? {})}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
