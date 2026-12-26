import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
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

export const CommandCenterRoutes: React.FC = () => (
  <Layout>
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
  </Layout>
);

export const App: React.FC = () => (
  <AppProvider>
    <BrowserRouter>
      <CommandCenterRoutes />
    </BrowserRouter>
  </AppProvider>
);

export default App;
