import { test, expect } from '@playwright/test';

const ROUTES = [
  '/',
  '/charts',
  '/intelligence',
  '/ai',
  '/signals',
  '/positions-orders',
  '/risk',
  '/calendar',
  '/journal',
  '/analytics',
  '/health',
  '/settings',
];

const MOCK_GATEWAY = {
  provider: 'mock_deterministic',
  provider_mode: 'mock',
  provider_status: 'ONLINE',
  circuit_breaker: 'CLOSED',
  budget: {
    day_utc: '2026-12-20',
    daily_tokens_used: 0,
    max_daily_tokens: 250000,
    daily_cost_usd: 0,
    max_daily_cost_usd: 5.0,
    run_tokens_used: 0,
    max_tokens_per_run: 16000,
  },
};

test.describe('ULTRON Command Center E2E', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/v1/**', async (route) => {
      const url = route.request().url();
      if (url.includes('/health/ready')) {
        return route.fulfill({
          json: { status: 'ready', core_db: true, lab_db: true, ts_utc: '2026-12-20T10:00:00Z' },
        });
      }
      if (url.includes('/health')) {
        return route.fulfill({
          json: {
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
            llm_gateway: MOCK_GATEWAY,
            approved_manifests: { approved_count: 0, has_live_champion: false, notes: [] },
            data_adapters: [],
            ws_subscribers: { market: 0, signals: 0, orders: 0, system: 0 },
            ts_utc: '2026-12-20T10:00:00Z',
          },
        });
      }
      if (url.includes('/portfolio/equity-curve')) {
        return route.fulfill({ json: { account_id: 'paper-usd-001', points: [], count: 0 } });
      }
      if (url.includes('/portfolio')) {
        return route.fulfill({
          json: {
            account: {
              account_id: 'paper-usd-001',
              adapter_id: 'paper_broker',
              operating_mode: 'PAPER',
              account_currency: 'USD',
              initial_balance: 100000,
              balance: 100250,
              equity: 100250,
              realized_pnl: 250,
              unrealized_pnl: 0,
              margin_used: 0,
              free_margin: 100250,
              leverage: 30,
              reconciliation_required: false,
              updated_at_utc: '2026-12-20T10:00:00Z',
            },
            open_positions_count: 0,
            exposure: {
              total_open_risk_acct: 0,
              total_open_risk_pct: 0,
              total_notional_acct: 0,
              portfolio_leverage: 0,
              currency_risk_pct: {},
              signed_currency_risk_pct: {},
              cluster_risk_pct: {},
            },
          },
        });
      }
      if (url.includes('/risk/limits')) {
        return route.fulfill({
          json: {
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
              updated_at_utc: '2026-12-20T09:00:00Z',
            },
            operating_mode: 'PAPER',
          },
        });
      }
      if (url.includes('/risk/exposure')) {
        return route.fulfill({
          json: {
            account_id: 'paper-usd-001',
            equity_acct: 100250,
            open_positions_count: 0,
            exposure: {
              total_open_risk_acct: 0,
              total_open_risk_pct: 0,
              total_notional_acct: 0,
              portfolio_leverage: 0,
              currency_risk_pct: {},
              signed_currency_risk_pct: {},
              cluster_risk_pct: {},
            },
          },
        });
      }
      if (url.includes('/risk/drawdown')) {
        return route.fulfill({
          json: {
            account_id: 'paper-usd-001',
            balance: 100250,
            equity: 100250,
            peak_equity: 100250,
            drawdown_pct: 0,
            max_drawdown_halt_pct: 8.0,
            realized_pnl: 250,
            unrealized_pnl: 0,
          },
        });
      }
      if (url.includes('/risk/decisions')) {
        return route.fulfill({ json: { decisions: [], count: 0 } });
      }
      if (url.includes('/signals/arbitration')) {
        return route.fulfill({ json: { arbitration: null } });
      }
      if (url.includes('/signals')) {
        return route.fulfill({ json: { signals: [], count: 0 } });
      }
      if (url.includes('/positions')) {
        return route.fulfill({ json: { positions: [], count: 0 } });
      }
      if (url.includes('/orders')) {
        return route.fulfill({ json: { orders: [], count: 0 } });
      }
      if (url.includes('/agents/status')) {
        return route.fulfill({ json: { agent_ids: [], agent_count: 17, gateway: MOCK_GATEWAY } });
      }
      if (url.includes('/agents/runs')) {
        return route.fulfill({ json: { runs: [], count: 0 } });
      }
      if (url.includes('/calendar/events')) {
        return route.fulfill({ json: { events: [], count: 0 } });
      }
      if (url.includes('/calendar/blackouts')) {
        return route.fulfill({ json: { blackouts: [], count: 0 } });
      }
      if (url.includes('/journal')) {
        return route.fulfill({ json: { entries: [], count: 0 } });
      }
      if (url.includes('/market/bars')) {
        return route.fulfill({
          json: { symbol: 'XAUUSD', timeframe: '1h', feed_state: 'REPLAY', bars: [], count: 0 },
        });
      }
      if (url.includes('/intelligence/')) {
        return route.fulfill({ status: 404, json: { detail: 'No bars available' } });
      }
      if (url.includes('/settings')) {
        return route.fulfill({
          json: {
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
            llm_gateway: MOCK_GATEWAY,
            mode_audit_history: [],
          },
        });
      }
      return route.fulfill({ json: {} });
    });
  });

  test('navigates all 12 Command Center routes and toggles Asia/Kolkata timezone', async ({ page }) => {
    for (const r of ROUTES) {
      await page.goto(r);
      await expect(page.locator('h1')).toBeVisible();
    }
    await page.selectOption('[data-testid="timezone-select"]', 'Asia/Kolkata');
    await expect(page.locator('[data-testid="timezone-select"]')).toHaveValue('Asia/Kolkata');
  });

  test('rejects manual order without mandatory Stop Loss', async ({ page }) => {
    await page.goto('/positions-orders');
    await page.click('[data-testid="submit-order-btn"]');
    await expect(page.locator('[data-testid="order-form-error"]')).toContainText(
      'Mandatory protective Stop Loss'
    );
  });
});
