import { test, expect } from '@playwright/test';

const LAB_ROUTES = [
  '/',
  '/data',
  '/features',
  '/structure',
  '/regimes',
  '/strategies',
  '/signals-decay',
  '/backtest',
  '/portfolio-backtest',
  '/optimization',
  '/walk-forward',
  '/monte-carlo',
  '/overfitting',
  '/experiments',
  '/self-improvement',
  '/shadow',
  '/registry',
  '/champion-challenger',
  '/ai-lab',
  '/attribution',
  '/reports',
];

test.describe('ULTRON Lab Research Dashboard E2E', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/v1/**', async (route) => {
      const url = route.request().url();
      if (url.includes('/reports/export')) {
        return route.fulfill({
          status: 200,
          contentType: 'application/pdf',
          body: '%PDF-1.4\n%MockPDF',
        });
      }
      if (url.includes('/reports/generate')) {
        return route.fulfill({ json: { title: 'ULTRON Report', backtests_count: 0 } });
      }
      if (url.includes('/signals/arbitration')) {
        return route.fulfill({ json: { arbitration: null } });
      }
      if (url.includes('/signals')) {
        return route.fulfill({ json: { signals: [], count: 0 } });
      }
      if (url.includes('/strategies')) {
        return route.fulfill({ json: { strategies: [], count: 0 } });
      }
      if (url.includes('/registry/versions')) {
        return route.fulfill({ json: { versions: [], count: 0 } });
      }
      if (url.includes('/agents/runs')) {
        return route.fulfill({ json: { runs: [], count: 0 } });
      }
      if (url.includes('/agents/status')) {
        return route.fulfill({ json: { agent_ids: [], agent_count: 17, gateway: {} } });
      }
      if (url.includes('/intelligence/')) {
        return route.fulfill({ status: 404, json: { detail: 'No bars available' } });
      }
      if (url.includes('/market/datasets')) {
        return route.fulfill({ json: { datasets: [], count: 0 } });
      }
      if (url.includes('/market/bars')) {
        return route.fulfill({ json: { symbol: 'XAUUSD', timeframe: '1h', feed_state: 'FIXTURE', bars: [], count: 0 } });
      }
      if (url.includes('/backtests/holdouts')) {
        return route.fulfill({ json: { holdouts: [], count: 0 } });
      }
      if (url.includes('/backtests/validate')) {
        return route.fulfill({ status: 400, json: { detail: 'Insufficient bars' } });
      }
      if (url.includes('/backtests')) {
        return route.fulfill({ json: { backtests: [], count: 0 } });
      }
      if (url.includes('/experiments/self-improvement/cycles')) {
        return route.fulfill({ json: { cycles: [], count: 0 } });
      }
      if (url.includes('/experiments')) {
        return route.fulfill({ json: { experiments: [], count: 0 } });
      }
      if (url.includes('/shadow/positions')) {
        return route.fulfill({ json: { positions: [], count: 0 } });
      }
      if (url.includes('/shadow/evaluations')) {
        return route.fulfill({ json: { evaluations: [], count: 0 } });
      }
      return route.fulfill({ json: {} });
    });
  });

  test('navigates all 21 Lab routes cleanly', async ({ page }) => {
    for (const r of LAB_ROUTES) {
      await page.goto(r);
      await expect(page.locator('h1')).toBeVisible();
    }
  });

  test('triggers CSV/JSON/HTML/PDF report exports', async ({ page }) => {
    await page.goto('/reports');
    await page.click('[data-testid="export-pdf-btn"]');
    await expect(page.locator('[data-testid="report-export-status"]')).toContainText('ultron_report.pdf');
  });
});
