import React, { useCallback, useEffect, useState } from 'react';
import { Power, RefreshCw, ShieldAlert } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import type { RiskDecision, RiskStatusSnapshot } from '../types/ultron';
import { formatPct } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const RiskCenterPage: React.FC = () => {
  const { timezone, setKillSwitchActive, refreshHealth } = useAppContext();
  const [risk, setRisk] = useState<RiskStatusSnapshot | null>(null);
  const [decisions, setDecisions] = useState<RiskDecision[]>([]);
  const [reasonInput, setReasonInput] = useState<string>('Operator risk control action');
  const [loading, setLoading] = useState(true);
  const [toggling, setToggling] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadRisk = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [statusRes, decRes] = await Promise.all([
        apiClient.getRiskStatus(),
        apiClient.getRiskDecisions(30),
      ]);
      setRisk(statusRes);
      setDecisions(decRes);
      setKillSwitchActive(statusRes.kill_switch.active);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load risk status',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [setKillSwitchActive]);

  useEffect(() => {
    void loadRisk();
  }, [loadRisk]);

  const handleToggleKillSwitch = async (nextActive: boolean) => {
    setToggling(true);
    setError(null);
    try {
      const res = await apiClient.setKillSwitch(
        nextActive,
        reasonInput.trim() || (nextActive ? 'Emergency halt' : 'Operator reset'),
        false
      );
      setKillSwitchActive(res.kill_switch.active);
      await Promise.all([loadRisk(), refreshHealth()]);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Kill switch update failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setToggling(false);
    }
  };

  const clusterRiskPct = risk?.exposure.cluster_risk_pct?.USD_XAU_CLUSTER ?? 0;
  const maxClusterPct = risk?.config.portfolio_limits.max_correlated_cluster_risk_pct ?? 1.5;
  const currencyExposure = risk?.exposure.currency_risk_pct ?? {};

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Risk Center</h1>
          <p className="text-xs text-slate-400">
            Independent deterministic RiskEngine limits, currency &amp; USD+XAU cluster exposure, and persistent emergency Kill Switch
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadRisk()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadRisk()}
        />
      )}

      {!loading && !error && risk && (
        <>
          {/* Persistent Kill Switch Panel */}
          <section
            className={`p-5 rounded-lg border ${
              risk.kill_switch.active
                ? 'bg-red-950/35 border-red-500/60'
                : 'bg-[#111827] border-[#1F2937]'
            }`}
          >
            <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
              <div className="flex items-start gap-3">
                <ShieldAlert
                  className={`w-6 h-6 shrink-0 mt-0.5 ${
                    risk.kill_switch.active ? 'text-red-400' : 'text-emerald-400'
                  }`}
                />
                <div>
                  <h2 className="text-sm font-bold text-slate-100">
                    Persistent Emergency Kill Switch:{' '}
                    <span
                      data-testid="kill-switch-status"
                      className={risk.kill_switch.active ? 'text-red-400' : 'text-emerald-400'}
                    >
                      {risk.kill_switch.active ? 'ACTIVE (TRADING SUSPENDED)' : 'ARMED / STANDBY'}
                    </span>
                  </h2>
                  <p className="text-xs text-slate-400 mt-1">
                    Last updated by <strong className="text-slate-200">{risk.kill_switch.triggered_by || 'system'}</strong> at{' '}
                    {formatTimestamp(risk.kill_switch.updated_at_utc, timezone)} — Reason:{' '}
                    <span className="font-mono text-slate-300">{risk.kill_switch.reason || '—'}</span>
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  aria-label="Kill switch audit reason"
                  value={reasonInput}
                  onChange={(e) => setReasonInput(e.target.value)}
                  placeholder="Audit reason..."
                  className="bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 text-xs text-slate-200 w-56"
                />
                {risk.kill_switch.active ? (
                  <button
                    type="button"
                    data-testid="kill-switch-reset-btn"
                    onClick={() => void handleToggleKillSwitch(false)}
                    disabled={toggling}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded bg-emerald-600 hover:bg-emerald-500 text-white disabled:opacity-50"
                  >
                    <Power className="w-3.5 h-3.5" />
                    Reset Kill Switch
                  </button>
                ) : (
                  <button
                    type="button"
                    data-testid="kill-switch-activate-btn"
                    onClick={() => void handleToggleKillSwitch(true)}
                    disabled={toggling}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded bg-red-600 hover:bg-red-500 text-white disabled:opacity-50"
                  >
                    <Power className="w-3.5 h-3.5" />
                    Trigger Kill Switch
                  </button>
                )}
              </div>
            </div>
          </section>

          {/* Limits & Exposure */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
              <h2 className="text-sm font-semibold text-slate-200">
                Currency &amp; Joint USD+XAU Cluster Exposure
              </h2>
              <div className="p-3 rounded bg-[#0B0F17] border border-[#1F2937]">
                <div className="flex justify-between text-xs font-mono mb-1.5">
                  <span className="text-amber-300 font-semibold">Joint USD + XAU Correlated Cluster</span>
                  <span className="tabular-nums text-slate-100">
                    {formatPct(clusterRiskPct)} / {formatPct(maxClusterPct)}
                  </span>
                </div>
                <div className="h-2 rounded bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-amber-400"
                    style={{
                      width: `${Math.min(100, (clusterRiskPct / Math.max(0.01, maxClusterPct)) * 100)}%`,
                    }}
                  />
                </div>
              </div>

              <div className="space-y-2">
                {Object.entries(currencyExposure).length === 0 ? (
                  <p className="text-xs text-slate-400">No active currency exposure.</p>
                ) : (
                  Object.entries(currencyExposure).map(([ccy, pct]) => (
                    <div key={ccy} className="space-y-1">
                      <div className="flex justify-between text-xs font-mono">
                        <span className="text-slate-300">{ccy}</span>
                        <span className="tabular-nums text-slate-200">
                          {formatPct(pct)} / {formatPct(risk.config.portfolio_limits.max_currency_exposure_pct)}
                        </span>
                      </div>
                      <div className="h-1.5 rounded bg-[#0B0F17] overflow-hidden">
                        <div
                          className="h-full bg-blue-500"
                          style={{
                            width: `${Math.min(
                              100,
                              (pct / Math.max(0.01, risk.config.portfolio_limits.max_currency_exposure_pct)) * 100
                            )}%`,
                          }}
                        />
                      </div>
                    </div>
                  ))
                )}
              </div>
            </section>

            <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
              <h2 className="text-sm font-semibold text-slate-200 mb-3">
                Fail-Closed Limits ({risk.config.profile_name})
              </h2>
              <dl className="grid grid-cols-2 gap-3 text-xs font-mono tabular-nums">
                <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <dt className="text-slate-400">Max Risk / Trade</dt>
                  <dd className="text-slate-100 font-semibold mt-0.5">
                    {formatPct(risk.config.trade_limits.max_risk_per_trade_pct)}
                  </dd>
                </div>
                <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <dt className="text-slate-400">Open Risk / Max</dt>
                  <dd className="text-slate-100 font-semibold mt-0.5">
                    {formatPct(risk.exposure.total_open_risk_pct)} /{' '}
                    {formatPct(risk.config.portfolio_limits.max_aggregate_open_risk_pct)}
                  </dd>
                </div>
                <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <dt className="text-slate-400">Daily / Weekly Loss Limit</dt>
                  <dd className="text-slate-100 font-semibold mt-0.5">
                    {formatPct(risk.config.portfolio_limits.daily_loss_limit_pct)} /{' '}
                    {formatPct(risk.config.portfolio_limits.weekly_loss_limit_pct)}
                  </dd>
                </div>
                <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                  <dt className="text-slate-400">Drawdown / Halt</dt>
                  <dd className="text-rose-300 font-semibold mt-0.5">
                    {formatPct(risk.drawdown.drawdown_pct)} /{' '}
                    {formatPct(risk.config.portfolio_limits.max_drawdown_halt_pct)}
                  </dd>
                </div>
              </dl>
            </section>
          </div>

          {/* Risk Decisions Audit Log */}
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Recent Risk Veto &amp; Sizing Decisions ({decisions.length})
            </h2>
            {decisions.length === 0 ? (
              <EmptyState title="No Risk Decisions" description="No risk evaluations recorded yet." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Time</th>
                      <th className="py-2 pr-3">Client Order ID</th>
                      <th className="py-2 pr-3">Symbol</th>
                      <th className="py-2 pr-3">Decision</th>
                      <th className="py-2 pr-3 text-right">Lots</th>
                      <th className="py-2 pr-3 text-right">Risk %</th>
                      <th className="py-2">Veto Reasons / Checks</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937] font-mono tabular-nums">
                    {decisions.map((d) => (
                      <tr key={d.decision_id}>
                        <td className="py-2 pr-3 text-slate-400">{formatTimestamp(d.decided_at_utc, timezone)}</td>
                        <td className="py-2 pr-3 text-slate-300">{d.client_order_id}</td>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{d.symbol}</td>
                        <td className="py-2 pr-3">
                          <span
                            className={`px-2 py-0.5 rounded text-[11px] border ${
                              d.approved
                                ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
                                : 'bg-rose-500/15 text-rose-300 border-rose-500/40'
                            }`}
                          >
                            {d.approved ? 'APPROVED' : 'VETOED'}
                          </span>
                        </td>
                        <td className="py-2 pr-3 text-right">{d.approved_lots.toFixed(2)}</td>
                        <td className="py-2 pr-3 text-right">{formatPct(d.estimated_risk_pct)}</td>
                        <td className="py-2 font-sans text-slate-300">
                          {d.veto_reasons.length > 0 ? d.veto_reasons.join('; ') : d.checks_passed.join(', ')}
                        </td>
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
