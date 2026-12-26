import React, { useCallback, useEffect, useState } from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import type { CalendarBlackoutWindow, EconomicCalendarEvent } from '../types/ultron';
import { formatTimestamp } from '../utils/timezone';

export const EconomicCalendarPage: React.FC = () => {
  const { timezone } = useAppContext();
  const [events, setEvents] = useState<EconomicCalendarEvent[]>([]);
  const [blackouts, setBlackouts] = useState<CalendarBlackoutWindow[]>([]);
  const [currencyFilter, setCurrencyFilter] = useState<string>('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadCalendar = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiClient.getCalendarEvents(
        currencyFilter === 'ALL' ? undefined : currencyFilter
      );
      setEvents(res.events);
      setBlackouts(res.blackouts);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load economic calendar',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [currencyFilter]);

  useEffect(() => {
    void loadCalendar();
  }, [loadCalendar]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Economic Calendar &amp; Blackout Windows</h1>
          <p className="text-xs text-slate-400">
            Point-in-time availability timestamps, revision sequence tracking, and high-impact announcement blackouts
          </p>
        </div>

        <div className="flex items-center gap-2">
          <select
            aria-label="Filter calendar by currency"
            value={currencyFilter}
            onChange={(e) => setCurrencyFilter(e.target.value)}
            className="bg-[#111827] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            <option value="ALL">ALL CURRENCIES</option>
            {['USD', 'EUR', 'GBP', 'JPY', 'CHF', 'CAD', 'AUD', 'NZD'].map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void loadCalendar()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadCalendar()}
        />
      )}

      {!loading && !error && (
        <>
          {blackouts.length > 0 && (
            <section className="p-4 rounded-lg bg-amber-950/30 border border-amber-500/40 space-y-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-amber-300">
                <AlertCircle className="w-4 h-4" />
                Active / Scheduled Risk Blackout Windows ({blackouts.length})
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {blackouts.map((b) => (
                  <div
                    key={b.event_id}
                    className="p-2.5 rounded bg-[#0B0F17] border border-amber-500/30 text-xs font-mono"
                  >
                    <span className="text-amber-300 font-bold">[{b.currency}]</span> {b.title}
                    <div className="text-[11px] text-slate-400 mt-1">
                      {formatTimestamp(b.start_utc, timezone)} → {formatTimestamp(b.end_utc, timezone)}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4">
            <h2 className="text-sm font-semibold text-slate-200 mb-3">
              Point-in-Time Economic Events ({events.length})
            </h2>
            {events.length === 0 ? (
              <EmptyState
                title="No Calendar Events"
                description="No economic releases found for the selected currency filter."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="text-slate-400 border-b border-[#1F2937]">
                    <tr>
                      <th className="py-2 pr-3">Release Time</th>
                      <th className="py-2 pr-3">Known At (PIT)</th>
                      <th className="py-2 pr-3">CCY</th>
                      <th className="py-2 pr-3">Impact</th>
                      <th className="py-2 pr-3">Event</th>
                      <th className="py-2 pr-3 text-right">Actual</th>
                      <th className="py-2 pr-3 text-right">Forecast</th>
                      <th className="py-2 pr-3 text-right">Previous</th>
                      <th className="py-2 text-right">Rev</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1F2937] font-mono tabular-nums">
                    {events.map((ev) => (
                      <tr key={`${ev.event_id}-${ev.revision_seq}`}>
                        <td className="py-2 pr-3 text-slate-300">{formatTimestamp(ev.release_time_utc, timezone)}</td>
                        <td className="py-2 pr-3 text-slate-400">{formatTimestamp(ev.available_at_utc, timezone)}</td>
                        <td className="py-2 pr-3 font-semibold text-slate-100">{ev.currency}</td>
                        <td className="py-2 pr-3">
                          <span
                            className={`px-2 py-0.5 rounded text-[11px] border ${
                              ev.impact === 'HIGH'
                                ? 'bg-rose-500/15 text-rose-300 border-rose-500/40'
                                : ev.impact === 'MEDIUM'
                                  ? 'bg-amber-500/15 text-amber-300 border-amber-500/40'
                                  : 'bg-slate-700/40 text-slate-300 border-slate-600'
                            }`}
                          >
                            {ev.impact}
                          </span>
                        </td>
                        <td className="py-2 pr-3 font-sans text-slate-200">{ev.title}</td>
                        <td className="py-2 pr-3 text-right text-slate-100">{ev.actual ?? '—'}</td>
                        <td className="py-2 pr-3 text-right text-slate-400">{ev.forecast ?? '—'}</td>
                        <td className="py-2 pr-3 text-right text-slate-400">
                          {ev.revised_previous ?? ev.previous ?? '—'}
                        </td>
                        <td className="py-2 text-right text-slate-400">r{ev.revision_seq}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
};
