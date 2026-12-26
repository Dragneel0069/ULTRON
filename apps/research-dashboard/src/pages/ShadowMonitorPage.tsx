import React, { useCallback, useEffect, useState } from 'react';
import { Play, RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import {
  CANDIDATE_STRATEGY_IDS,
  type ShadowEvaluationDTO,
  type ShadowPositionDTO,
  type StrategyVersionRecord,
} from '../types/lab';
import { formatCurrency, formatPct, formatPrice } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const ShadowMonitorPage: React.FC = () => {
  const { timezone, selectedSymbol, selectedTimeframe } = useLabContext();
  const [positions, setPositions] = useState<ShadowPositionDTO[]>([]);
  const [evaluations, setEvaluations] = useState<ShadowEvaluationDTO[]>([]);
  const [versions, setVersions] = useState<StrategyVersionRecord[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string>('');
  const [selectedStrategyId, setSelectedStrategyId] = useState<string>('ts_momentum');
  const [loading, setLoading] = useState(true);
  const [stepping, setStepping] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [pos, ev, reg] = await Promise.all([
        labApi.getShadowPositions(),
        labApi.getShadowEvaluations(),
        labApi.getRegistryVersions().catch(() => ({ versions: [] as StrategyVersionRecord[], approvals: [] })),
      ]);
      setPositions(pos);
      setEvaluations(ev);
      setVersions(reg.versions);
      if (reg.versions.length > 0 && !selectedVersionId) {
        setSelectedVersionId(reg.versions[0].version_id);
        setSelectedStrategyId(reg.versions[0].strategy_id);
      }
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load shadow trading monitor',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedVersionId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleStep = async () => {
    const versionId = selectedVersionId.trim();
    if (!versionId) {
      setError({
        message: 'A registered version_id is required to step shadow evaluation.',
        isOffline: false,
        isAuthError: false,
      });
      return;
    }
    setStepping(true);
    setError(null);
    try {
      await labApi.stepShadowEvaluation({
        strategy_id: selectedStrategyId,
        version_id: versionId,
        symbols: [selectedSymbol, 'EURUSD'],
        timeframe: selectedTimeframe,
      });
      await load();
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Shadow step failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setStepping(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Shadow Trading Monitor</h1>
          <p className="text-xs text-slate-400">
            Zero-capital shadow positions and challenger evaluation recommendations (/api/v1/shadow*)
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Shadow strategy"
            value={selectedStrategyId}
            onChange={(e) => setSelectedStrategyId(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CANDIDATE_STRATEGY_IDS.map((sid) => (
              <option key={sid} value={sid}>{sid}</option>
            ))}
          </select>
          {versions.length > 0 ? (
            <select
              aria-label="Shadow version"
              value={selectedVersionId}
              onChange={(e) => {
                const vid = e.target.value;
                setSelectedVersionId(vid);
                const found = versions.find((v) => v.version_id === vid);
                if (found) setSelectedStrategyId(found.strategy_id);
              }}
              className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
            >
              {versions.map((v) => (
                <option key={v.version_id} value={v.version_id}>
                  {v.strategy_id} v{v.version} ({v.version_id.slice(0, 8)})
                </option>
              ))}
            </select>
          ) : (
            <input
              type="text"
              aria-label="Shadow version ID"
              placeholder="version_id..."
              value={selectedVersionId}
              onChange={(e) => setSelectedVersionId(e.target.value)}
              className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono w-40"
            />
          )}
          <button
            type="button"
            data-testid="step-shadow-btn"
            onClick={() => void handleStep()}
            disabled={stepping || !selectedVersionId.trim()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded bg-violet-600 hover:bg-violet-500 text-white disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            {stepping ? 'Stepping...' : 'Step Shadow Eval'}
          </button>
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

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void load()}
        />
      )}

      {!loading && !error && (
        <div className="space-y-6">
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Shadow Evaluations ({evaluations.length})
            </h2>
            {evaluations.length === 0 ? (
              <LabEmptyState title="No Shadow Evaluations" description="Step shadow monitor to evaluate active challengers." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left font-mono tabular-nums">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Version</th>
                      <th className="py-2 pr-3 text-right">Trades</th>
                      <th className="py-2 pr-3 text-right">Net PnL</th>
                      <th className="py-2 pr-3 text-right">Sharpe</th>
                      <th className="py-2 pr-3 text-right">Max DD</th>
                      <th className="py-2 pr-3">Recommendation</th>
                      <th className="py-2">Evaluated</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937]">
                    {evaluations.map((ev) => (
                      <tr key={ev.evaluation_id}>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{ev.version_id}</td>
                        <td className="py-2 pr-3 text-right">{ev.trades_count}</td>
                        <td className={`py-2 pr-3 text-right ${ev.net_pnl_acct >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {formatCurrency(ev.net_pnl_acct, 'USD', true)}
                        </td>
                        <td className="py-2 pr-3 text-right">{ev.sharpe_ratio !== null ? ev.sharpe_ratio.toFixed(2) : '—'}</td>
                        <td className="py-2 pr-3 text-right">{formatPct(ev.max_drawdown_pct)}</td>
                        <td className="py-2 pr-3 text-amber-300">{ev.recommendation}</td>
                        <td className="py-2 text-slate-400">{formatTimestamp(ev.evaluated_at_utc, timezone)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Shadow Positions ({positions.length})
            </h2>
            {positions.length === 0 ? (
              <LabEmptyState title="No Shadow Positions" description="No simulated shadow trades recorded yet." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left font-mono tabular-nums">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Strategy</th>
                      <th className="py-2 pr-3">Symbol</th>
                      <th className="py-2 pr-3">Side</th>
                      <th className="py-2 pr-3 text-right">Entry</th>
                      <th className="py-2 pr-3 text-right">PnL</th>
                      <th className="py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937]">
                    {positions.map((p) => (
                      <tr key={p.shadow_position_id}>
                        <td className="py-2 pr-3">{p.strategy_id}</td>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{p.symbol}</td>
                        <td className={`py-2 pr-3 ${p.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>{p.side}</td>
                        <td className="py-2 pr-3 text-right">{formatPrice(p.entry_price, p.symbol)}</td>
                        <td className={`py-2 pr-3 text-right ${p.pnl_acct >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {formatCurrency(p.pnl_acct, 'USD', true)}
                        </td>
                        <td className="py-2">{p.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
};
