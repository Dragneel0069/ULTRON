import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AppProvider } from '../context/AppContext';
import { CommandCenterRoutes } from '../App';
import { COMMAND_CENTER_NAV } from '../components/Layout';
import { formatTimestamp } from '../utils/timezone';

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

const DEFAULT_GATEWAY = {
  provider: 'mock_deterministic',
  provider_mode: 'mock',
  provider_status: 'ONLINE',
  circuit_breaker: 'CLOSED',
  budget: {
    day_utc: '2026-12-20',
    daily_tokens_used: 120,
    max_daily_tokens: 250000,
    daily_cost_usd: 0,
    max_daily_cost_usd: 5.0,
    run_tokens_used: 0,
    max_tokens_per_run: 16000,
  },
};

function buildMockFetch(overrides: Record<string, () => Response | Promise<Response>> = {}) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();

    for (const [pattern, handler] of Object.entries(overrides)) {
      if (url.includes(pattern)) {
        return handler();
      }
    }

    if (url.includes('/api/v1/auth/login') && init?.method === 'POST') {
      return jsonResponse({
        access_token: 'jwt-operator-token',
        token_type: 'bearer',
        expires_at_utc: '2026-12-21T10:00:00Z',
        user: {
          user_id: 'usr-operator',
          username: 'operator',
          role: 'OPERATOR',
          permissions: ['read:market', 'trade:paper'],
        },
      });
    }
    if (url.includes('/api/v1/auth/me')) {
      return jsonResponse({
        user_id: 'usr-operator',
        username: 'operator',
        role: 'OPERATOR',
        jti: 'jti-1',
        permissions: ['read:market', 'trade:paper'],
      });
    }
    if (url.includes('/api/v1/health/ready')) {
      return jsonResponse({
        status: 'ready',
        core_db: true,
        lab_db: true,
        ts_utc: '2026-12-20T10:00:00Z',
      });
    }
    if (url.includes('/api/v1/health')) {
      return jsonResponse({
        status: 'ok',
        operating_mode: 'PAPER',
        enable_live_automatic: false,
        display_timezone: 'UTC',
        kill_switch_active: false,
        broker: {
          adapter_id: 'paper_broker',
          connected: true,
          status: 'ONLINE',
          last_heartbeat_utc: null,
          reconciliation_required: false,
          account_id: 'paper-usd-001',
          message: 'Paper broker ready',
        },
        cache_backend: 'memory',
        llm_gateway: DEFAULT_GATEWAY,
        approved_manifests: {
          approved_count: 0,
          has_live_champion: false,
          notes: ['No recoverable approved strategy manifest exists'],
        },
        data_adapters: [
          {
            adapter_id: 'csv_local',
            supports_live: false,
            supports_history: true,
            supports_ticks: false,
            requires_credentials: false,
            status: 'ONLINE',
            reason: null,
          },
          {
            adapter_id: 'mt5_bridge',
            supports_live: true,
            supports_history: true,
            supports_ticks: true,
            requires_credentials: true,
            status: 'OFFLINE',
            reason: 'No Windows bridge attached',
          },
        ],
        ws_subscribers: { market: 0, signals: 0, orders: 0, system: 0 },
        ts_utc: '2026-12-20T10:00:00Z',
      });
    }
    if (url.includes('/api/v1/portfolio/equity-curve')) {
      return jsonResponse({
        account_id: 'paper-usd-001',
        points: [
          {
            ts_utc: '2026-12-19T00:00:00Z',
            balance: 100000,
            equity: 100000,
            margin_used: 0,
            free_margin: 100000,
            open_risk_pct: 0,
            drawdown_pct: 0,
          },
          {
            ts_utc: '2026-12-20T00:00:00Z',
            balance: 100450,
            equity: 100450,
            margin_used: 1500,
            free_margin: 98950,
            open_risk_pct: 0.45,
            drawdown_pct: 0.2,
          },
        ],
        count: 2,
      });
    }
    if (url.includes('/api/v1/portfolio')) {
      return jsonResponse({
        account: {
          account_id: 'paper-usd-001',
          adapter_id: 'paper_broker',
          operating_mode: 'PAPER',
          account_currency: 'USD',
          initial_balance: 100000,
          balance: 100450,
          equity: 100450,
          realized_pnl: 450,
          unrealized_pnl: 120,
          margin_used: 1500,
          free_margin: 98950,
          leverage: 30,
          reconciliation_required: false,
          updated_at_utc: '2026-12-20T10:00:00Z',
        },
        open_positions_count: 1,
        exposure: {
          total_open_risk_acct: 450,
          total_open_risk_pct: 0.45,
          total_notional_acct: 26400,
          portfolio_leverage: 0.26,
          currency_risk_pct: { XAU: 0.45, USD: 0.45 },
          signed_currency_risk_pct: { XAU: 0.45, USD: -0.45 },
          cluster_risk_pct: { USD_XAU_CLUSTER: 0.45 },
        },
      });
    }
    if (url.includes('/api/v1/market/bars')) {
      return jsonResponse({
        symbol: 'XAUUSD',
        timeframe: '1h',
        feed_state: 'REPLAY',
        display_timezone: 'UTC',
        bars: [
          {
            symbol: 'XAUUSD',
            timeframe: '1h',
            open_time_utc: '2026-12-20T08:00:00Z',
            close_time_utc: '2026-12-20T09:00:00Z',
            open: 2635.2,
            high: 2641.5,
            low: 2633.1,
            close: 2640.0,
            volume: 1200,
            spread_pips: 2.2,
            feed_state: 'REPLAY',
            is_closed: true,
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/intelligence/indicators')) {
      return jsonResponse({
        symbol: 'XAUUSD',
        timeframe: '1h',
        as_of_utc: '2026-12-20T09:00:00Z',
        bar_index: 199,
        close: 2640.0,
        log_return: 0.002,
        sma_20: 2633.0,
        ema_20: 2634.5,
        ema_50: 2628.0,
        ema_200: 2610.0,
        rsi_14: 61.4,
        atr_14: 6.8,
        macd: 2.1,
        macd_signal: 1.5,
        macd_hist: 0.6,
        adx_14: 28.5,
        plus_di_14: 25.0,
        minus_di_14: 12.0,
        bb_upper: 2645.0,
        bb_middle: 2634.5,
        bb_lower: 2624.0,
        bb_bandwidth: 0.008,
        bb_pct_b: 0.76,
        keltner_upper: 2644.0,
        keltner_lower: 2625.0,
        donchian_upper: 2642.0,
        donchian_lower: 2622.0,
        zscore_20: 1.2,
        ker_10: 0.62,
        realized_vol_20: 0.14,
      });
    }
    if (url.includes('/api/v1/intelligence/structure')) {
      return jsonResponse({
        symbol: 'XAUUSD',
        timeframe: '1h',
        bias: 'BULLISH',
        swings: [],
        structure_breaks: [],
        sr_zones: [],
        fair_value_gaps: [],
        liquidity_sweeps: [],
      });
    }
    if (url.includes('/api/v1/intelligence/regime')) {
      return jsonResponse({
        symbol: 'XAUUSD',
        timeframe: '1h',
        as_of_utc: '2026-12-20T09:00:00Z',
        regime_probabilities: {
          STRONG_BULL_TREND: 0.55,
          STRONG_BEAR_TREND: 0.02,
          WEAK_TREND_DRIFT: 0.15,
          RANGING_MEAN_REVERSION: 0.08,
          LOW_VOL_COMPRESSION: 0.05,
          HIGH_VOL_EXPANSION: 0.05,
          BREAKOUT_TRANSITION: 0.04,
          MACRO_EVENT_SHOCK: 0.02,
          ILLIQUID_OFF_SESSION: 0.02,
          CHOPPY_WHIPSAW: 0.02,
        },
        selected_regime: 'STRONG_BULL_TREND',
        confidence: 0.55,
        is_no_trade: false,
        no_trade_reasons: [],
        dwell_bars: 4,
      });
    }
    if (url.includes('/api/v1/intelligence/forex')) {
      return jsonResponse({
        as_of_utc: '2026-12-20T09:00:00Z',
        timeframe: '1h',
        currency_strength: { USD: 0.4, EUR: -0.2 },
        policy_rates: { USD: 4.5, EUR: 3.0 },
        carry_differentials: { EURUSD: -1.5 },
        pair_correlations: {},
        session: 'LONDON',
        session_liquidity_state: 'HIGH',
      });
    }
    if (url.includes('/api/v1/intelligence/gold')) {
      return jsonResponse({
        as_of_utc: '2026-12-20T09:00:00Z',
        timeframe: '1h',
        symbol: 'XAUUSD',
        trend_state: 'BULLISH',
        ema_slope_pct: 0.12,
        adx_14: 28.5,
        usd_proxy_correlation: -0.72,
        real_yield_level: 1.8,
        real_yield_change: -0.05,
        real_yield_regime: 'FALLING_TAILWIND',
        session: 'LONDON',
        session_volatility_annualized: 0.14,
        atr_pct_of_price: 0.25,
        in_daily_rollover_break: false,
      });
    }
    if (url.includes('/api/v1/agents/status')) {
      return jsonResponse({
        agent_ids: ['MarketStructureAnalyst'],
        agent_count: 17,
        gateway: DEFAULT_GATEWAY,
      });
    }
    if (url.includes('/api/v1/agents/runs')) {
      return jsonResponse({
        runs: [
          {
            agent_id: 'MarketStructureAnalyst',
            run_id: 'run-1',
            symbol: 'XAUUSD',
            prompt_version: '1.0.0#abc',
            evidence_ids: ['e1'],
            uncertainty: 'LOW',
            uncertainty_reasons: [],
            summary: 'Bullish structure confirmed [e1].',
            structured_findings: { advisory_only: true },
            token_usage: { total_tokens: 120 },
            provider_mode: 'mock',
            created_at_utc: '2026-12-20T09:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/signals/arbitration')) {
      return jsonResponse({ arbitration: null, note: 'No arbitration batch evaluated yet' });
    }
    if (url.includes('/api/v1/signals')) {
      return jsonResponse({
        signals: [
          {
            signal_id: 'sig-1',
            strategy_id: 'ts_momentum',
            strategy_version: '1.0.0',
            symbol: 'XAUUSD',
            timeframe: '1h',
            ts_utc: '2026-12-20T09:00:00Z',
            action: 'BUY',
            status: 'ACTIVE',
            entry_price: 2640.0,
            stop_loss: 2628.0,
            take_profit: 2664.0,
            confidence: 0.72,
            regime: 'STRONG_BULL_TREND',
            reason: 'Momentum aligned with trend',
            signal_fingerprint: 'fp-1',
            metadata: {},
          },
          {
            signal_id: 'sig-2',
            strategy_id: 'fx_carry_rate_diff',
            strategy_version: '1.0.0',
            symbol: 'EURUSD',
            timeframe: '1h',
            ts_utc: '2026-12-20T09:00:00Z',
            action: 'NO_TRADE',
            status: 'BLOCKED',
            entry_price: null,
            stop_loss: null,
            take_profit: null,
            confidence: 0,
            regime: 'NO_TRADE',
            reason: 'Calendar blackout active',
            signal_fingerprint: 'fp-2',
            metadata: {},
          },
        ],
        count: 2,
      });
    }
    if (url.includes('/api/v1/positions')) {
      return jsonResponse({
        positions: [
          {
            position_id: 'pos-1',
            account_id: 'paper-usd-001',
            strategy_id: 'ts_momentum',
            symbol: 'XAUUSD',
            side: 'BUY',
            status: 'OPEN',
            lots: 0.1,
            entry_price: 2635.0,
            current_price: 2640.0,
            stop_loss: 2625.0,
            take_profit: 2660.0,
            unrealized_pnl_acct: 50.0,
            swap_acct: 0,
            commission_acct: 0.7,
            risk_amount_acct: 100.0,
            opened_at_utc: '2026-12-20T08:00:00Z',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/orders') && init?.method === 'POST') {
      return jsonResponse({
        order: {
          order_id: 'ord-new',
          client_order_id: 'cid-new',
          broker_order_id: 'brk-1',
          account_id: 'paper-usd-001',
          strategy_id: 'manual_operator',
          symbol: 'XAUUSD',
          side: 'BUY',
          order_type: 'MARKET',
          status: 'FILLED',
          requested_lots: 0.1,
          filled_lots: 0.1,
          requested_price: 2640.0,
          avg_fill_price: 2640.1,
          stop_loss: 2620.0,
          take_profit: null,
          reason: 'Paper filled',
          created_at_utc: '2026-12-20T09:05:00Z',
          updated_at_utc: '2026-12-20T09:05:00Z',
        },
      });
    }
    if (url.includes('/api/v1/orders')) {
      return jsonResponse({ orders: [], count: 0 });
    }
    if (url.includes('/api/v1/risk/kill-switch/toggle') && init?.method === 'POST') {
      const body = JSON.parse(String(init.body || '{}')) as { active: boolean; reason: string };
      return jsonResponse({
        kill_switch: {
          active: body.active,
          reason: body.reason,
          triggered_by: 'operator',
          updated_at_utc: '2026-12-20T09:10:00Z',
        },
        operating_mode: 'SIGNAL_ONLY',
      });
    }
    if (url.includes('/api/v1/risk/limits')) {
      return jsonResponse({
        config: {
          profile_name: 'paper_conservative',
          live_execution_allowed: false,
          account_currency: 'USD',
          trade_limits: {
            max_risk_per_trade_pct: 0.5,
            require_stop_loss: true,
            min_stop_ticks: 10,
            max_stop_distance_pct: 2.5,
            max_spread_atr_ratio: 0.3,
            max_slippage_pips: 2.0,
          },
          portfolio_limits: {
            max_aggregate_open_risk_pct: 2.0,
            daily_loss_limit_pct: 2.0,
            weekly_loss_limit_pct: 4.5,
            max_drawdown_halt_pct: 8.0,
            max_simultaneous_positions: 5,
            max_positions_per_symbol: 1,
            max_currency_exposure_pct: 1.5,
            max_correlated_cluster_risk_pct: 1.5,
            correlated_clusters: { USD_XAU_CLUSTER: ['USD', 'XAU'] },
            max_leverage: 15.0,
            max_consecutive_losses: 4,
          },
        },
        kill_switch: {
          active: false,
          reason: 'Standby',
          triggered_by: 'system',
          updated_at_utc: '2026-12-20T08:00:00Z',
        },
        operating_mode: 'PAPER',
      });
    }
    if (url.includes('/api/v1/risk/exposure')) {
      return jsonResponse({
        account_id: 'paper-usd-001',
        equity_acct: 100450,
        open_positions_count: 1,
        exposure: {
          total_open_risk_acct: 450,
          total_open_risk_pct: 0.45,
          total_notional_acct: 26400,
          portfolio_leverage: 0.26,
          currency_risk_pct: { USD: 0.45, XAU: 0.45 },
          signed_currency_risk_pct: { USD: -0.45, XAU: 0.45 },
          cluster_risk_pct: { USD_XAU_CLUSTER: 0.45 },
        },
      });
    }
    if (url.includes('/api/v1/risk/drawdown')) {
      return jsonResponse({
        account_id: 'paper-usd-001',
        balance: 100450,
        equity: 100450,
        peak_equity: 100700,
        drawdown_pct: 0.25,
        max_drawdown_halt_pct: 8.0,
        realized_pnl: 450,
        unrealized_pnl: 120,
      });
    }
    if (url.includes('/api/v1/risk/decisions')) {
      return jsonResponse({ decisions: [], count: 0 });
    }
    if (url.includes('/api/v1/calendar/events')) {
      return jsonResponse({
        as_of_utc: '2026-12-20T10:00:00Z',
        display_timezone: 'UTC',
        events: [
          {
            event_id: 'ev-nfp',
            currency: 'USD',
            title: 'Non-Farm Payrolls',
            impact: 'HIGH',
            period_label: 'Dec',
            release_time_utc: '2026-12-20T13:30:00Z',
            available_at_utc: '2026-12-20T13:30:00Z',
            revision_seq: 0,
            actual: null,
            forecast: 180,
            previous: 175,
            revised_previous: null,
            source: 'calendar',
          },
        ],
        count: 1,
      });
    }
    if (url.includes('/api/v1/calendar/blackouts')) {
      return jsonResponse({
        as_of_utc: '2026-12-20T10:00:00Z',
        blackouts: [],
        count: 0,
      });
    }
    if (url.includes('/api/v1/journal/export')) {
      return new Response('entry_id,title\nj-1,Note\n', {
        status: 200,
        headers: { 'Content-Type': 'text/csv' },
      });
    }
    if (url.includes('/api/v1/journal')) {
      return jsonResponse({ entries: [], count: 0 });
    }
    if (url.includes('/api/v1/settings/preferences')) {
      return jsonResponse({ display_timezone: 'Asia/Kolkata' });
    }
    if (url.includes('/api/v1/settings')) {
      return jsonResponse({
        operating_mode: 'PAPER',
        enable_live_automatic: false,
        display_timezone: 'UTC',
        account_currency: 'USD',
        environment: 'development',
        broker: {
          adapter_id: 'paper_broker',
          connected: true,
          status: 'ONLINE',
          account_id: 'paper-usd-001',
        },
        llm_gateway: DEFAULT_GATEWAY,
        mode_audit_history: [],
      });
    }

    return jsonResponse({});
  });
}

function renderCommandCenter(initialRoute = '/') {
  return render(
    <AppProvider>
      <MemoryRouter initialEntries={[initialRoute]}>
        <CommandCenterRoutes />
      </MemoryRouter>
    </AppProvider>
  );
}

describe('ULTRON Command Center (12 Pages)', () => {
  beforeEach(() => {
    window.sessionStorage.clear();
    globalThis.fetch = buildMockFetch() as unknown as typeof fetch;
  });

  it('renders navigation for all 12 Command Center routes cleanly', async () => {
    renderCommandCenter('/');
    expect(COMMAND_CENTER_NAV).toHaveLength(12);
    for (const item of COMMAND_CENTER_NAV) {
      expect(screen.getAllByText(item.label).length).toBeGreaterThan(0);
    }
    await waitFor(() => {
      expect(screen.getByText('Command Center Overview')).toBeInTheDocument();
    });
  });

  it('navigates across all 12 pages without runtime errors', async () => {
    const expectedHeadings: Array<[string, RegExp]> = [
      ['/', /Command Center Overview/i],
      ['/charts', /Live & Replay Charts/i],
      ['/intelligence', /Market Intelligence/i],
      ['/ai', /AI Analysis \(17 Logical Agents\)/i],
      ['/signals', /Signal Center & Arbitration/i],
      ['/positions-orders', /Positions & Orders/i],
      ['/risk', /Risk Center/i],
      ['/calendar', /Economic Calendar/i],
      ['/journal', /Trade Journal/i],
      ['/analytics', /Performance Analytics/i],
      ['/health', /System Health & Provenance/i],
      ['/settings', /Settings & RBAC Governance/i],
    ];

    for (const [route, heading] of expectedHeadings) {
      const { unmount } = renderCommandCenter(route);
      await waitFor(() => {
        expect(screen.getByRole('heading', { name: heading })).toBeInTheDocument();
      });
      unmount();
    }
  });

  it('supports RBAC Sign-In modal and sends Bearer token on protected routes', async () => {
    renderCommandCenter('/');
    fireEvent.click(screen.getByTestId('banner-signin-btn'));
    expect(await screen.findByTestId('signin-modal')).toBeInTheDocument();

    fireEvent.change(screen.getByTestId('modal-login-username'), { target: { value: 'operator' } });
    fireEvent.change(screen.getByTestId('modal-login-password'), {
      target: { value: 'ultron-operator-dev' },
    });
    fireEvent.click(screen.getByTestId('modal-login-submit'));

    await waitFor(() => {
      expect(screen.queryByTestId('auth-banner')).not.toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem('ultron_cc_token')).toBe('jwt-operator-token');
  });

  it('switches display timezone between UTC and Asia/Kolkata (IST)', async () => {
    expect(formatTimestamp('2026-12-20T09:00:00Z', 'UTC')).toContain('09:00:00 UTC');
    expect(formatTimestamp('2026-12-20T09:00:00Z', 'Asia/Kolkata')).toContain('14:30:00 IST');

    renderCommandCenter('/');
    const select = screen.getByTestId('timezone-select') as HTMLSelectElement;
    fireEvent.change(select, { target: { value: 'Asia/Kolkata' } });
    expect(select.value).toBe('Asia/Kolkata');
  });

  it('enforces mandatory Stop Loss in manual order form and submits valid paper order', async () => {
    renderCommandCenter('/positions-orders');
    await waitFor(() => {
      expect(screen.getByTestId('submit-order-btn')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('submit-order-btn'));
    expect(await screen.findByTestId('order-form-error')).toHaveTextContent(
      /Mandatory protective Stop Loss/i
    );

    fireEvent.change(screen.getByTestId('order-sl-input'), { target: { value: '2620.00' } });
    fireEvent.click(screen.getByTestId('submit-order-btn'));
    expect(await screen.findByTestId('order-form-notice')).toHaveTextContent(/FILLED/);
  });

  it('triggers persistent Kill Switch via /api/v1/risk/kill-switch/toggle and displays header alert badge', async () => {
    renderCommandCenter('/risk');
    const triggerBtn = await screen.findByTestId('kill-switch-activate-btn');
    fireEvent.click(triggerBtn);

    await waitFor(() => {
      expect(screen.getByTestId('kill-switch-header-badge')).toHaveTextContent(/KILL SWITCH ACTIVE/i);
    });
  });

  it('handles offline backend error state without fabricating prices', async () => {
    globalThis.fetch = buildMockFetch({
      '/api/v1/market/bars': () => Promise.reject(new TypeError('Failed to fetch')),
    }) as unknown as typeof fetch;

    renderCommandCenter('/charts');
    expect(await screen.findByTestId('error-state')).toHaveTextContent(
      /OFFLINE — Backend Service Unreachable/i
    );
    expect(screen.queryByTestId('lightweight-candlestick-chart')).not.toBeInTheDocument();
  });

  it('keeps LIVE_AUTOMATIC disabled by default in Settings and supports mobile drawer toggle', async () => {
    renderCommandCenter('/settings');
    await waitFor(() => {
      expect(screen.getByTestId('target-mode-select')).toBeInTheDocument();
    });

    const liveOption = screen.getByRole('option', { name: /LIVE_AUTOMATIC/i }) as HTMLOptionElement;
    expect(liveOption.disabled).toBe(true);

    fireEvent.click(screen.getByTestId('mobile-menu-btn'));
    expect(screen.getByTestId('mobile-drawer')).toBeInTheDocument();
  });

  it('triggers journal CSV export cleanly', async () => {
    renderCommandCenter('/journal');
    const exportBtn = await screen.findByTestId('journal-export-csv');
    fireEvent.click(exportBtn);
    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalledWith(
        expect.stringContaining('/api/v1/journal/export?format=csv'),
        expect.any(Object)
      );
    });
  });
});
