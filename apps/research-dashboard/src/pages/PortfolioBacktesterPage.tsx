import React, { useState } from 'react';
import { Play } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabEquityChart } from '../components/LabChart';
import { LabErrorState } from '../components/LabStateViews';
import { MetricCard } from '../components/MetricCard';
import {
  CANDIDATE_STRATEGY_IDS,
  CLOSED_UNIVERSE_SYMBOLS,
  type BacktestResult,
} from '../types/lab';

export const PortfolioBacktesterPage: React.FC = () => {
  const { timezone } = useLabContext();
  const [selectedSymbols, setSelectedSymbols] = useState<string[]>(['XAUUSD', 'EURUSD', 'USDJPY']);
  const [selectedStrategies, setSelectedStrategies] = useState<string[]>(['ts_momentum']);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const toggleSymbol = (sym: string) => {
    setSelectedSymbols((prev) =>
      prev.includes(sym) ? prev.filter((s) => s !== sym) : [...prev, sym]
    );
  };

  const toggleStrategy = (sid: string) => {
    setSelectedStrategies((prev) =>
      prev.includes(sid) ? prev.filter((s) => s !== sid) : [...prev, sid]
    );
  };

  const handleRun = async () => {
    if (selectedSymbols.length === 0 || selectedStrategies.length === 0) return;
    setRunning(true);
    setError(null);
    try {
      const res = await labApi.runBacktest({
        strategy_ids: selectedStrategies,
        symbols: selectedSymbols,
        timeframe: '1h',
        assumptions: {
          initial_capital_acct: 100000,
          account_currency: 'USD',
          intrabar_fill_policy: 'SL_FIRST',
          execution_delay_bars: 1,
          spread_mode: 'VARIABLE_DATA',
          spread_multiplier: 1.0,
          slippage_pips: 0.2,
          commission_multiplier: 1.0,
          model_overnight_swap: true,
          model_weekend_gaps: true,
          annualization_days: 252,
          min_trades_for_metrics: 10,
          min_trades_for_overfitting: 20,
        },
      });
      setResult(res);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Portfolio backtest failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setRunning(false);
    }
  };

  const equityCurve = result?.equity_curve ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Multi-Strategy Portfolio Backtester</h1>
          <p className="text-xs text-slate-400">
            Multi-instrument Forex &amp; Gold portfolio simulation with account currency conversion and joint USD+XAU exposure tracking
          </p>
        </div>
        <button
          type="button"
          data-testid="run-portfolio-bt-btn"
          onClick={() => void handleRun()}
          disabled={running || selectedSymbols.length === 0 || selectedStrategies.length === 0}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded bg-violet-600 hover:bg-violet-500 text-white disabled:opacity-50"
        >
          <Play className="w-3.5 h-3.5" />
          {running ? 'Running Portfolio...' : 'Run Portfolio Simulation'}
        </button>
      </div>

      <div className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-4 text-xs">
        <div>
          <span className="block text-slate-400 mb-2">Instruments ({selectedSymbols.length} selected)</span>
          <div className="flex flex-wrap gap-2">
            {CLOSED_UNIVERSE_SYMBOLS.map((sym) => (
              <button
                key={sym}
                type="button"
                onClick={() => toggleSymbol(sym)}
                className={`px-2.5 py-1 rounded font-mono border ${
                  selectedSymbols.includes(sym)
                    ? 'bg-violet-600/25 border-violet-500/50 text-violet-200'
                    : 'bg-[#0B0F17] border-[#1F2937] text-slate-400'
                }`}
              >
                {sym}
              </button>
            ))}
          </div>
        </div>

        <div>
          <span className="block text-slate-400 mb-2">
            Candidate Strategies ({selectedStrategies.length}/10 selected)
          </span>
          <div className="flex flex-wrap gap-2">
            {CANDIDATE_STRATEGY_IDS.map((sid) => (
              <button
                key={sid}
                type="button"
                data-testid={`portfolio-strategy-${sid}`}
                onClick={() => toggleStrategy(sid)}
                className={`px-2.5 py-1 rounded font-mono border ${
                  selectedStrategies.includes(sid)
                    ? 'bg-emerald-600/25 border-emerald-500/50 text-emerald-200'
                    : 'bg-[#0B0F17] border-[#1F2937] text-slate-400'
                }`}
              >
                {sid}
              </button>
            ))}
          </div>
        </div>
      </div>

      {error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
        />
      )}

      {result && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <MetricCard label="Portfolio Return" metric={result.metrics.total_return_pct} suffix="%" />
            <MetricCard label="Portfolio Sharpe" metric={result.metrics.sharpe_ratio} />
            <MetricCard label="Max Drawdown" metric={result.metrics.max_drawdown_pct} suffix="%" />
            <MetricCard label="Exposure Time" metric={result.metrics.exposure_time_pct} suffix="%" />
          </div>
          {equityCurve.length > 0 && (
            <LabEquityChart points={equityCurve} timezone={timezone} />
          )}
        </div>
      )}
    </div>
  );
};
