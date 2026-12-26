import React, { useCallback, useEffect, useState } from 'react';
import { Bot, Play, ShieldCheck } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { UncertaintyBadge } from '../components/StatusBadges';
import {
  ALL_17_AGENTS,
  CLOSED_UNIVERSE_SYMBOLS,
  type AgentReport,
  type LLMGatewayStatus,
} from '../types/ultron';
import { formatTimestamp } from '../utils/timezone';

export const AiAnalysisPage: React.FC = () => {
  const { timezone, selectedSymbol, setSelectedSymbol, selectedTimeframe } = useAppContext();
  const [reports, setReports] = useState<AgentReport[]>([]);
  const [gateway, setGateway] = useState<LLMGatewayStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.getAgentReports(selectedSymbol);
      setReports(data.reports);
      setGateway(data.gateway);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load AI agent reports',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedSymbol]);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  const handleRunAnalysis = async () => {
    setRunning(true);
    setError(null);
    try {
      const res = await apiClient.runAgentAnalysis(selectedSymbol, selectedTimeframe);
      setReports(res.reports);
      if (res.gateway) {
        setGateway(res.gateway);
      }
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to run 17-agent workflow',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setRunning(false);
    }
  };

  const reportByAgent = new Map(reports.map((r) => [r.agent_id, r]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">AI Analysis (17 Logical Agents)</h1>
          <p className="text-xs text-slate-400">
            Advisory multi-agent synthesis with EvidenceStore citations, uncertainty flags, and zero risk/order authority
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="AI analysis symbol"
            value={selectedSymbol}
            onChange={(e) => setSelectedSymbol(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>

          <button
            type="button"
            data-testid="run-ai-analysis-btn"
            onClick={() => void handleRunAnalysis()}
            disabled={running}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            {running ? 'Running 17 Agents...' : 'Run 17-Agent Analysis'}
          </button>
        </div>
      </div>

      {/* Advisory Isolation Notice & LLM Gateway Status */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 p-3.5 rounded-lg bg-[#111827] border border-[#1F2937] flex items-start gap-3 text-xs">
          <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
          <div className="text-slate-300">
            <strong className="text-slate-100">Deterministic Risk Isolation:</strong> AI agents operate
            with untrusted-input sanitization and never translate uncalibrated confidence into lot sizes or
            bypass the independent <code className="text-emerald-300">RiskEngine</code>.
          </div>
        </div>

        {gateway && (
          <div className="p-3.5 rounded-lg bg-[#111827] border border-[#1F2937] text-xs font-mono tabular-nums space-y-1">
            <div className="flex justify-between">
              <span className="text-slate-400">LLM Gateway:</span>
              <span className="text-slate-100">
                {gateway.provider_mode} ({gateway.circuit_breaker})
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Daily Tokens:</span>
              <span className="text-slate-200">
                {gateway.budget?.daily_tokens_used ?? 0} / {gateway.budget?.max_daily_tokens ?? 0}
              </span>
            </div>
          </div>
        )}
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadReports()}
        />
      )}

      {!loading && !error && reports.length === 0 && (
        <EmptyState
          title="No AI Reports Yet"
          description="Run the 17-agent workflow to generate cited analytical reports for the selected symbol."
        />
      )}

      {!loading && !error && (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
          {ALL_17_AGENTS.map((agentId, idx) => {
            const report = reportByAgent.get(agentId);
            return (
              <article
                key={agentId}
                data-testid={`agent-card-${agentId}`}
                className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] flex flex-col justify-between gap-3"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Bot className="w-4 h-4 text-blue-400 shrink-0" />
                      <h2 className="text-xs font-semibold text-slate-100">
                        {idx + 1}. {agentId}
                      </h2>
                    </div>
                    {report && <UncertaintyBadge level={report.uncertainty} />}
                  </div>

                  {report ? (
                    <p className="text-xs text-slate-300 mt-2.5 leading-relaxed">{report.summary}</p>
                  ) : (
                    <p className="text-xs text-slate-500 mt-2.5 italic">
                      Awaiting execution for {selectedSymbol}.
                    </p>
                  )}
                </div>

                {report && (
                  <div className="pt-2.5 border-t border-[#1F2937] text-[11px] font-mono text-slate-400 space-y-1">
                    <div className="flex flex-wrap gap-1">
                      {report.evidence_ids.map((eid) => (
                        <span
                          key={eid}
                          className="px-1.5 py-0.5 rounded bg-blue-500/10 text-blue-300 border border-blue-500/30"
                        >
                          [{eid}]
                        </span>
                      ))}
                    </div>
                    <div className="flex justify-between">
                      <span>v:{report.prompt_version}</span>
                      <span>{formatTimestamp(report.created_at_utc, timezone, false)}</span>
                    </div>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};
