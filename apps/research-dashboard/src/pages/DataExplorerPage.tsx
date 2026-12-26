import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, XCircle } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { LabCandlestickChart } from '../components/LabChart';
import { LabEmptyState, LabErrorState, LabLoadingState } from '../components/LabStateViews';
import type { Bar, DataQualityReport, DatasetManifest } from '../types/lab';
import { formatTimestamp } from '../utils/timezone';

export const DataExplorerPage: React.FC = () => {
  const { timezone } = useLabContext();
  const [datasets, setDatasets] = useState<DatasetManifest[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [quality, setQuality] = useState<DataQualityReport | null>(null);
  const [bars, setBars] = useState<Bar[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const loadDatasets = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await labApi.getDatasets();
      setDatasets(list);
      if (list.length > 0 && !selectedId) {
        setSelectedId(list[0].dataset_id);
      }
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load datasets',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, [selectedId]);

  useEffect(() => {
    void loadDatasets();
  }, [loadDatasets]);

  useEffect(() => {
    if (!selectedId) return;
    const ds = datasets.find((d) => d.dataset_id === selectedId);
    if (!ds) return;
    void labApi
      .getDatasetQuality(selectedId)
      .then((q) => setQuality(q))
      .catch(() => setQuality(null));
    void labApi
      .getBars(ds.symbol, ds.timeframe, 150)
      .then((res) => setBars(res.bars ?? []))
      .catch(() => setBars([]));
  }, [datasets, selectedId]);

  const selectedDataset = datasets.find((d) => d.dataset_id === selectedId) ?? null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-100">Data Explorer &amp; Quality Audit</h1>
          <p className="text-xs text-slate-400">
            Versioned CSV/Parquet dataset manifests, SHA-256 provenance, missing/duplicate/outlier checks (/api/v1/market/datasets*)
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadDatasets()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded bg-[#111827] border border-[#1F2937] hover:bg-[#161E2E]"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
      </div>

      {loading && <LabLoadingState />}
      {!loading && error && (
        <LabErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadDatasets()}
        />
      )}
      {!loading && !error && datasets.length === 0 && (
        <LabEmptyState
          title="No Versioned Datasets Found"
          description="Run scripts/seed_fixtures.py to generate deterministic FX & Gold CSV/Parquet datasets."
        />
      )}

      {!loading && !error && datasets.length > 0 && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-2">
            <h2 className="text-sm font-semibold text-slate-200 mb-2">
              Registered Datasets ({datasets.length})
            </h2>
            {datasets.map((ds) => (
              <button
                key={ds.dataset_id}
                type="button"
                onClick={() => setSelectedId(ds.dataset_id)}
                className={`w-full text-left p-2.5 rounded border text-xs transition-colors ${
                  selectedId === ds.dataset_id
                    ? 'bg-violet-600/20 border-violet-500/40 text-slate-100'
                    : 'bg-[#0B0F17] border-[#1F2937] text-slate-300 hover:bg-[#161E2E]'
                }`}
              >
                <div className="flex justify-between font-mono font-semibold">
                  <span>
                    {ds.symbol} · {ds.timeframe}
                  </span>
                  <span className="text-slate-400">{ds.row_count} rows</span>
                </div>
                <div className="text-[11px] font-mono text-slate-400 mt-0.5">
                  v{ds.version} · {ds.source_adapter} · {ds.sha256.slice(0, 10)}…
                </div>
              </button>
            ))}
          </section>

          <section className="lg:col-span-2 space-y-4">
            {quality && (
              <div className="bg-[#111827] border border-[#1F2937] rounded-lg p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-200">
                    Quality Audit: {quality.symbol} ({quality.timeframe})
                  </h2>
                  <span
                    className={`inline-flex items-center gap-1 px-2 py-0.5 text-xs font-mono rounded border ${
                      quality.passed
                        ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
                        : 'bg-rose-500/15 text-rose-300 border-rose-500/40'
                    }`}
                  >
                    {quality.passed ? <CheckCircle2 className="w-3.5 h-3.5" /> : <XCircle className="w-3.5 h-3.5" />}
                    {quality.passed ? 'PASSED' : 'FAILED'}
                  </span>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs font-mono tabular-nums">
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Missing</span>
                    <strong>{quality.missing_bars}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Duplicates</span>
                    <strong>{quality.duplicate_bars}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Non-Mono</span>
                    <strong>{quality.non_monotonic_count}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Invalid OHLC</span>
                    <strong>{quality.invalid_ohlc_count}</strong>
                  </div>
                  <div className="p-2 rounded bg-[#0B0F17] border border-[#1F2937]">
                    <span className="text-slate-400 block">Outliers</span>
                    <strong>{quality.outlier_count}</strong>
                  </div>
                </div>
                {selectedDataset && (
                  <p className="text-[11px] font-mono text-slate-400">
                    Range: {formatTimestamp(selectedDataset.start_utc, timezone)} →{' '}
                    {formatTimestamp(selectedDataset.end_utc, timezone)}
                  </p>
                )}
              </div>
            )}

            {selectedDataset && bars.length > 0 && (
              <LabCandlestickChart
                symbol={selectedDataset.symbol}
                bars={bars}
                timezone={timezone}
              />
            )}
          </section>
        </div>
      )}
    </div>
  );
};
