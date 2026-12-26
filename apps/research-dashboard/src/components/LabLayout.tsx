import React, { useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  Activity,
  Award,
  BarChart2,
  Bot,
  CheckSquare,
  Clock,
  Cpu,
  Database,
  FileBarChart,
  FlaskConical,
  GitBranch,
  Layers,
  LineChart,
  Lock,
  LogIn,
  LogOut,
  Menu,
  Microscope,
  PieChart,
  PlayCircle,
  Radar,
  Repeat,
  ShieldCheck,
  Sliders,
  Sparkles,
  X,
} from 'lucide-react';
import { labApi } from '../api/labClient';
import { useLabContext } from '../context/LabContext';
import { TIMEZONE_OPTIONS, type DisplayTimezone } from '../utils/timezone';

export const RESEARCH_NAV = [
  { to: '/', label: '1. Research Overview', icon: FlaskConical },
  { to: '/data', label: '2. Data Explorer & Quality', icon: Database },
  { to: '/features', label: '3. Feature & Indicator Lab', icon: Sliders },
  { to: '/structure', label: '4. Market Structure Lab', icon: Layers },
  { to: '/regimes', label: '5. Regime Research', icon: Activity },
  { to: '/strategies', label: '6. Strategy Library', icon: Cpu },
  { to: '/signals-decay', label: '7. Signal Diagnostics & Decay', icon: Radar },
  { to: '/backtest', label: '8. Backtest Studio', icon: PlayCircle },
  { to: '/portfolio-backtest', label: '9. Portfolio Backtester', icon: PieChart },
  { to: '/optimization', label: '10. Optimization & Sweeps', icon: Sparkles },
  { to: '/walk-forward', label: '11. Walk-Forward & CV', icon: Repeat },
  { to: '/monte-carlo', label: '12. Monte Carlo & Stress', icon: BarChart2 },
  { to: '/overfitting', label: '13. Overfitting & DSR/PBO', icon: ShieldCheck },
  { to: '/experiments', label: '14. Experiment Tracker', icon: Microscope },
  { to: '/self-improvement', label: '15. Self-Improvement Engine', icon: GitBranch },
  { to: '/shadow', label: '16. Shadow Trading Monitor', icon: LineChart },
  { to: '/registry', label: '17. Strategy Registry & Approvals', icon: CheckSquare },
  { to: '/champion-challenger', label: '18. Champion–Challenger', icon: Award },
  { to: '/ai-lab', label: '19. AI Research & Prompt Lab', icon: Bot },
  { to: '/attribution', label: '20. Execution & Slippage', icon: Activity },
  { to: '/reports', label: '21. Research Reports', icon: FileBarChart },
] as const;

export const LabLayout: React.FC<{ children: React.ReactNode; integrated?: boolean }> = ({ children, integrated = false }) => {
  const { timezone, setTimezone, localDesktop, user, setUser, authModalOpen, setAuthModalOpen } = useLabContext();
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
      const res = await labApi.login(username.trim(), password);
      setUser(res.user, res.access_token);
      setPassword('');
      setAuthModalOpen(false);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'Sign-in failed');
    } finally {
      setAuthSubmitting(false);
    }
  };

  const handleSignOut = async () => {
    try {
      await labApi.logout();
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
            <FlaskConical className="w-5 h-5 text-violet-400" />
            <span className="font-bold tracking-wider text-sm text-slate-100">ULTRON LAB</span>
          </div>
          <p className="text-[10px] font-mono uppercase tracking-widest text-slate-400 mt-0.5">
            Research &amp; Validation · 21 Views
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

      <nav aria-label="ULTRON Lab Navigation" className="flex-1 overflow-y-auto px-2 py-2.5 space-y-0.5">
        {integrated && (
          <NavLink to="/" className="flex items-center gap-2 px-2.5 py-2 mb-2 rounded-md text-xs font-semibold text-blue-300 bg-blue-500/10 hover:bg-blue-500/20">
            <ShieldCheck className="w-4 h-4" /> Command Center
          </NavLink>
        )}
        {RESEARCH_NAV.map((item) => {
          const Icon = item.icon;
          return (
            <NavLink
              key={item.to}
              to={integrated ? "/lab" + (item.to === "/" ? "" : item.to) : item.to}
              end={item.to === '/'}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-2 px-2.5 py-1.5 rounded-md text-xs font-medium transition-colors ${
                  isActive
                    ? 'bg-violet-600/20 text-violet-300 border border-violet-500/35'
                    : 'text-slate-300 hover:bg-[#161E2E] hover:text-slate-100 border border-transparent'
                }`
              }
            >
              <Icon className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">{item.label}</span>
            </NavLink>
          );
        })}
      </nav>

      <div className="p-3 border-t border-[#1F2937] text-[10px] text-slate-500 space-y-1">
        <div className="flex justify-between">
          <span>Isolation</span>
          <span className="font-mono text-emerald-400">ZERO LIVE BROKER CREDS</span>
        </div>
        <div className="flex justify-between">
          <span>Session</span>
          {localDesktop ? (
            <span className="font-mono text-emerald-300">LOCAL ACCESS</span>
          ) : user ? (
            <span className="font-mono text-emerald-300">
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
      <aside
        data-testid="sidebar"
        className="hidden lg:flex lg:w-72 lg:flex-col bg-[#111827] border-r border-[#1F2937] shrink-0"
      >
        {navContent}
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/70" onClick={() => setMobileOpen(false)} aria-hidden="true" />
          <aside
            data-testid="mobile-drawer"
            className="relative w-72 max-w-full bg-[#111827] border-r border-[#1F2937] z-10 flex flex-col"
          >
            {navContent}
          </aside>
        </div>
      )}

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
            <span className="px-2.5 py-0.5 text-[11px] font-mono font-semibold rounded bg-violet-500/15 text-violet-300 border border-violet-500/40">
              MODE: RESEARCH / BACKTEST (ISOLATED LAB)
            </span>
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
                data-testid="lab-header-signin-btn"
                onClick={() => setAuthModalOpen(true)}
                className="inline-flex items-center gap-1 px-2.5 py-1 text-xs font-semibold rounded bg-violet-600 hover:bg-violet-500 text-white"
              >
                <LogIn className="w-3.5 h-3.5" />
                Sign In
              </button>
            )}

            <div className="flex items-center gap-2">
              <Clock className="w-3.5 h-3.5 text-slate-400" />
              <select
                aria-label="Lab display timezone"
                data-testid="timezone-select"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value as DisplayTimezone)}
                className="bg-[#0B0F17] border border-[#1F2937] rounded px-2 py-1 text-xs font-mono text-slate-200"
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
            data-testid="lab-auth-banner"
            className="bg-amber-950/35 border-b border-amber-500/30 px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-200"
          >
            <div className="flex items-center gap-2">
              <Lock className="w-3.5 h-3.5 text-amber-400 shrink-0" />
              <span>
                RBAC session required for Lab API reads (<code className="font-mono">VIEWER</code>) and
                research runs (<code className="font-mono">RESEARCHER</code>).
              </span>
            </div>
            <button
              type="button"
              data-testid="lab-banner-signin-btn"
              onClick={() => setAuthModalOpen(true)}
              className="px-2.5 py-1 rounded bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-100 font-semibold"
            >
              Sign In Now
            </button>
          </div>
        )}

        <main className="flex-1 p-4 md:p-6 max-w-[1600px] w-full mx-auto">{children}</main>
      </div>

      {!localDesktop && authModalOpen && (
        <div
          data-testid="lab-signin-modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="lab-signin-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
        >
          <div className="w-full max-w-sm rounded-lg bg-[#111827] border border-[#1F2937] p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 id="lab-signin-title" className="text-sm font-bold text-slate-100 flex items-center gap-2">
                <Lock className="w-4 h-4 text-violet-400" />
                ULTRON Lab Sign-In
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
                <label htmlFor="lab-modal-username" className="block text-slate-400 mb-1">
                  Username
                </label>
                <input
                  id="lab-modal-username"
                  data-testid="lab-login-username"
                  type="text"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                  className="w-full bg-[#0B0F17] border border-[#1F2937] rounded px-3 py-1.5 text-slate-100"
                />
              </div>
              <div>
                <label htmlFor="lab-modal-password" className="block text-slate-400 mb-1">
                  Password
                </label>
                <input
                  id="lab-modal-password"
                  data-testid="lab-login-password"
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
                data-testid="lab-login-submit"
                disabled={authSubmitting}
                className="w-full py-2 rounded bg-violet-600 hover:bg-violet-500 text-white font-semibold disabled:opacity-50"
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
