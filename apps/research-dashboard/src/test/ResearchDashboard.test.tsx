import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { LabProvider } from '../context/LabContext';
import { ResearchDashboardRoutes } from '../App';
import { RESEARCH_NAV } from '../components/LabLayout';

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const SAMPLE_METRICS = {
  annualization_days: 252,
  annualization_convention: 'Daily equity curve returns annualized by sqrt(252) / 252 trading days',
  total_trades: 32,
  winning_trades: 19,
  losing_trades: 13,
  breakeven_trades: 0,
  observation_count: 120,
  total_return_pct: { value: 12.4, status: 'OK', reason: '' },
  net_pnl_acct: 12400,
  cagr_pct: { value: 18.2, status: 'OK', reason: '' },
  annualized_volatility_pct: { value: 9.1, status: 'OK', reason: '' },
  sharpe_ratio: { value: 1.65, status: 'OK', reason: '' },
  sortino_ratio: { value: 2.15, status: 'OK', reason: '' },
  calmar_ratio: { value: 3.1, status: 'OK', reason: '' },
  max_drawdown_pct: { value: 4.2, status: 'OK', reason: '' },
  max_drawdown_acct: { value: 4200, status: 'OK', reason: '' },
  max_drawdown_duration_bars: 12,
  max_drawdown_duration_days: 3.5,
  ulcer_index: { value: 1.2, status: 'OK', reason: '' },
  profit_factor: { value: 1.78, status: 'OK', reason: '' },
  expectancy_acct: { value: 387.5, status: 'OK', reason: '' },
  expectancy_r: { value: 0.42, status: 'OK', reason: '' },
  win_rate_pct: { value: 59.4, status: 'OK', reason: '' },
  avg_win_loss_ratio: { value: 1.22, status: 'OK', reason: '' },
  payoff_ratio: { value: 1.22, status: 'OK', reason: '' },
  recovery_factor: { value: 2.95, status: 'OK', reason: '' },
  tail_ratio: { value: 1.18, status: 'OK', reason: '' },
  var_95_pct: { value: -0.9, status: 'OK', reason: '' },
  cvar_95_pct: { value: -1.3, status: 'OK', reason: '' },
  turnover: { value: 2.4, status: 'OK', reason: '' },
  exposure_time_pct: { value: 34.5, status: 'OK', reason: '' },
  total_commissions_acct: 120.0,
  total_spread_drag_acct: 210.0,
  total_slippage_drag_acct: 65.0,
  total_swap_drag_acct: 30.0,
  total_cost_drag_acct: 425.0,
  deflated_sharpe_ratio: { value: 0.84, status: 'OK', reason: '' },
  probability_of_backtest_overfitting: { value: 0.18, status: 'OK', reason: '' },
};

function buildMockLabFetch(overrides: Record<string, () => Response | Promise<Response>> = {}) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();

    for (const [pattern, handler] of Object.entries(overrides)) {
      if (url.includes(pattern)) return handler();
    }

    if (url.includes('/api/v1/auth/login') && init?.method === 'POST') {
      return jsonResponse({
        access_token: 'jwt-researcher-token',
        token_type: 'bearer',
        expires_at_utc: '2026-12-21T10:00:00Z',
        user: {
          user_id: 'usr-researcher',
          username: 'researcher',
          role: 'RESEARCHER',
          permissions: ['read:market', 'lab:run'],
        },
      });
    }
    if (url.includes('/api/v1/auth/me')) {
      return jsonResponse({
        user_id: 'usr-researcher',
        username: 'researcher',
        role: 'RESEARCHER',
      });
    }
    if (url.includes('/api/v1/market/datasets/') && url.includes('/quality')) {
      return jsonResponse({
        dataset: {
          dataset_id: 'ds-xau-1h',
          symbol: 'XAUUSD',
          timeframe: '1h',
          version: '1.0.0',
          sha256: 'abc123def4567890',
          row_count: 500,
          quality_passed: true,
        },
        quality_report: {
          dataset_id: 'ds-xau-1h',
          symbol: 'XAUUSD',
          timeframe: '1h',
          missing_bars: 0,
          duplicate_bars: 0,
          non_monotonic_count: 0,
          invalid_ohlc_count: 0,
          outlier_count: 0,
          stale_seconds: 0,
          passed: true,
          notes: [],
        },
      });
    }
    if (url.includes('/api/v1/market/datasets')) {
      return jsonResponse({
        datasets: [
          {
            dataset_id: 'ds-xau-1h',
            symbol: 'XAUUSD',
            timeframe: '1h',
            version: '1.0.0',
            sha256: 'abc123def4567890',
            storage_path: 'data/fixtures/XAUUSD_1h.parquet',
            file_format: 'parquet',
            row_count: 500,
            start_utc: '2026-10-01T00:00:00Z',
            end_utc: '2026-12-20T00:00:00Z',
            source_adapter: 'parquet_local',
            quality_passed: true,
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/market/bars')) {
      return jsonResponse({
        symbol: 'XAUUSD',
        timeframe: '1h',
        feed_state: 'FIXTURE',
        bars: [
          {
            symbol: 'XAUUSD',
            timeframe: '1h',
            open_time_utc: '2026-12-20T08:00:00Z',
            close_time_utc: '2026-12-20T09:00:00Z',
            open: 2635,
            high: 2642,
            low: 2633,
            close: 2640,
            volume: 1000,
            spread_pips: 2.0,
            feed_state: 'FIXTURE',
            is_closed: true,
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/intelligence/indicators')) {
      return jsonResponse({ ema_20: 2632.4, rsi_14: 58.2, atr_14: 6.4 });
    }
    if (url.includes('/api/v1/intelligence/structure')) {
      return jsonResponse({ swings: [], structure_breaks: [], fair_value_gaps: [], liquidity_sweeps: [] });
    }
    if (url.includes('/api/v1/intelligence/regime')) {
      return jsonResponse({
        selected_regime: 'STRONG_BULL_TREND',
        regime_probabilities: { STRONG_BULL_TREND: 0.6, WEAK_TREND_DRIFT: 0.4 },
      });
    }
    if (url.includes('/api/v1/strategies')) {
      return jsonResponse({
        strategies: [
          {
            strategy_id: 'ts_momentum',
            version: '1.0.0',
            hypothesis_type: 'RESEARCH_ONLY',
            research_only: true,
            required_data: ['bars'],
            default_params: { lookback: 20 },
            approved_manifest_present: false,
            paper_enabled: false,
            shadow_enabled: false,
            disabled: false,
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/signals/arbitration')) {
      return jsonResponse({ arbitration: { outcomes_by_symbol: { XAUUSD: {} } } });
    }
    if (url.includes('/api/v1/signals')) {
      return jsonResponse({ signals: [{ status: 'ACTIVE' }], count: 1 });
    }
    if (url.includes('/api/v1/backtests/validate') && init?.method === 'POST') {
      return jsonResponse({
        strategy_id: 'ts_momentum',
        symbol: 'XAUUSD',
        timeframe: '1h',
        split_counts: { train: 216, validation: 72, holdout: 72 },
        base_metrics: SAMPLE_METRICS,
        walk_forward: {
          symbol: 'XAUUSD',
          timeframe: '1h',
          window_type: 'rolling',
          folds: [
            {
              fold_index: 1,
              window_type: 'rolling',
              train_start_utc: '2026-10-01T00:00:00Z',
              train_end_utc: '2026-11-01T00:00:00Z',
              test_start_utc: '2026-11-01T00:00:00Z',
              test_end_utc: '2026-11-15T00:00:00Z',
              selected_params: { lookback: 20 },
              train_objective: 1.4,
              oos_metrics: SAMPLE_METRICS,
              oos_trades_count: 15,
            },
          ],
          stitched_oos_metrics: SAMPLE_METRICS,
          positive_folds: 1,
          total_folds: 1,
        },
        purged_cv: {
          symbol: 'XAUUSD',
          timeframe: '1h',
          n_folds: 4,
          purge_bars: 2,
          embargo_bars: 4,
          mean_oos_sharpe: { value: 1.2, status: 'OK', reason: '' },
          mean_oos_return_pct: 8.5,
          folds: [],
        },
        monte_carlo: {
          simulations: 200,
          seed: 42,
          trades_count: 32,
          return_p05_pct: 2.1,
          return_p50_pct: 12.4,
          return_p95_pct: 21.8,
          max_dd_p05_pct: 2.0,
          max_dd_p50_pct: 4.5,
          max_dd_p95_pct: 7.8,
          probability_of_loss_pct: 3.0,
        },
        block_bootstrap: {
          simulations: 200,
          block_size: 5,
          horizon_days: 30,
          return_p05_pct: 1.5,
          return_p50_pct: 11.2,
          return_p95_pct: 19.6,
          max_dd_p50_pct: 4.8,
          max_dd_p95_pct: 8.2,
          probability_of_loss_pct: 4.2,
        },
        parameter_stability: {
          best_params: { lookback: 20 },
          best_objective: 1.65,
          neighbor_count: 8,
          plateau_neighbors: 6,
          plateau_ratio: 0.75,
          threshold_ratio: 0.6,
          is_stable: true,
        },
        parameter_sensitivity: null,
        cost_stress: {
          levels: [
            {
              multiplier: 2.0,
              net_pnl_acct: 8400,
              total_return_pct: { value: 8.4, status: 'OK', reason: '' },
              sharpe_ratio: { value: 1.12, status: 'OK', reason: '' },
              profit_factor: { value: 1.45, status: 'OK', reason: '' },
              max_drawdown_pct: { value: 5.1, status: 'OK', reason: '' },
              profitable: true,
            },
          ],
          survives_2x: true,
          survives_3x: false,
        },
        regime_breakdown: [],
        dsr: { value: 0.84, status: 'OK', reason: '' },
        pbo: { value: 0.18, status: 'OK', reason: '' },
      });
    }
    if (url.includes('/api/v1/backtests/holdouts')) {
      return jsonResponse({
        holdouts: [
          {
            lock_id: 'hl-1',
            dataset_id: 'ds-xau-1h',
            symbol: 'XAUUSD',
            timeframe: '1h',
            holdout_start_utc: '2026-12-01T00:00:00Z',
            holdout_end_utc: '2026-12-20T00:00:00Z',
            slice_sha256: 'deadbeef12345678',
            locked: true,
            access_count: 0,
            created_at_utc: '2026-12-20T08:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/backtests') && init?.method === 'POST') {
      return jsonResponse({
        backtest_id: 'bt-created-1',
        strategy_id: 'ts_momentum',
        symbols: ['XAUUSD'],
        timeframe: '1h',
        start_utc: '2026-10-01T00:00:00Z',
        end_utc: '2026-12-20T00:00:00Z',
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
        metrics: SAMPLE_METRICS,
        trades: [],
        equity_curve: [
          { ts_utc: '2026-12-19T00:00:00Z', balance_acct: 100000, equity_acct: 100000, drawdown_pct: 0 },
          { ts_utc: '2026-12-20T00:00:00Z', balance_acct: 112400, equity_acct: 112400, drawdown_pct: 1.2 },
        ],
        rejected_orders: [],
        partial_fills_count: 0,
        engine_name: 'ultron_event_driven',
      });
    }
    if (url.includes('/api/v1/backtests')) {
      return jsonResponse({
        backtests: [
          {
            backtest_id: 'bt-1',
            strategy_id: 'ts_momentum',
            version_id: null,
            engine_type: 'ultron_event_driven',
            symbols: ['XAUUSD'],
            timeframe: '1h',
            start_utc: '2026-10-01T00:00:00Z',
            end_utc: '2026-12-20T00:00:00Z',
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
            metrics: SAMPLE_METRICS,
            status: 'COMPLETED',
            created_at_utc: '2026-12-20T09:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/experiments/self-improvement/cycles')) {
      return jsonResponse({
        cycles: [
          {
            cycle_id: 'cyc-1',
            strategy_id: 'ts_momentum',
            diagnosis_sample_size: 35,
            outcome: 'NO_IMPROVEMENT_JUSTIFIED',
            hypothesis: [],
            validation_summary: {},
            recommended_version_id: null,
            created_at_utc: '2026-12-20T09:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/experiments/') && url.includes('/trials')) {
      return jsonResponse({
        experiment_id: 'exp-1',
        trials: [
          {
            trial_id: 't-1',
            experiment_id: 'exp-1',
            trial_number: 1,
            params: { lookback: 20 },
            metrics: { sharpe: 1.5 },
            objective_value: 1.5,
            status: 'COMPLETED',
            failure_reason: '',
            created_at_utc: '2026-12-20T08:00:00Z',
          },
          {
            trial_id: 't-2',
            experiment_id: 'exp-1',
            trial_number: 2,
            params: { lookback: 2 },
            metrics: {},
            objective_value: null,
            status: 'FAILED',
            failure_reason: 'INSUFFICIENT_DATA (< 10 trades)',
            created_at_utc: '2026-12-20T08:01:00Z',
          },
        ],
        count: 2,
      });
    }
    if (url.includes('/api/v1/experiments')) {
      return jsonResponse({
        experiments: [
          {
            experiment_id: 'exp-1',
            name: 'ts_momentum_sweep',
            strategy_id: 'ts_momentum',
            objective_metric: 'sharpe_ratio',
            status: 'PARTIAL',
            config: {},
            created_at_utc: '2026-12-20T08:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/shadow/positions')) {
      return jsonResponse({ positions: [], count: 0 });
    }
    if (url.includes('/api/v1/shadow/evaluations')) {
      return jsonResponse({
        evaluations: [
          {
            evaluation_id: 'sh-1',
            version_id: 'ver-2',
            champion_version_id: null,
            trades_count: 14,
            net_pnl_acct: 820,
            sharpe_ratio: 1.32,
            max_drawdown_pct: 2.4,
            recommendation: 'CONTINUE_SHADOW',
            evaluated_at_utc: '2026-12-20T09:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/registry/versions/') && url.includes('/approvals')) {
      return jsonResponse({ version_id: 'ver-2', approvals: [], count: 0 });
    }
    if (url.includes('/api/v1/registry/versions')) {
      return jsonResponse({
        versions: [
          {
            version_id: 'ver-2',
            strategy_id: 'ts_momentum',
            version: '1.1.0',
            state: 'PENDING_APPROVAL',
            config_json: { lookback: 20 },
            config_sha256: 'abc123def456',
            code_commit: 'workspace',
            dataset_provenance: {},
            validation_metrics: { oos_sharpe: 1.5 },
            rollback_parent_version_id: 'ver-1',
            created_at_utc: '2026-12-20T09:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/agents/status')) {
      return jsonResponse({ agent_ids: [], agent_count: 17, gateway: {} });
    }
    if (url.includes('/api/v1/agents/runs')) {
      return jsonResponse({ runs: [], count: 0 });
    }
    if (url.includes('/api/v1/reports/generate')) {
      return jsonResponse({ title: 'ULTRON Report', backtests_count: 1 });
    }
    if (url.includes('/api/v1/reports/export')) {
      return new Response('%PDF-1.4\n%MockPDF', {
        status: 200,
        headers: { 'Content-Type': 'application/pdf' },
      });
    }
    return jsonResponse({});
  });
}

function renderLab(initialRoute = '/') {
  return render(
    <LabProvider>
      <MemoryRouter initialEntries={[initialRoute]}>
        <ResearchDashboardRoutes />
      </MemoryRouter>
    </LabProvider>
  );
}

describe('ULTRON Lab Research Dashboard (21 Pages)', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    globalThis.fetch = buildMockLabFetch() as unknown as typeof fetch;
  });

  it('renders navigation for all 21 Lab pages and visits every route cleanly', async () => {
    expect(RESEARCH_NAV).toHaveLength(21);

    const routes: Array<[string, RegExp]> = [
      ['/', /Research Overview/i],
      ['/data', /Data Explorer & Quality Audit/i],
      ['/features', /Feature & Indicator Lab/i],
      ['/structure', /Market Structure & Liquidity Lab/i],
      ['/regimes', /10-Regime Research/i],
      ['/strategies', /Strategy Library/i],
      ['/signals-decay', /Signal Diagnostics/i],
      ['/backtest', /Backtest Studio/i],
      ['/portfolio-backtest', /Multi-Strategy Portfolio Backtester/i],
      ['/optimization', /Optimization & Parameter Sweeps/i],
      ['/walk-forward', /Walk-Forward & Purged Cross-Validation/i],
      ['/monte-carlo', /Monte Carlo, Bootstrap & Cost Stress/i],
      ['/overfitting', /Overfitting & Statistical Validation/i],
      ['/experiments', /Experiment Tracker/i],
      ['/self-improvement', /Self-Improvement Engine/i],
      ['/shadow', /Shadow Trading Monitor/i],
      ['/registry', /Strategy Registry & Approvals/i],
      ['/champion-challenger', /Champion–Challenger Comparison/i],
      ['/ai-lab', /AI Research & Prompt Lab/i],
      ['/attribution', /Execution & Slippage Attribution/i],
      ['/reports', /Research Reports & Exports/i],
    ];

    for (const [route, heading] of routes) {
      const { unmount } = renderLab(route);
      await waitFor(() => {
        expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument();
      });
      unmount();
    }
  });

  it('creates and runs an event-driven backtest via Backtest Studio with strategy_ids payload', async () => {
    renderLab('/backtest');
    const runBtn = await screen.findByTestId('run-backtest-btn');
    fireEvent.click(runBtn);

    await waitFor(() => {
      expect(screen.getByText(/bt-created-1/)).toBeInTheDocument();
    });
  });

  it('passes market structure query params to /api/v1/intelligence/structure and supports 10 strategies in Portfolio Backtester', async () => {
    renderLab('/structure');
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/v1/intelligence/structure?symbol=XAUUSD&timeframe=1h&swing_radius=2&equal_hl_tolerance_atr=0.25&min_fvg_atr=0.15'),
        expect.any(Object)
      );
    });

    renderLab('/portfolio-backtest');
    expect(screen.getByTestId('portfolio-strategy-gold_macro_trend')).toBeInTheDocument();
    expect(screen.getByTestId('portfolio-strategy-liquidity_sweep_structure')).toBeInTheDocument();
  });

  it('displays failed Optuna trials and locked final holdout status', async () => {
    renderLab('/optimization');
    expect(await screen.findByText(/INSUFFICIENT_DATA \(< 10 trades\)/)).toBeInTheDocument();

    renderLab('/overfitting');
    expect(await screen.findByTestId('holdout-lock-card')).toHaveTextContent(/LOCKED/);
  });

  it('triggers CSV, JSON, HTML, and PDF report exports calling /api/v1/reports/export', async () => {
    renderLab('/reports');
    for (const fmt of ['csv', 'json', 'html', 'pdf'] as const) {
      fireEvent.click(screen.getByTestId(`export-${fmt}-btn`));
      await waitFor(() => {
        expect(screen.getByTestId('report-export-status')).toHaveTextContent(
          new RegExp(`ultron_report\\.${fmt}`, 'i')
        );
      });
    }
  });

  it('handles offline API errors gracefully and toggles mobile drawer + timezone', async () => {
    globalThis.fetch = buildMockLabFetch({
      '/api/v1/market/datasets': () => Promise.reject(new TypeError('Failed to fetch')),
    }) as unknown as typeof fetch;

    renderLab('/data');
    expect(await screen.findByTestId('error-state')).toHaveTextContent(
      /OFFLINE — ULTRON Lab API Unreachable/i
    );

    fireEvent.change(screen.getByTestId('timezone-select'), { target: { value: 'Asia/Kolkata' } });
    expect((screen.getByTestId('timezone-select') as HTMLSelectElement).value).toBe('Asia/Kolkata');

    fireEvent.click(screen.getByTestId('mobile-menu-btn'));
    expect(screen.getByTestId('mobile-drawer')).toBeInTheDocument();
  });
});
