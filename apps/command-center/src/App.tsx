import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AppProvider } from './context/AppContext';
import { Layout } from './components/Layout';
import { OverviewPage } from './pages/OverviewPage';
import { LiveChartsPage } from './pages/LiveChartsPage';
import { MarketIntelligencePage } from './pages/MarketIntelligencePage';
import { AiAnalysisPage } from './pages/AiAnalysisPage';
import { SignalCenterPage } from './pages/SignalCenterPage';
import { PositionsOrdersPage } from './pages/PositionsOrdersPage';
import { RiskCenterPage } from './pages/RiskCenterPage';
import { EconomicCalendarPage } from './pages/EconomicCalendarPage';
import { TradeJournalPage } from './pages/TradeJournalPage';
import { PerformanceAnalyticsPage } from './pages/PerformanceAnalyticsPage';
import { SystemHealthPage } from './pages/SystemHealthPage';
import { SettingsPage } from './pages/SettingsPage';

const LabWorkspace = lazy(() => import('../../research-dashboard/src/App').then(module => ({ default: module.LabWorkspace })));

class PageBoundary extends React.Component<React.PropsWithChildren, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  render() {
    if (this.state.failed) {
      return (
        <div role="alert" className="rounded border border-red-500/40 p-4 text-sm text-red-200">
          <p>This view encountered an unexpected error. Select another page or retry.</p>
          <button type="button" onClick={() => this.setState({ failed: false })} className="mt-3 rounded bg-[#111827] px-3 py-2">
            Retry view
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

export const CommandCenterRoutes: React.FC = () => {
  const { pathname } = useLocation();
  return (
  <Layout>
    <PageBoundary key={pathname}>
    <Routes>
      <Route path="/" element={<OverviewPage />} />
      <Route path="/charts" element={<LiveChartsPage />} />
      <Route path="/intelligence" element={<MarketIntelligencePage />} />
      <Route path="/ai" element={<AiAnalysisPage />} />
      <Route path="/signals" element={<SignalCenterPage />} />
      <Route path="/positions-orders" element={<PositionsOrdersPage />} />
      <Route path="/risk" element={<RiskCenterPage />} />
      <Route path="/calendar" element={<EconomicCalendarPage />} />
      <Route path="/journal" element={<TradeJournalPage />} />
      <Route path="/analytics" element={<PerformanceAnalyticsPage />} />
      <Route path="/health" element={<SystemHealthPage />} />
      <Route path="/settings" element={<SettingsPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </PageBoundary>
  </Layout>
  );
};

export const App: React.FC = () => (
  <BrowserRouter>
    <Suspense fallback={<div className="p-6 text-slate-300">Loading research workspace…</div>}>
      <Routes>
        <Route path="/lab/*" element={<LabWorkspace integrated />} />
        <Route path="*" element={<AppProvider><CommandCenterRoutes /></AppProvider>} />
      </Routes>
    </Suspense>
  </BrowserRouter>
);

export default App;
