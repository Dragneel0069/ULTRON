import React from 'react';
import { AlertTriangle, Inbox, Lock, RefreshCw, WifiOff } from 'lucide-react';
import { useLabContext } from '../context/LabContext';

export const LabLoadingState: React.FC<{ message?: string }> = ({
  message = 'Loading ULTRON Lab research artifacts...',
}) => (
  <div
    data-testid="loading-state"
    className="flex flex-col items-center justify-center p-10 bg-[#111827] border border-[#1F2937] rounded-lg text-slate-400"
  >
    <RefreshCw className="w-6 h-6 animate-spin text-violet-400 mb-3" />
    <p className="text-sm font-medium">{message}</p>
  </div>
);

export const LabEmptyState: React.FC<{ title: string; description: string }> = ({
  title,
  description,
}) => (
  <div
    data-testid="empty-state"
    className="flex flex-col items-center justify-center p-10 bg-[#111827] border border-[#1F2937] rounded-lg text-center"
  >
    <Inbox className="w-8 h-8 text-slate-500 mb-3" />
    <h3 className="text-sm font-semibold text-slate-200">{title}</h3>
    <p className="text-xs text-slate-400 mt-1 max-w-md">{description}</p>
  </div>
);

export const LabErrorState: React.FC<{
  error: string;
  isOffline?: boolean;
  isAuthError?: boolean;
  onRetry?: () => void;
}> = ({ error, isOffline = false, isAuthError = false, onRetry }) => {
  const { setAuthModalOpen } = useLabContext();

  return (
    <div
      data-testid="error-state"
      role="alert"
      className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-5 bg-rose-950/30 border border-rose-500/40 rounded-lg"
    >
      <div className="flex items-start gap-3">
        {isOffline ? (
          <WifiOff className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
        ) : isAuthError ? (
          <Lock className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
        ) : (
          <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
        )}
        <div>
          <h3 className="text-sm font-semibold text-rose-200">
            {isOffline
              ? 'OFFLINE — ULTRON Lab API Unreachable'
              : isAuthError
                ? 'Authentication Required'
                : 'Lab Request Error'}
          </h3>
          <p className="text-xs text-rose-300/90 mt-0.5 font-mono">{error}</p>
        </div>
      </div>
      <div className="flex items-center gap-2">
        {isAuthError && (
          <button
            type="button"
            onClick={() => setAuthModalOpen(true)}
            className="px-3 py-1.5 text-xs font-semibold rounded bg-violet-600 hover:bg-violet-500 text-white"
          >
            Sign In
          </button>
        )}
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="px-3 py-1.5 text-xs font-medium rounded bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 border border-rose-500/40"
          >
            Retry
          </button>
        )}
      </div>
    </div>
  );
};
