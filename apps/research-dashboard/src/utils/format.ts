import type { MetricValue } from '../types/lab';

export function formatMetricValue(
  metric: MetricValue | null | undefined,
  digits = 2,
  suffix = ''
): string {
  if (!metric) return '—';
  if (metric.status !== 'OK' || metric.value === null || !Number.isFinite(metric.value)) {
    return metric.status;
  }
  return `${metric.value.toFixed(digits)}${suffix}`;
}

export function formatPrice(price: number | null | undefined, symbol?: string): string {
  if (price === null || price === undefined || !Number.isFinite(price)) return '—';
  const sym = (symbol || '').toUpperCase();
  const decimals = sym.startsWith('XAU') ? 2 : sym.includes('JPY') ? 3 : 5;
  return price.toFixed(decimals);
}

export function formatCurrency(amount: number | null | undefined, currency = 'USD', showSign = false): string {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) return '—';
  const formatted = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(amount));
  if (amount < 0) return `-${formatted}`;
  if (showSign && amount > 0) return `+${formatted}`;
  return formatted;
}

export function formatPct(val: number | null | undefined, digits = 2, showSign = false): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '—';
  return `${showSign && val > 0 ? '+' : ''}${val.toFixed(digits)}%`;
}
