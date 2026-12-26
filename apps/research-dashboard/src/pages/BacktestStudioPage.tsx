import React, { useCallback, useEffect, useState } from 'react';
import { Play, RefreshCw } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEquityChart } from '../components/LabChart';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import { MetricCard } from '../components/MetricCard';
import {
  CANDIDATE_STRATEGY_IDS,
  CLOSED_UNIVERSE_SYMBOLS,
  SUPPORTED_TIMEFRAMES,
  type BacktestAssumptions,
  type BacktestResult,
  type Timeframe,
} from '../types/lab';
import { formatCurrency } from '../utils/format';

export const BacktestStudioPage: React.FC = () => {
  const { timezone } = useLabContext();
  const [runs, setRuns] = useState<BacktestResult[]>([]);
  const [selectedRun, setSelectedRun] = useState<BacktestResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  // Create Backtest Form State
  const [strategyId, setStrategyId] = useState<string>('ts_momentum');
  const [symbol, setSymbol] = useState<string>('XAUUSD');
  const [timeframe, setTimeframe] = useState<Timeframe>('1h');
  const [initialCapital, setInitialCapital] = useState<number>(100000);
  const [spreadMultiplier, setSpreadMultiplier] = useState<number>(1.0);
  const [slippagePips, setSlippagePips] = useState<number>(0.2);
  const [delayBars, setDelayBars] = useState<number>(1);
  const [modelSwap, setModelSwap] = useState<boolean>(true);
  const [modelWeekendGaps, setModelWeekendGaps] = useState<boolean>(true);

  const loadRuns = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await labApi.getBacktests();
      setRuns(list);
      if (list.length > 0 && !selectedRun) {
        setSelectedRun(list[0]);
      }
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load backtest runs',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedRun]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const handleSelectRun = async (btId: string) => {
    try {
      const detail = await labApi.getBacktest(btId);
      setSelectedRun(detail);
    } catch {
      const found = runs.find((r) => r.backtest_id === btId);
      if (found) setSelectedRun(found);
    }
  };

  const handleCreateBacktest = async (e: React.FormEvent) => {
    e.preventDefault();
    setRunning(true);
    setError(null);
    const assumptions: BacktestAssumptions = {
      initial_capital_acct: initialCapital,
      account_currency: 'USD',
      intrabar_fill_policy: 'SL_FIRST',
      execution_delay_bars: delayBars,
      spread_mode: 'VARIABLE_DATA',
      spread_multiplier: spreadMultiplier,
      slippage_pips: slippagePips,
      commission_multiplier: 1.0,
      model_overnight_swap: modelSwap,
      model_weekend_gaps: modelWeekendGaps,
      annualization_days: 252,
      min_trades_for_metrics: 10,
      min_trades_for_overfitting: 20,
    };

    try {
      const result = await labApi.runBacktest({
        strategy_ids: [strategyId],
        symbols: [symbol],
        timeframe,
        assumptions,
      });
      setSelectedRun(result);
      setRuns((prev) => [result, ...prev]);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Backtest execution failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setRunning(false);
    }
  };

  const equityCurve = selectedRun?.equity_curve ?? [];
  const acctCcy = selectedRun?.assumptions?.account_currency ?? 'USD';

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Backtest Studio</h1>
          <p className="text-xs text-slate-400">
            Zero-lookahead event-driven simulation with SL_FIRST intrabar resolution, execution delay, spread/slippage/swap costs
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadRuns()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {/* Create Backtest Form */}
      <form
        onSubmit={(e) => void handleCreateBacktest(e)}
        data-testid="backtest-create-form"
        className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-4"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-200">Create &amp; Run Event-Driven Backtest</h2>
          <span className="text-[11px] font-mono text-amber-300">
            Intrabar Policy: SL_FIRST · Annualization: 252 trading days
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
          <div>
            <label htmlFor="bt-strategy" className="block text-slate-400 mb-1">Strategy</label>
            <select
              id="bt-strategy"
              data-testid="bt-strategy-select"
              value={strategyId}
              onChange={(e) => setStrategyId(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
            >
              {CANDIDATE_STRATEGY_IDS.map((id) => (
                <option key={id} value={id}>{id}</option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="bt-symbol" className="block text-slate-400 mb-1">Instrument</label>
            <select
              id="bt-symbol"
              data-testid="bt-symbol-select"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
            >
              {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="bt-tf" className="block text-slate-400 mb-1">Timeframe</label>
            <select
              id="bt-tf"
              value={timeframe}
              onChange={(e) => setTimeframe(e.target.value as Timeframe)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono"
            >
              {SUPPORTED_TIMEFRAMES.map((tf) => (
                <option key={tf} value={tf}>{tf}</option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="bt-capital" className="block text-slate-400 mb-1">Capital (USD)</label>
            <input
              id="bt-capital"
              type="number"
              min={1000}
              value={initialCapital}
              onChange={(e) => setInitialCapital(Number(e.target.value))}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="bt-spread" className="block text-slate-400 mb-1">Spread Mult</label>
            <input
              id="bt-spread"
              type="number"
              step="0.1"
              min={0.5}
              value={spreadMultiplier}
              onChange={(e) => setSpreadMultiplier(Number(e.target.value))}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono tabular-nums"
            />
          </div>

          <div>
            <label htmlFor="bt-slippage" className="block text-slate-400 mb-1">Slippage (pips)</label>
            <input
              id="bt-slippage"
              type="number"
              step="0.1"
              min={0}
              value={slippagePips}
              onChange={(e) => setSlippagePips(Number(e.target.value))}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 font-mono tabular-nums"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 text-xs">
          <div className="flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-1.5 text-slate-300">
              <span>Delay Bars:</span>
              <input
                type="number"
                min={0}
                max={5}
                value={delayBars}
                onChange={(e) => setDelayBars(Number(e.target.value))}
                className="w-14 bg-[#0B0F17] border border-[#1F2937] rounded px-2 py-1 font-mono"
              />
            </label>
            <label className="inline-flex items-center gap-1.5 text-slate-300">
              <input
                type="checkbox"
                checked={modelSwap}
                onChange={(e) => setModelSwap(e.target.checked)}
              />
              Model Overnight Swap
            </label>
            <label className="inline-flex items-center gap-1.5 text-slate-300">
              <input
                type="checkbox"
                checked={modelWeekendGaps}
                onChange={(e) => setModelWeekendGaps(e.target.checked)}
              />
              Model Weekend Gaps
            </label>
          </div>

          <button
            type="submit"
            data-testid="run-backtest-btn"
            disabled={running}
            className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded bg-violet-600 hover:bg-violet-500 text-white font-semibold disabled:opacity-50"
          >
            <Play className="w-3.5 h-3.5" />
            {running ? 'Running Simulation...' : 'Run Backtest'}
          </button>
        </div>
      </form>

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadRuns()}
        />
      )}

      {!loading && !error && !selectedRun && runs.length === 0 && (
        <LabEmptyState title="No Backtest Runs Yet" description="Submit the form above to run an event-driven simulation." />
      )}

      {!loading && !error && selectedRun && (
        <div className="space-y-4">
          {runs.length > 1 && (
            <div className="flex flex-wrap gap-2 text-xs font-mono">
              {runs.slice(0, 6).map((r) => (
                <button
                  key={r.backtest_id}
                  type="button"
                  onClick={() => void handleSelectRun(r.backtest_id)}
                  className={`px-2.5 py-1 rounded border ${
                    selectedRun.backtest_id === r.backtest_id
                      ? 'bg-violet-600/25 border-violet-500/50 text-violet-200'
                      : 'bg-[#111827] border-[#1F2937] text-slate-400'
                  }`}
                >
                  {r.strategy_id} · {r.backtest_id.slice(0, 10)}
                </button>
              ))}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-mono text-slate-300">
            <span>
              Selected Run: <strong className="text-slate-100">{selectedRun.backtest_id}</strong> ({selectedRun.strategy_id} · {(selectedRun.symbols ?? []).join(',')} · {selectedRun.timeframe})
            </span>
            <span>
              Trades: {selectedRun.metrics?.total_trades ?? 0} · Net PnL:{' '}
              {formatCurrency(selectedRun.metrics?.net_pnl_acct ?? 0, acctCcy, true)}
            </span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
            <MetricCard label="Total Return" metric={selectedRun.metrics.total_return_pct} suffix="%" />
            <MetricCard label="Sharpe Ratio" metric={selectedRun.metrics.sharpe_ratio} />
            <MetricCard label="Sortino Ratio" metric={selectedRun.metrics.sortino_ratio} />
            <MetricCard label="Max Drawdown" metric={selectedRun.metrics.max_drawdown_pct} suffix="%" />
            <MetricCard label="Profit Factor" metric={selectedRun.metrics.profit_factor} />
            <MetricCard label="Win Rate" metric={selectedRun.metrics.win_rate_pct} digits={1} suffix="%" />
          </div>

          {equityCurve.length > 0 && (
            <LabEquityChart points={equityCurve} timezone={timezone} />
          )}
        </div>
      )}
    </div>
  );
};
