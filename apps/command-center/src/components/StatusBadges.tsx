import React from 'react';
import type {
  AdapterStatus,
  DataFeedState,
  MarketRegime,
  OperatingMode,
  OrderStatus,
  SignalAction,
  SignalStatus,
  UncertaintyLevel,
} from '../types/ultron';

const FEED_STYLES: Record<DataFeedState, string> = {
  LIVE: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40',
  DELAYED: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  REPLAY: 'bg-sky-500/15 text-sky-300 border-sky-500/40',
  PAPER: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/40',
  FIXTURE: 'bg-slate-500/20 text-slate-300 border-slate-500/40',
  OFFLINE: 'bg-rose-500/15 text-rose-400 border-rose-500/40',
};

export const FeedStateBadge: React.FC<{ state: DataFeedState }> = ({ state }) => (
  <span
    data-testid="feed-state-badge"
    className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-[11px] font-mono font-semibold uppercase tracking-wider rounded border ${FEED_STYLES[state]}`}
  >
    <span
      className={`w-1.5 h-1.5 rounded-full ${
        state === 'LIVE'
          ? 'bg-emerald-400 animate-pulse'
          : state === 'OFFLINE'
            ? 'bg-rose-400'
            : 'bg-current'
      }`}
    />
    {state}
  </span>
);

export const OperatingModeBadge: React.FC<{ mode: OperatingMode }> = ({ mode }) => {
  const isLive = mode === 'LIVE_AUTOMATIC';
  const isSemi = mode === 'SEMI_AUTOMATIC';
  const cls = isLive
    ? 'bg-rose-500/20 text-rose-300 border-rose-500/50'
    : isSemi
      ? 'bg-amber-500/20 text-amber-300 border-amber-500/40'
      : 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35';

  return (
    <span
      data-testid="operating-mode-badge"
      className={`inline-flex items-center px-2.5 py-0.5 text-[11px] font-mono font-semibold uppercase tracking-wider rounded border ${cls}`}
    >
      MODE: {mode}
    </span>
  );
};

export const AdapterStatusBadge: React.FC<{ status: AdapterStatus }> = ({ status }) => {
  const cls =
    status === 'ONLINE'
      ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/35'
      : status === 'BLOCKED'
        ? 'bg-amber-500/15 text-amber-300 border-amber-500/35'
        : 'bg-rose-500/15 text-rose-400 border-rose-500/35';
  return (
    <span className={`inline-flex px-2 py-0.5 text-[11px] font-mono font-medium rounded border ${cls}`}>
      {status}
    </span>
  );
};

export const SignalBadge: React.FC<{ action: SignalAction; status?: SignalStatus }> = ({
  action,
  status,
}) => {
  const cls =
    action === 'BUY'
      ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
      : action === 'SELL'
        ? 'bg-rose-500/15 text-rose-400 border-rose-500/40'
        : action === 'REJECTED' || status === 'BLOCKED'
          ? 'bg-red-500/15 text-red-400 border-red-500/40'
          : 'bg-slate-700/40 text-slate-300 border-slate-600';
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-mono font-semibold rounded border ${cls}`}>
      {action}
      {status && status !== 'ACTIVE' ? ` · ${status}` : ''}
    </span>
  );
};

export const OrderStatusBadge: React.FC<{ status: OrderStatus }> = ({ status }) => {
  const isDanger =
    status === 'RISK_REJECTED' ||
    status === 'BROKER_REJECTED' ||
    status === 'RECONCILIATION_REQUIRED' ||
    status === 'UNKNOWN_OUTCOME';
  const isOk = status === 'FILLED';
  const isWarn =
    status === 'PARTIALLY_FILLED' ||
    status === 'PERSISTED_INTENT' ||
    status === 'SUBMITTED' ||
    status === 'CANCEL_PENDING';

  const cls = isDanger
    ? 'bg-rose-500/15 text-rose-300 border-rose-500/40'
    : isOk
      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
      : isWarn
        ? 'bg-amber-500/15 text-amber-300 border-amber-500/40'
        : 'bg-slate-700/40 text-slate-300 border-slate-600';

  return (
    <span className={`inline-flex px-2 py-0.5 text-[11px] font-mono rounded border ${cls}`}>
      {status}
    </span>
  );
};

export const UncertaintyBadge: React.FC<{ level: UncertaintyLevel }> = ({ level }) => {
  const cls =
    level === 'LOW'
      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35'
      : level === 'MEDIUM'
        ? 'bg-amber-500/15 text-amber-300 border-amber-500/35'
        : 'bg-rose-500/15 text-rose-300 border-rose-500/35';
  return (
    <span className={`inline-flex px-2 py-0.5 text-[11px] font-mono rounded border ${cls}`}>
      {level}
    </span>
  );
};

export const RegimeBadge: React.FC<{ regime: MarketRegime; isNoTrade?: boolean }> = ({
  regime,
  isNoTrade,
}) => {
  const noTrade = isNoTrade || regime === 'NO_TRADE';
  const isBull = regime === 'STRONG_BULL_TREND';
  const isBear = regime === 'STRONG_BEAR_TREND';
  const cls = noTrade
    ? 'bg-red-500/15 text-red-300 border-red-500/40'
    : isBull
      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
      : isBear
        ? 'bg-rose-500/15 text-rose-300 border-rose-500/40'
        : 'bg-sky-500/15 text-sky-300 border-sky-500/40';
  return (
    <span className={`inline-flex px-2 py-0.5 text-[11px] font-mono font-semibold rounded border ${cls}`}>
      {regime}
    </span>
  );
};
