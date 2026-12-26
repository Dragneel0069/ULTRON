import React from 'react';
import type { MetricValue } from '../types/lab';
import { formatMetricValue } from '../utils/format';

export const MetricCard: React.FC<{
  label: string;
  metric: MetricValue;
  digits?: number;
  suffix?: string;
}> = ({ label, metric, digits = 2, suffix = '' }) => {
  const isOk = metric.status === 'OK' && metric.value !== null;
  const valClass = !isOk
    ? 'text-amber-300 text-sm'
    : (metric.value ?? 0) >= 0
      ? 'text-emerald-400 text-lg'
      : 'text-rose-400 text-lg';

  return (
    <div className="p-3.5 rounded-lg bg-[#111827] border border-[#1F2937]">
      <span className="text-[11px] uppercase tracking-wider text-slate-400 block">{label}</span>
      <strong className={`font-mono tabular-nums mt-1 block ${valClass}`}>
        {formatMetricValue(metric, digits, suffix)}
      </strong>
      {!isOk && metric.reason && (
        <span className="text-[10px] text-slate-400 mt-0.5 block">{metric.reason}</span>
      )}
    </div>
  );
};

export const RegistryStateBadge: React.FC<{ state: string }> = ({ state }) => {
  const cls =
    state === 'LIVE_CHAMPION'
      ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
      : state === 'APPROVED' || state === 'VALIDATED'
        ? 'bg-blue-500/15 text-blue-300 border-blue-500/40'
        : state === 'PENDING_APPROVAL' || state === 'SHADOW_ACTIVE'
          ? 'bg-amber-500/15 text-amber-300 border-amber-500/40'
          : state === 'DEGRADED' || state === 'REJECTED' || state === 'DEPRECATED'
            ? 'bg-rose-500/15 text-rose-300 border-rose-500/40'
            : 'bg-slate-700/40 text-slate-300 border-slate-600';

  return (
    <span className={`inline-flex px-2 py-0.5 text-[11px] font-mono font-semibold rounded border ${cls}`}>
      {state}
    </span>
  );
};
