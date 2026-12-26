import React, { useState } from 'react';
import { Download, FileText } from 'lucide-react';
import { LabApiError, labApi } from '../api/labClient';
import { LabErrorState } from '../components/LabStateViews';
import type { ReportRequest } from '../types/lab';

export const ResearchReportsPage: React.FC = () => {
  const [includeBacktests, setIncludeBacktests] = useState<boolean>(true);
  const [includeRegistry, setIncludeRegistry] = useState<boolean>(true);
  const [title, setTitle] = useState<string>('ULTRON Quantitative Research Report');
  const [exporting, setExporting] = useState<string | null>(null);
  const [previewJson, setPreviewJson] = useState<Record<string, unknown> | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);

  const handleGeneratePreview = async () => {
    setStatusMessage(null);
    setError(null);
    try {
      const data = await labApi.generateReportJson({
        title: title.trim() || 'ULTRON Quantitative Ecosystem Report',
        include_backtests: includeBacktests,
        include_registry: includeRegistry,
      });
      setPreviewJson(data);
      setStatusMessage('Generated structured JSON report summary via /api/v1/reports/generate.');
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to generate report summary',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  const handleExport = async (format: ReportRequest['format']) => {
    setExporting(format);
    setStatusMessage(null);
    setError(null);
    try {
      const res = await labApi.exportReport(format, title.trim() || undefined);

      const url = URL.createObjectURL(res.blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = res.filename;
      anchor.click();
      URL.revokeObjectURL(url);

      setStatusMessage(`Generated and downloaded ${res.filename} (${res.contentType}).`);
    } catch (err) {
      const apiErr = err instanceof LabApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : `Failed to export ${format.toUpperCase()}`,
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setExporting(null);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Research Reports &amp; Exports</h1>
        <p className="text-xs text-slate-400">
          Generate reproducible CSV, JSON, HTML, and pure-Python PDF 1.4 reports from /api/v1/reports/generate &amp; /export
        </p>
      </div>

      <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-5 space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs items-end">
          <div className="sm:col-span-2">
            <label htmlFor="report-title" className="block text-slate-400 mb-1">Report Title</label>
            <input
              id="report-title"
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5"
            />
          </div>

          <div className="flex flex-wrap gap-4 py-1.5">
            <label className="inline-flex items-center gap-1.5 text-slate-300">
              <input
                type="checkbox"
                checked={includeBacktests}
                onChange={(e) => setIncludeBacktests(e.target.checked)}
              />
              Include Backtests
            </label>
            <label className="inline-flex items-center gap-1.5 text-slate-300">
              <input
                type="checkbox"
                checked={includeRegistry}
                onChange={(e) => setIncludeRegistry(e.target.checked)}
              />
              Include Registry
            </label>
          </div>
        </div>

        <div className="flex flex-wrap gap-3 pt-2">
          <button
            type="button"
            data-testid="generate-json-summary-btn"
            onClick={() => void handleGeneratePreview()}
            className="inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold uppercase rounded bg-blue-600/25 hover:bg-blue-600/40 text-blue-200 border border-blue-500/40"
          >
            Generate Summary
          </button>
          {(['csv', 'json', 'html', 'pdf'] as const).map((fmt) => (
            <button
              key={fmt}
              type="button"
              data-testid={`export-${fmt}-btn`}
              disabled={exporting !== null}
              onClick={() => void handleExport(fmt)}
              className="inline-flex items-center gap-2 px-4 py-2 text-xs font-semibold uppercase rounded bg-violet-600/25 hover:bg-violet-600/40 text-violet-200 border border-violet-500/40 disabled:opacity-50"
            >
              {fmt === 'pdf' ? <FileText className="w-4 h-4" /> : <Download className="w-4 h-4" />}
              {exporting === fmt ? `Exporting ${fmt.toUpperCase()}...` : `Export ${fmt.toUpperCase()}`}
            </button>
          ))}
        </div>

        {statusMessage && (
          <div
            data-testid="report-export-status"
            className="p-3 rounded bg-emerald-950/40 border border-emerald-500/40 text-xs text-emerald-200"
          >
            {statusMessage}
          </div>
        )}
        {error && (
          <LabErrorState
            error={error.message}
            isOffline={error.isOffline}
            isAuthError={error.isAuthError}
          />
        )}
        {previewJson && (
          <pre className="p-3 rounded bg-[#0B0F17] border border-[#1F2937] text-[11px] font-mono text-slate-300 overflow-x-auto max-h-64">
            {JSON.stringify(previewJson, null, 2)}
          </pre>
        )}
      </section>
    </div>
  );
};
