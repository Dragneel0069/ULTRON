export function formatPrice(price: number | null | undefined, symbol?: string): string {
  if (price === null || price === undefined || !Number.isFinite(price)) return '—';
  const sym = (symbol || '').toUpperCase();
  const decimals = sym.startsWith('XAU') ? 2 : sym.includes('JPY') ? 3 : 5;
  return price.toFixed(decimals);
}

export function formatCurrency(
  amount: number | null | undefined,
  currency = 'USD',
  showSign = false
): string {
  if (amount === null || amount === undefined || !Number.isFinite(amount)) return '—';
  const absFormatted = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Math.abs(amount));

  if (amount < 0) return `-${absFormatted}`;
  if (showSign && amount > 0) return `+${absFormatted}`;
  return absFormatted;
}

export function formatPct(val: number | null | undefined, digits = 2, showSign = false): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '—';
  const sign = showSign && val > 0 ? '+' : '';
  return `${sign}${val.toFixed(digits)}%`;
}

export function formatNumber(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '—';
  return val.toFixed(digits);
}
