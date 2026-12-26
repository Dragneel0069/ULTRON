import React, { useCallback, useEffect, useState } from 'react';
import { Lock, LogIn, LogOut, ShieldAlert } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { ErrorState, LoadingState } from '../components/StateViews';
import { OperatingModeBadge } from '../components/StatusBadges';
import type { OperatingMode, SettingsPayload } from '../types/ultron';
import { TIMEZONE_OPTIONS, type DisplayTimezone } from '../utils/timezone';

const CORE_MODES: OperatingMode[] = [
  'HISTORICAL_REPLAY',
  'PAPER',
  'SHADOW',
  'SIGNAL_ONLY',
  'SEMI_AUTOMATIC',
  'LIVE_AUTOMATIC',
];

export const SettingsPage: React.FC = () => {
  const { timezone, setTimezone, user, localDesktop, setUser, refreshHealth } = useAppContext();
  const [settings, setSettings] = useState<SettingsPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; isOffline: boolean; isAuthError: boolean } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // RBAC Login form
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [authLoading, setAuthLoading] = useState(false);

  // Operating Mode Transition
  const [targetMode, setTargetMode] = useState<OperatingMode>('PAPER');
  const [modeReason, setModeReason] = useState('Operator mode transition');
  const [liveOverrideAck, setLiveOverrideAck] = useState(false);

  const loadSettings = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const s = await apiClient.getSettings();
      setSettings(s);
      setTargetMode(s.operating_mode);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Failed to load settings',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthLoading(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiClient.login(username.trim(), password);
      setUser(res.user, res.access_token);
      setPassword('');
      setNotice(`Signed in as ${res.user.username} (${res.user.role}).`);
      await Promise.all([loadSettings(), refreshHealth()]);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Authentication failed',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    } finally {
      setAuthLoading(false);
    }
  };

  const handleLogout = async () => {
    try {
      await apiClient.logout();
    } catch {
      // clear local session regardless
    }
    setUser(null, null);
    setNotice('Signed out.');
  };

  const handleModeTransition = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    try {
      let confirmTok: string | undefined;
      if (targetMode === 'SEMI_AUTOMATIC') {
        const tokRes = await apiClient.issueModeConfirmToken();
        confirmTok = tokRes.token;
      }
      const res = await apiClient.transitionMode(targetMode, modeReason, confirmTok);
      setSettings((prev) =>
        prev
          ? {
              ...prev,
              operating_mode: res.operating_mode,
            }
          : prev
      );
      await refreshHealth();
      setNotice(`Operating mode transitioned to ${res.operating_mode}.`);
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null;
      setError({
        message: err instanceof Error ? err.message : 'Mode transition rejected',
        isOffline: apiErr?.isOffline ?? false,
        isAuthError: apiErr?.isAuthError ?? false,
      });
    }
  };

  const handleTimezoneSave = async (nextTz: DisplayTimezone) => {
    setTimezone(nextTz);
    try {
      await apiClient.updatePreferences(nextTz);
      setNotice(`Display timezone updated to ${nextTz}.`);
    } catch {
      // Local timezone preference still applied
    }
  };

  const liveDisabledByDefault = !(settings?.enable_live_automatic ?? false);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-100">Settings &amp; RBAC Governance</h1>
        <p className="text-xs text-slate-400">
          Access settings, operating mode, and display timezone controls
        </p>
      </div>

      {loading && <LoadingState />}
      {!loading && error && (
        <ErrorState
          error={error.message}
          isOffline={error.isOffline}
          isAuthError={error.isAuthError}
          onRetry={() => void loadSettings()}
        />
      )}
      {notice && (
        <div
          data-testid="settings-notice"
          className="p-3 rounded bg-emerald-950/40 border border-emerald-500/40 text-xs text-emerald-200"
        >
          {notice}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* RBAC Authentication */}
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-200">{localDesktop ? "Local Access" : "RBAC Authentication"}</h2>
            <Lock className="w-4 h-4 text-slate-400" />
          </div>

          {localDesktop ? (
            <p className="text-xs text-emerald-300">All local workspace features are available without sign-in.</p>
          ) : user ? (
            <div className="space-y-3 text-xs">
              <div className="p-3 rounded bg-[#0B0F17] border border-[#1F2937]">
                Signed in as <strong className="text-slate-100">{user.username}</strong> · Role:{' '}
                <span data-testid="current-user-role" className="font-mono text-emerald-400">
                  {user.role}
                </span>
              </div>
              <button
                type="button"
                onClick={() => void handleLogout()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-slate-700 hover:bg-slate-600 text-slate-100"
              >
                <LogOut className="w-3.5 h-3.5" />
                Sign Out
              </button>
            </div>
          ) : (
            <form onSubmit={(e) => void handleLogin(e)} className="space-y-3 text-xs">
              <div>
                <label htmlFor="rbac-username" className="block text-slate-400 mb-1">
                  Username
                </label>
                <input
                  id="rbac-username"
                  data-testid="login-username-input"
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                  className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5"
                />
              </div>
              <div>
                <label htmlFor="rbac-password" className="block text-slate-400 mb-1">
                  Password
                </label>
                <input
                  id="rbac-password"
                  data-testid="login-password-input"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5"
                />
              </div>
              <button
                type="submit"
                data-testid="login-submit-btn"
                disabled={authLoading}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-blue-600 hover:bg-blue-500 text-white font-semibold"
              >
                <LogIn className="w-3.5 h-3.5" />
                {authLoading ? 'Signing in...' : 'Sign In'}
              </button>
            </form>
          )}
        </section>

        {/* Display Timezone & Non-secret Runtime Info */}
        <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-5 space-y-4">
          <h2 className="text-sm font-semibold text-slate-200">Display Timezone &amp; Runtime Profile</h2>
          <div className="space-y-2 text-xs">
            <label htmlFor="settings-tz" className="block text-slate-400">
              Display Timezone (Internal storage always UTC)
            </label>
            <select
              id="settings-tz"
              value={timezone}
              onChange={(e) => void handleTimezoneSave(e.target.value as DisplayTimezone)}
              className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 font-mono"
            >
              {TIMEZONE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
          {settings && (
            <dl className="grid grid-cols-2 gap-3 text-xs font-mono pt-2">
              <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                <dt className="text-slate-400">Broker Adapter</dt>
                <dd className="text-slate-100 mt-0.5">{settings.broker.adapter_id}</dd>
              </div>
              <div className="p-2.5 rounded bg-[#0B0F17] border border-[#1F2937]">
                <dt className="text-slate-400">LLM Gateway Mode</dt>
                <dd className="text-slate-100 mt-0.5">{settings.llm_gateway.provider_mode}</dd>
              </div>
            </dl>
          )}
        </section>
      </div>

      {/* Operating Mode Transitions */}
      <section className="bg-[#111827] border border-[#1F2937] rounded-lg p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-200">Central Operating Mode Transition</h2>
          {settings && <OperatingModeBadge mode={settings.operating_mode} />}
        </div>

        <div className="p-3 rounded bg-amber-950/30 border border-amber-500/40 flex items-start gap-2.5 text-xs text-amber-200">
          <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <div>
            <strong>LIVE_AUTOMATIC Safeguard:</strong> Disabled by default (
            <code>ULTRON_ENABLE_LIVE_AUTOMATIC=false</code>). Entering <code>LIVE_AUTOMATIC</code> requires
            server override, <code>ADMIN</code> role, an approved <code>LIVE_CHAMPION</code> strategy,
            clean order reconciliation, and <code>DataFeedState.LIVE</code>.
          </div>
        </div>

        <form onSubmit={(e) => void handleModeTransition(e)} className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <select
            aria-label="Target operating mode"
            data-testid="target-mode-select"
            value={targetMode}
            onChange={(e) => setTargetMode(e.target.value as OperatingMode)}
            className="bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 font-mono"
          >
            {CORE_MODES.map((m) => (
              <option
                key={m}
                value={m}
                disabled={m === 'LIVE_AUTOMATIC' && liveDisabledByDefault}
              >
                {m}
                {m === 'LIVE_AUTOMATIC' && liveDisabledByDefault ? ' (DISABLED BY DEFAULT)' : ''}
              </option>
            ))}
          </select>

          <input
            type="text"
            aria-label="Mode transition reason"
            value={modeReason}
            onChange={(e) => setModeReason(e.target.value)}
            placeholder="Audit reason..."
            className="md:col-span-2 bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5"
          />

          <button
            type="submit"
            data-testid="transition-mode-btn"
            disabled={targetMode === 'LIVE_AUTOMATIC' && liveDisabledByDefault}
            className="px-3 py-1.5 rounded bg-blue-600 hover:bg-blue-500 text-white font-semibold disabled:opacity-50"
          >
            Apply Mode Transition
          </button>

          {!liveDisabledByDefault && targetMode === 'LIVE_AUTOMATIC' && (
            <label className="md:col-span-4 flex items-center gap-2 text-rose-300">
              <input
                type="checkbox"
                checked={liveOverrideAck}
                onChange={(e) => setLiveOverrideAck(e.target.checked)}
              />
              I confirm ADMIN authorization for LIVE_AUTOMATIC real-broker execution.
            </label>
          )}
        </form>
      </section>
    </div>
  );
};
