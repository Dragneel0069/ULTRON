import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, ShieldCheck, XCircle } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { OrderStatusBadge } from '../components/StatusBadges';
import {
  CLOSED_UNIVERSE_SYMBOLS,
  type OrderRecord,
  type OrderSide,
  type OrderType,
  type PositionRecord,
} from '../types/ultron';
import { formatCurrency, formatPrice } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const PositionsOrdersPage: React.FC = () => {
  const { timezone, operatingMode, killSwitchActive } = useAppContext();
  const [positions, setPositions] = useState<PositionRecord[]>([]);
  const [orders, setOrders] = useState<OrderRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  // Manual paper/semi-auto order form state
  const [symbol, setSymbol] = useState<string>('XAUUSD');
  const [side, setSide] = useState<OrderSide>('BUY');
  const [orderType, setOrderType] = useState<OrderType>('MARKET');
  const [lots, setLots] = useState<string>('0.10');
  const [stopLoss, setStopLoss] = useState<string>('');
  const [takeProfit, setTakeProfit] = useState<string>('');
  const [comment, setComment] = useState<string>('');
  const [formError, setFormError] = useState<string | null>(null);
  const [formNotice, setFormNotice] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [reconciling, setReconciling] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [pos, ord] = await Promise.all([apiClient.getPositions('OPEN'), apiClient.getOrders()]);
      setPositions(pos);
      setOrders(ord);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load positions and orders',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleSubmitOrder = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    setFormNotice(null);

    const parsedLots = Number(lots);
    const parsedSl = Number(stopLoss);
    const parsedTp = takeProfit.trim() ? Number(takeProfit) : undefined;

    if (!Number.isFinite(parsedLots) || parsedLots <= 0) {
      setFormError('Lot size must be a positive number.');
      return;
    }
    if (!stopLoss.trim() || !Number.isFinite(parsedSl) || parsedSl <= 0) {
      setFormError('Mandatory protective Stop Loss (> 0) is required by ULTRON Risk.');
      return;
    }
    if (parsedTp !== undefined && (!Number.isFinite(parsedTp) || parsedTp <= 0)) {
      setFormError('Take Profit must be a positive price when specified.');
      return;
    }

    setSubmitting(true);
    try {
      const res = await apiClient.submitManualOrder({
        symbol,
        side,
        order_type: orderType,
        requested_lots: parsedLots,
        stop_loss: parsedSl,
        take_profit: parsedTp,
        comment: comment.trim() || 'manual_command_center',
      });
      setFormNotice(
        `Order ${res.order.client_order_id} submitted -> ${res.order.status} (lots=${res.order.requested_lots})`
      );
      await loadData();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Order rejected by risk/execution engine');
    } finally {
      setSubmitting(false);
    }
  };

  const handleReconcileOrder = async (orderId: string) => {
    setReconciling(true);
    setFormError(null);
    setFormNotice(null);
    try {
      const rec = await apiClient.reconcileOrder(orderId, 'Operator manual reconciliation', 'CANCELLED');
      setFormNotice(`Order ${rec.order_id} reconciled -> ${rec.status}`);
      await loadData();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Reconciliation failed');
    } finally {
      setReconciling(false);
    }
  };

  const handleReconcileAllUnresolved = async () => {
    const unresolved = orders.filter(
      (o) => o.status === 'RECONCILIATION_REQUIRED' || o.status === 'UNKNOWN_OUTCOME'
    );
    if (unresolved.length === 0) {
      setFormNotice('No orders require reconciliation.');
      return;
    }
    setReconciling(true);
    setFormError(null);
    setFormNotice(null);
    try {
      for (const ord of unresolved) {
        await apiClient.reconcileOrder(ord.order_id, 'Batch operator reconciliation');
      }
      setFormNotice(`Reconciled ${unresolved.length} unresolved order(s).`);
      await loadData();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Batch reconciliation failed');
    } finally {
      setReconciling(false);
    }
  };

  const handleClosePosition = async (positionId: string) => {
    try {
      await apiClient.closePosition(positionId);
      await loadData();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to close position');
    }
  };

  const handleCancelOrder = async (orderId: string) => {
    try {
      const cancelled = await apiClient.cancelOrder(orderId);
      setFormNotice(`Order ${cancelled.order_id} -> ${cancelled.status}`);
      await loadData();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to cancel order');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Positions &amp; Orders</h1>
          <p className="text-xs text-slate-400">
            Manual Paper/Semi-Auto order ticket (mandatory Stop Loss), durable order state machine, and broker reconciliation
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="reconcile-orders-btn"
            onClick={() => void handleReconcileAllUnresolved()}
            disabled={reconciling}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded bg-amber-600/20 text-amber-300 border border-amber-500/40 hover:bg-amber-600/30 disabled:opacity-50"
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            {reconciling ? 'Reconciling...' : 'Reconcile Orders'}
          </button>
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* Manual Order Form */}
      <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h2 className="text-sm font-semibold text-slate-200">
            Manual Order Entry ({operatingMode})
          </h2>
          <span className="text-[11px] font-mono text-amber-300">
            Mandatory Stop Loss enforced before RiskEngine veto evaluation
          </span>
        </div>

        <form onSubmit={(e) => void handleSubmitOrder(e)} className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-7 gap-3">
          <div>
            <label htmlFor="order-symbol" className="block text-[11px] text-slate-400 mb-1">
              Instrument
            </label>
            <select
              id="order-symbol"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
            >
              {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="order-side" className="block text-[11px] text-slate-400 mb-1">
              Side
            </label>
            <select
              id="order-side"
              value={side}
              onChange={(e) => setSide(e.target.value as OrderSide)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
            >
              <option value="BUY">BUY</option>
              <option value="SELL">SELL</option>
            </select>
          </div>

          <div>
            <label htmlFor="order-type" className="block text-[11px] text-slate-400 mb-1">
              Order Type
            </label>
            <select
              id="order-type"
              value={orderType}
              onChange={(e) => setOrderType(e.target.value as OrderType)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
            >
              <option value="MARKET">MARKET</option>
              <option value="LIMIT">LIMIT</option>
              <option value="STOP">STOP</option>
            </select>
          </div>

          <div>
            <label htmlFor="order-lots" className="block text-[11px] text-slate-400 mb-1">
              Lots
            </label>
            <input
              id="order-lots"
              type="number"
              step="0.01"
              min="0.01"
              value={lots}
              onChange={(e) => setLots(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="order-sl" className="block text-[11px] text-rose-300 mb-1">
              Stop Loss (Required) *
            </label>
            <input
              id="order-sl"
              data-testid="order-sl-input"
              type="number"
              step="any"
              placeholder="e.g. 2620.00"
              value={stopLoss}
              onChange={(e) => setStopLoss(e.target.value)}
              className="w-full bg-[#0B0F17] border border-rose-500/40 rounded px-2.5 py-1.5 text-xs font-mono tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="order-tp" className="block text-[11px] text-slate-400 mb-1">
              Take Profit (Opt)
            </label>
            <input
              id="order-tp"
              type="number"
              step="any"
              placeholder="Optional"
              value={takeProfit}
              onChange={(e) => setTakeProfit(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono tabular-nums"
            />
          </div>

          <div className="flex flex-col justify-end">
            <button
              type="submit"
              data-testid="submit-order-btn"
              disabled={submitting || killSwitchActive}
              className="w-full px-3 py-1.5 text-xs font-semibold rounded bg-emerald-600 hover:bg-emerald-500 text-white disabled:opacity-50"
            >
              {killSwitchActive ? 'Blocked (Kill Switch)' : submitting ? 'Submitting...' : 'Submit Order'}
            </button>
          </div>

          <div className="sm:col-span-2 lg:col-span-7">
            <label htmlFor="order-comment" className="sr-only">
              Order Comment
            </label>
            <input
              id="order-comment"
              type="text"
              placeholder="Optional trade rationale / comment"
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs text-slate-200"
            />
          </div>
        </form>

        {formError && (
          <div
            data-testid="order-form-error"
            role="alert"
            className="mt-3 flex items-center gap-2 p-2.5 rounded bg-rose-950/40 border border-rose-500/40 text-xs text-rose-200"
          >
            <XCircle className="w-4 h-4 text-rose-400 shrink-0" />
            {formError}
          </div>
        )}
        {formNotice && (
          <div
            data-testid="order-form-notice"
            className="mt-3 flex items-center gap-2 p-2.5 rounded bg-emerald-950/40 border border-emerald-500/40 text-xs text-emerald-200"
          >
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            {formNotice}
          </div>
        )}
      </section>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadData()}
        />
      )}

      {!loading && !error && (
        <div className="space-y-6">
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Open Positions ({positions.length})
            </h2>
            {positions.length === 0 ? (
              <EmptyState title="No Open Positions" description="No active positions on this account." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Symbol</th>
                      <th className="py-2 pr-3">Side</th>
                      <th className="py-2 pr-3 text-right">Lots</th>
                      <th className="py-2 pr-3 text-right">Entry</th>
                      <th className="py-2 pr-3 text-right">SL / TP</th>
                      <th className="py-2 pr-3 text-right">uPnL</th>
                      <th className="py-2 pr-3">Opened</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937] font-mono tabular-nums">
                    {positions.map((pos) => (
                      <tr key={pos.position_id}>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{pos.symbol}</td>
                        <td className={`py-2 pr-3 ${pos.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {pos.side}
                        </td>
                        <td className="py-2 pr-3 text-right">{pos.lots.toFixed(2)}</td>
                        <td className="py-2 pr-3 text-right">{formatPrice(pos.entry_price, pos.symbol)}</td>
                        <td className="py-2 pr-3 text-right">
                          {formatPrice(pos.stop_loss, pos.symbol)} / {formatPrice(pos.take_profit, pos.symbol)}
                        </td>
                        <td
                          className={`py-2 pr-3 text-right ${
                            pos.unrealized_pnl_acct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {formatCurrency(pos.unrealized_pnl_acct, 'USD', true)}
                        </td>
                        <td className="py-2 pr-3 text-slate-400">{formatTimestamp(pos.opened_at_utc, timezone)}</td>
                        <td className="py-2 text-right">
                          <button
                            type="button"
                            onClick={() => void handleClosePosition(pos.position_id)}
                            className="px-2 py-1 text-[11px] rounded bg-rose-500/20 text-rose-300 border border-rose-500/40 hover:bg-rose-500/30"
                          >
                            Close
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Durable Order Ledger ({orders.length})
            </h2>
            {orders.length === 0 ? (
              <EmptyState title="No Order Records" description="Order state machine history is empty." />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Client Order ID</th>
                      <th className="py-2 pr-3">Symbol</th>
                      <th className="py-2 pr-3">Side / Type</th>
                      <th className="py-2 pr-3 text-right">Lots (Fill/Req)</th>
                      <th className="py-2 pr-3">Status</th>
                      <th className="py-2 pr-3">Reason</th>
                      <th className="py-2 pr-3">Updated</th>
                      <th className="py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937] font-mono tabular-nums">
                    {orders.map((ord) => (
                      <tr key={ord.order_id}>
                        <td className="py-2 pr-3 text-slate-300">{ord.client_order_id}</td>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{ord.symbol}</td>
                        <td className="py-2 pr-3">
                          <span className={ord.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}>
                            {ord.side}
                          </span>{' '}
                          {ord.order_type}
                        </td>
                        <td className="py-2 pr-3 text-right">
                          {ord.filled_lots.toFixed(2)} / {ord.requested_lots.toFixed(2)}
                        </td>
                        <td className="py-2 pr-3">
                          <OrderStatusBadge status={ord.status} />
                        </td>
                        <td className="py-2 pr-3 font-sans text-slate-300 max-w-xs">{ord.reason || '—'}</td>
                        <td className="py-2 pr-3 text-slate-400">{formatTimestamp(ord.updated_at_utc, timezone)}</td>
                        <td className="py-2 text-right space-x-1">
                          {(ord.status === 'CREATED' ||
                            ord.status === 'VALIDATED' ||
                            ord.status === 'RISK_APPROVED' ||
                            ord.status === 'PERSISTED_INTENT' ||
                            ord.status === 'ACKNOWLEDGED' ||
                            ord.status === 'SUBMITTED' ||
                            ord.status === 'PARTIALLY_FILLED') && (
                            <button
                              type="button"
                              onClick={() => void handleCancelOrder(ord.order_id)}
                              className="px-2 py-1 text-[11px] rounded bg-slate-700 text-slate-200 hover:bg-slate-600"
                            >
                              Cancel
                            </button>
                          )}
                          {(ord.status === 'RECONCILIATION_REQUIRED' ||
                            ord.status === 'UNKNOWN_OUTCOME') && (
                            <button
                              type="button"
                              onClick={() => void handleReconcileOrder(ord.order_id)}
                              className="px-2 py-1 text-[11px] rounded bg-amber-600/25 text-amber-300 border border-amber-500/40 hover:bg-amber-600/40"
                            >
                              Reconcile
                            </button>
                          )}
                        </td>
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
