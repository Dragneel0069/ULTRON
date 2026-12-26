export type DisplayTimezone = 'UTC' | 'Asia/Kolkata' | 'local';

export const TIMEZONE_OPTIONS: Array<{ value: DisplayTimezone; label: string }> = [
  { value: 'UTC', label: 'UTC' },
  { value: 'Asia/Kolkata', label: 'IST (Asia/Kolkata)' },
  { value: 'local', label: 'Local Browser' },
];

export function resolveTimeZoneId(tz: DisplayTimezone): string | undefined {
  if (tz === 'local') {
    return undefined;
  }
  return tz;
}

export function formatTimestamp(
  isoUtc: string | null | undefined,
  tz: DisplayTimezone,
  includeSeconds = true
): string {
  if (!isoUtc) return '—';
  const date = new Date(isoUtc);
  if (Number.isNaN(date.getTime())) return String(isoUtc);

  try {
    const formatter = new Intl.DateTimeFormat('en-GB', {
      timeZone: resolveTimeZoneId(tz),
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      ...(includeSeconds ? { second: '2-digit' } : {}),
      hour12: false,
    });
    const suffix = tz === 'Asia/Kolkata' ? ' IST' : tz === 'UTC' ? ' UTC' : '';
    return `${formatter.format(date)}${suffix}`;
  } catch {
    return isoUtc;
  }
}

export function formatChartTime(unixSeconds: number, tz: DisplayTimezone): string {
  const date = new Date(unixSeconds * 1000);
  if (Number.isNaN(date.getTime())) return '';
  try {
    return new Intl.DateTimeFormat('en-GB', {
      timeZone: resolveTimeZoneId(tz),
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).format(date);
  } catch {
    return date.toISOString().slice(11, 16);
  }
}
