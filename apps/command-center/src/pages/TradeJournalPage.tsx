import React, { useCallback, useEffect, useState } from 'react';
import { Download, Plus, RefreshCw, Trash2 } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { EmptyState, ErrorState, LoadingState } from '../components/StateViews';
import { CLOSED_UNIVERSE_SYMBOLS, type JournalEntry } from '../types/ultron';
import { formatCurrency } from '../utils/format';
import { formatTimestamp } from '../utils/timezone';

export const TradeJournalPage: React.FC = () => {
  const { timezone } = useAppContext();
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  // Create form
  const [symbol, setSymbol] = useState<string>('XAUUSD');
  const [category, setCategory] = useState<string>('POST_TRADE_REVIEW');
  const [title, setTitle] = useState<string>('');
  const [body, setBody] = useState<string>('');
  const [tagsInput, setTagsInput] = useState<string>('london_session, discipline');
  const [saving, setSaving] = useState(false);

  // Edit inline state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editBody, setEditBody] = useState<string>('');

  const loadJournal = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.getJournalEntries();
      setEntries(data);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load trade journal',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadJournal();
  }, [loadJournal]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !body.trim()) return;
    setSaving(true);
    try {
      await apiClient.createJournalEntry({
        symbol,
        category,
        title: title.trim(),
        body: body.trim(),
        tags: tagsInput
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
      });
      setTitle('');
      setBody('');
      await loadJournal();
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to save journal entry',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setSaving(false);
    }
  };

  const handleSaveEdit = async (entryId: string) => {
    try {
      await apiClient.updateJournalEntry(entryId, { body: editBody });
      setEditingId(null);
      await loadJournal();
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to update entry',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  const handleDelete = async (entryId: string) => {
    try {
      await apiClient.deleteJournalEntry(entryId);
      await loadJournal();
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to delete entry',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  const handleExport = async (format: 'csv' | 'json') => {
    try {
      const blob = await apiClient.exportJournal(format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `ultron-trade-journal.${format}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : `Failed to export ${format.toUpperCase()}`,
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Trade Journal &amp; Post-Trade Review</h1>
          <p className="text-xs text-slate-400">
            Persistent execution annotations, behavioral tags, and CSV/JSON export
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="journal-export-csv"
            onClick={() => void handleExport('csv')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <Download className="w-3.5 h-3.5" />
            Export CSV
          </button>
          <button
            type="button"
            data-testid="journal-export-json"
            onClick={() => void handleExport('json')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <Download className="w-3.5 h-3.5" />
            Export JSON
          </button>
          <button
            type="button"
            onClick={() => void loadJournal()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {/* New Journal Entry Form */}
      <form
        onSubmit={(e) => void handleCreate(e)}
        className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3"
      >
        <h2 className="text-sm font-semibold text-slate-200">New Journal / Review Note</h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <select
            aria-label="Journal symbol"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            {CLOSED_UNIVERSE_SYMBOLS.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
          <select
            aria-label="Journal category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs font-mono"
          >
            <option value="POST_TRADE_REVIEW">POST_TRADE_REVIEW</option>
            <option value="TRADE_NOTE">TRADE_NOTE</option>
            <option value="REGIME_OBSERVATION">REGIME_OBSERVATION</option>
            <option value="RISK_INCIDENT">RISK_INCIDENT</option>
          </select>
          <input
            type="text"
            aria-label="Journal tags"
            placeholder="Tags (comma-separated)"
            value={tagsInput}
            onChange={(e) => setTagsInput(e.target.value)}
            className="bg-[#0B0F17] border border-[#1F2937] rounded px-2.5 py-1.5 text-xs"
          />
        </div>
        <input
          type="text"
          data-testid="journal-title-input"
          placeholder="Entry title (e.g. XAUUSD London sweep execution review)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          required
          className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 text-xs"
        />
        <textarea
          data-testid="journal-body-input"
          rows={3}
          placeholder="Observations, rule adherence, slippage notes, and follow-up actions..."
          value={body}
          onChange={(e) => setBody(e.target.value)}
          required
          className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-2 text-xs"
        />
        <button
          type="submit"
          data-testid="journal-submit-btn"
          disabled={saving}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded bg-blue-600 hover:bg-blue-500 text-white disabled:opacity-50"
        >
          <Plus className="w-3.5 h-3.5" />
          {saving ? 'Saving...' : 'Add Journal Entry'}
        </button>
      </form>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadJournal()}
        />
      )}

      {!loading && !error && entries.length === 0 && (
        <EmptyState title="No Journal Entries" description="Create a post-trade review note above." />
      )}

      {!loading && !error && entries.length > 0 && (
        <div className="space-y-3">
          {entries.map((entry) => (
            <article
              key={entry.entry_id}
              className="p-4 rounded-lg bg-[#111827] border border-[#1F2937] space-y-2"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-blue-500/15 text-blue-300 border border-blue-500/30 text-[11px] font-mono">
                    {entry.symbol || 'PORTFOLIO'}
                  </span>
                  <span className="text-[11px] font-mono text-slate-400">{entry.category}</span>
                  <h3 className="text-sm font-semibold text-slate-100">{entry.title}</h3>
                </div>
                <div className="flex items-center gap-3">
                  {entry.realized_pnl_acct !== null && (
                    <span
                      className={`text-xs font-mono tabular-nums ${
                        entry.realized_pnl_acct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                      }`}
                    >
                      {formatCurrency(entry.realized_pnl_acct, 'USD', true)}
                    </span>
                  )}
                  <span className="text-[11px] font-mono text-slate-400">
                    {formatTimestamp(entry.created_at_utc, timezone)}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingId(entry.entry_id);
                      setEditBody(entry.body);
                    }}
                    className="text-xs text-blue-400 hover:underline"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete ${entry.title}`}
                    onClick={() => void handleDelete(entry.entry_id)}
                    className="text-rose-400 hover:text-rose-300"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {editingId === entry.entry_id ? (
                <div className="space-y-2">
                  <textarea
                    rows={3}
                    value={editBody}
                    onChange={(e) => setEditBody(e.target.value)}
                    className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-2 text-xs"
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => void handleSaveEdit(entry.entry_id)}
                      className="px-2.5 py-1 text-xs rounded bg-emerald-600 text-white"
                    >
                      Save
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingId(null)}
                      className="px-2.5 py-1 text-xs rounded bg-slate-700 text-slate-200"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <p className="text-xs text-slate-300 whitespace-pre-wrap">{entry.body}</p>
              )}

              {entry.tags.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {entry.tags.map((t) => (
                    <span
                      key={t}
                      className="px-1.5 py-0.5 rounded bg-[#0B0F17] border border-[#1F2937] text-[10px] font-mono text-slate-400"
                    >
                      #{t}
                    </span>
                  ))}
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
