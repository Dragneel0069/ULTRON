import React, { useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  BookOpen,
  Bot,
  Calendar,
  CandlestickChart as ChartIcon,
  Clock,
  Cpu,
  LayoutDashboard,
  Layers,
  Lock,
  LogIn,
  LogOut,
  Menu,
  Radio,
  Settings,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import { apiClient } from '../api/client';
import { useAppContext } from '../context/AppContext';
import { TIMEZONE_OPTIONS, type DisplayTimezone } from '../utils/timezone';
import { FeedStateBadge, OperatingModeBadge } from './StatusBadges';

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

export const COMMAND_CENTER_NAV: NavItem[] = [
  { to: '/', label: 'Overview', icon: LayoutDashboard },
  { to: '/charts', label: 'Live Charts', icon: ChartIcon },
  { to: '/intelligence', label: 'Market Intelligence', icon: Cpu },
  { to: '/ai', label: 'AI Analysis', icon: Bot },
  { to: '/signals', label: 'Signal Center', icon: Radio },
  { to: '/positions-orders', label: 'Positions & Orders', icon: Layers },
  { to: '/risk', label: 'Risk Center', icon: ShieldAlert },
  { to: '/calendar', label: 'Economic Calendar', icon: Calendar },
  { to: '/journal', label: 'Trade Journal', icon: BookOpen },
  { to: '/analytics', label: 'Performance Analytics', icon: BarChart3 },
  { to: '/health', label: 'System Health', icon: Activity },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export const Layout: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const {
    timezone,
    setTimezone,
    operatingMode,
    feedState,
    killSwitchActive,
    user,
    localDesktop,
    setUser,
    authModalOpen,
    setAuthModalOpen,
    wsConnected,
    refreshHealth,
  } = useAppContext();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [authError, setAuthError] = useState<string | null>(null);
  const [authSubmitting, setAuthSubmitting] = useState(false);

  const handleModalLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthSubmitting(true);
    setAuthError(null);
    try {
      const res = await apiClient.login(username.trim(), password);
      setUser(res.user, res.access_token);
      setPassword('');
      setAuthModalOpen(false);
      await refreshHealth();
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Sign-in failed');
    } finally {
      setAuthSubmitting(false);
    }
  };

  const handleSignOut = async () => {
    try {
      await apiClient.logout();
    } catch {
      // clear local session regardless
    }
    setUser(null, null);
  };

  const navContent = (
    <div className="flex flex-col h-full">
      <div className="px-4 py-4 border-b border-[#1F2937] flex items-center justify-between">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-emerald-400" />
            <span className="font-bold tracking-wider text-sm text-slate-100">ULTRON</span>
          </div>
          <p className="text-[10px] font-mono uppercase tracking-widest text-slate-400 mt-0.5">
            Command Center · FX &amp; Gold
          </p>
        </div>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="lg:hidden p-1 text-slate-400 hover:text-slate-100"
          aria-label="Close navigation drawer"
        >
          <X className="w-5 h-5" />
        </button>
      </div>

      <nav aria-label="Command Center Navigation" className="flex-1 overflow-y-auto px-2.5 py-3 space-y-1">
        <NavLink to="/lab" className="flex items-center gap-2.5 px-3 py-2 mb-2 rounded-md text-xs font-semibold text-violet-300 bg-violet-500/10 hover:bg-violet-500/20">
          <Cpu className="w-4 h-4" /> Quantitative Research Lab
        </NavLink>
        {COMMAND_CENTER_NAV.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-3 py-2 rounded-md text-xs font-medium transition-colors ${
                  isActive
                    ? 'bg-blue-600/20 text-blue-300 border border-blue-500/30'
                    : 'text-slate-300 hover:bg-[#161E2E] hover:text-slate-100 border border-transparent'
                }`
              }
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="p-3 border-t border-[#1F2937] text-[10px] text-slate-500 space-y-1.5">
        <div className="flex items-center justify-between">
          <span>Stream</span>
          <span className={wsConnected ? 'text-emerald-400 font-mono' : 'text-amber-400 font-mono'}>
            {wsConnected ? 'WS CONNECTED' : 'POLLING / OFFLINE'}
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span>Session</span>
          {localDesktop ? (
            <span className="font-mono text-emerald-300">LOCAL ACCESS</span>
          ) : user ? (
            <span className="font-mono text-emerald-300 truncate">
              {user.username} ({user.role})
            </span>
          ) : (
            <button
              type="button"
              onClick={() => setAuthModalOpen(true)}
              className="font-mono text-amber-300 hover:underline"
            >
              SIGN IN
            </button>
          )}
        </div>
        <p className="pt-1 leading-tight">
          Charts: TradingView Lightweight Charts (Apache-2.0) · Icons: Lucide (ISC)
        </p>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#0B0F17] text-slate-100 flex">
      {/* Desktop Sidebar */}
      <aside
        data-testid="sidebar"
        className="hidden lg:flex lg:w-64 lg:flex-col bg-[#111827] border-r border-[#1F2937] shrink-0"
      >
        {navContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/70"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <aside
            data-testid="mobile-drawer"
            className="relative w-64 max-w-full bg-[#111827] border-r border-[#1F2937] z-10 flex flex-col"
          >
            {navContent}
          </aside>
        </div>
      )}

      {/* Main Content Shell */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-30 bg-[#111827]/95 backdrop-blur border-b border-[#1F2937] px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <button
              type="button"
              data-testid="mobile-menu-btn"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-1.5 rounded border border-[#1F2937] text-slate-300 hover:bg-[#161E2E]"
              aria-label="Open navigation menu"
            >
              <Menu className="w-4 h-4" />
            </button>
            <OperatingModeBadge mode={operatingMode} />
            <FeedStateBadge state={feedState} />
            {killSwitchActive && (
              <span
                data-testid="kill-switch-header-badge"
                className="px-2 py-0.5 text-[11px] font-mono font-bold uppercase rounded bg-red-600/25 text-red-300 border border-red-500/60 animate-pulse"
              >
                KILL SWITCH ACTIVE
              </span>
            )}
          </div>

          <div className="flex items-center gap-3">
            {localDesktop ? (
              <span className="text-xs font-mono text-emerald-300">Local desktop</span>
            ) : user ? (
              <button
                type="button"
                onClick={() => void handleSignOut()}
                className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-mono rounded bg-[#0B0F17] border border-[#1F2937] text-slate-300 hover:bg-[#161E2E]"
              >
                <LogOut className="w-3.5 h-3.5" />
                {user.username}
              </button>
            ) : (
              <button
                type="button"
                data-testid="header-signin-btn"
                onClick={() => setAuthModalOpen(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-semibold rounded bg-blue-600 hover:bg-blue-500 text-white"
              >
                <LogIn className="w-3.5 h-3.5" />
                Sign In
              </button>
            )}

            <div className="flex items-center gap-2">
              <Clock className="w-3.5 h-3.5 text-slate-400" />
              <label htmlFor="cc-timezone-select" className="text-[11px] text-slate-400 sr-only">
                Display Timezone
              </label>
              <select
                id="cc-timezone-select"
                data-testid="timezone-select"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value as DisplayTimezone)}
                className="bg-[#0B0F17] border border-[#1F2937] rounded px-2 py-1 text-xs font-mono text-slate-200 focus:outline-none focus:border-blue-500"
              >
                {TIMEZONE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </header>

        {!localDesktop && !user && (
          <div
            data-testid="auth-banner"
            className="bg-amber-950/35 border-b border-amber-500/30 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-200"
          >
            <div className="flex items-center gap-2">
              <Lock className="w-3.5 h-3.5 text-amber-400 shrink-0" />
              <span>
                RBAC session required for protected API reads and WebSocket streams (minimum role:{' '}
                <code className="font-mono">VIEWER</code>).
              </span>
            </div>
            <button
              type="button"
              data-testid="banner-signin-btn"
              onClick={() => setAuthModalOpen(true)}
              className="px-2.5 py-1 rounded bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-100 font-semibold"
            >
              Sign In Now
            </button>
          </div>
        )}

        <main className="flex-1 p-4 md:p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>

      {/* Sign-In Modal */}
      {!localDesktop && authModalOpen && (
        <div
          data-testid="signin-modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="cc-signin-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
        >
          <div className="w-full max-w-sm rounded-lg bg-[#111827] border border-[#1F2937] p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 id="cc-signin-title" className="text-sm font-bold text-slate-100 flex items-center gap-2">
                <Lock className="w-4 h-4 text-blue-400" />
                ULTRON Command Center Sign-In
              </h2>
              <button
                type="button"
                onClick={() => setAuthModalOpen(false)}
                className="text-slate-400 hover:text-slate-100"
                aria-label="Close sign-in modal"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={(e) => void handleModalLogin(e)} className="space-y-3 text-xs">
              <div>
                <label htmlFor="modal-username" className="block text-slate-400 mb-1">
                  Username
                </label>
                <input
                  id="modal-username"
                  data-testid="modal-login-username"
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                  className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 text-slate-100"
                />
              </div>
              <div>
                <label htmlFor="modal-password" className="block text-slate-400 mb-1">
                  Password
                </label>
                <input
                  id="modal-password"
                  data-testid="modal-login-password"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 text-slate-100"
                />
              </div>
              {authError && (
                <p className="text-rose-400 font-mono" role="alert">
                  {authError}
                </p>
              )}
              <button
                type="submit"
                data-testid="modal-login-submit"
                disabled={authSubmitting}
                className="w-full py-2 rounded bg-blue-600 hover:bg-blue-500 text-white font-semibold disabled:opacity-50"
              >
                {authSubmitting ? 'Authenticating...' : 'Authenticate'}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
