import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, RotateCcw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { RegistryStateBadge } from '../components/MetricCard';
import {
  REGISTRY_STATES,
  type ApprovalAuditRecord,
  type RegistryState,
  type StrategyVersionRecord,
} from '../types/lab';
import { formatTimestamp } from '../utils/timezone';

export const StrategyRegistryPage: React.FC = () => {
  const { timezone } = useLabContext();
  const [versions, setVersions] = useState<StrategyVersionRecord[]>([]);
  const [approvals, setApprovals] = useState<ApprovalAuditRecord[]>([]);
  const [stateFilter, setStateFilter] = useState<RegistryState | 'ALL'>('ALL');
  const [rationale, setRationale] = useState<string>('Evidence-gated governance review');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await labApi.getRegistryVersions();
      setVersions(res.versions);
      setApprovals(res.approvals);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load strategy registry',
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

  const handleTransition = async (versionId: string, toState: RegistryState) => {
    setNotice(null);
    setError(null);
    try {
      const updated = await labApi.transitionRegistryVersion(versionId, toState, rationale);
      setNotice(`Version ${updated.version_id} transitioned to ${updated.state}.`);
      await load();
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Registry transition rejected (check RBAC/gates)',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  const handleRollback = async (versionId: string) => {
    setNotice(null);
    setError(null);
    try {
      const updated = await labApi.rollbackRegistryVersion(versionId, rationale);
      setNotice(`Rolled back to parent version (${updated.version_id} -> ${updated.state}).`);
      await load();
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Rollback failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  const filtered = versions.filter((v) => (stateFilter === 'ALL' ? true : v.state === stateFilter));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Strategy Registry &amp; Approvals (12-State Lifecycle)</h1>
          <p className="text-xs text-slate-400">
            Immutable config SHA-256, dataset provenance, RBAC-gated approve/promote transitions, and one-click rollback
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Filter registry by state"
            value={stateFilter}
            onChange={(e) => setStateFilter(e.target.value as RegistryState | 'ALL')}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            <option value="ALL">ALL 12 STATES</option>
            {REGISTRY_STATES.map((st) => (
              <option key={st} value={st}>{st}</option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      <div className="p-3 rounded-lg bg-[#111827] border border-[#1F2937] flex flex-wrap items-center gap-3 text-xs">
        <label htmlFor="registry-rationale" className="text-slate-400">Approval / Rollback Rationale:</label>
        <input
          id="registry-rationale"
          type="text"
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          className="flex-1 min-w-[240px] bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5"
        />
      </div>

      {notice && (
        <div className="p-3 rounded bg-emerald-950/40 border border-emerald-500/40 text-xs text-emerald-200">
          {notice}
        </div>
      )}

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void load()}
        />
      )}
      {!loading && !error && filtered.length === 0 && (
        <LabEmptyState title="No Matching Registry Versions" description="No strategy versions in this lifecycle state." />
      )}

      {!loading && !error && filtered.length > 0 && (
        <div className="space-y-3">
          {filtered.map((v) => (
            <article key={v.version_id} className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-mono font-bold text-slate-100">{v.strategy_id}</span>
                  <span className="font-mono text-slate-400">v{v.version} ({v.version_id})</span>
                  <RegistryStateBadge state={v.state} />
                </div>
                <span className="font-mono text-slate-400">
                  SHA: {v.config_sha256.slice(0, 12)}… · {formatTimestamp(v.created_at_utc, timezone)}
                </span>
              </div>

              <div className="flex flex-wrap gap-2">
                {v.state === 'PENDING_APPROVAL' && (
                  <>
                    <button
                      type="button"
                      data-testid={`approve-btn-${v.version_id}`}
                      onClick={() => void handleTransition(v.version_id, 'APPROVED')}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-semibold"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Approve (OPERATOR/ADMIN)
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleTransition(v.version_id, 'REJECTED')}
                      className="px-2.5 py-1 rounded bg-rose-600/30 border border-rose-500/40 text-rose-200"
                    >
                      Reject
                    </button>
                  </>
                )}
                {v.state === 'APPROVED' && (
                  <button
                    type="button"
                    onClick={() => void handleTransition(v.version_id, 'LIVE_CHAMPION')}
                    className="px-2.5 py-1 rounded bg-violet-600 hover:bg-violet-500 text-white font-semibold"
                  >
                    Promote to LIVE_CHAMPION (ADMIN)
                  </button>
                )}
                {(v.state === 'LIVE_CHAMPION' || v.state === 'DEGRADED') && v.rollback_parent_version_id && (
                  <button
                    type="button"
                    data-testid={`rollback-btn-${v.version_id}`}
                    onClick={() => void handleRollback(v.version_id)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-amber-600/30 border border-amber-500/40 text-amber-200"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Rollback to {v.rollback_parent_version_id}
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}

      {approvals.length > 0 && (
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
          <h2 className="text-sm font-semibold text-slate-200 mb-3">Approval Audit History ({approvals.length})</h2>
          <div className="space-y-2 text-xs font-mono">
            {approvals.map((a) => (
              <div key={a.approval_id} className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937] flex flex-wrap justify-between gap-2">
                <span>
                  {a.version_id}: {a.from_state} → <strong>{a.to_state}</strong> by {a.actor} ({a.actor_role})
                </span>
                <span className="text-slate-400">{formatTimestamp(a.decided_at_utc, timezone)}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
};
