import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { LabProvider } from './context/LabContext';
import { LabLayout } from './components/LabLayout';
import { ResearchOverviewPage } from './pages/ResearchOverviewPage';
import { DataExplorerPage } from './pages/DataExplorerPage';
import { FeatureIndicatorLabPage } from './pages/FeatureIndicatorLabPage';
import { MarketStructureLabPage } from './pages/MarketStructureLabPage';
import { RegimeResearchPage } from './pages/RegimeResearchPage';
import { StrategyLibraryPage } from './pages/StrategyLibraryPage';
import { SignalDiagnosticsPage } from './pages/SignalDiagnosticsPage';
import { BacktestStudioPage } from './pages/BacktestStudioPage';
import { PortfolioBacktesterPage } from './pages/PortfolioBacktesterPage';
import { OptimizationSweepsPage } from './pages/OptimizationSweepsPage';
import { WalkForwardCvPage } from './pages/WalkForwardCvPage';
import { MonteCarloStressPage } from './pages/MonteCarloStressPage';
import { OverfittingValidationPage } from './pages/OverfittingValidationPage';
import { ExperimentTrackerPage } from './pages/ExperimentTrackerPage';
import { SelfImprovementPage } from './pages/SelfImprovementPage';
import { ShadowMonitorPage } from './pages/ShadowMonitorPage';
import { StrategyRegistryPage } from './pages/StrategyRegistryPage';
import { ChampionChallengerPage } from './pages/ChampionChallengerPage';
import { AiResearchLabPage } from './pages/AiResearchLabPage';
import { ExecutionAttributionPage } from './pages/ExecutionAttributionPage';
import { ResearchReportsPage } from './pages/ResearchReportsPage';

export const ResearchDashboardRoutes: React.FC<{ integrated?: boolean }> = ({ integrated = false }) => (
  <LabLayout integrated={integrated}>
    <Routes>
      <Route index element={<ResearchOverviewPage />} />
      <Route path="data" element={<DataExplorerPage />} />
      <Route path="features" element={<FeatureIndicatorLabPage />} />
      <Route path="structure" element={<MarketStructureLabPage />} />
      <Route path="regimes" element={<RegimeResearchPage />} />
      <Route path="strategies" element={<StrategyLibraryPage />} />
      <Route path="signals-decay" element={<SignalDiagnosticsPage />} />
      <Route path="backtest" element={<BacktestStudioPage />} />
      <Route path="portfolio-backtest" element={<PortfolioBacktesterPage />} />
      <Route path="optimization" element={<OptimizationSweepsPage />} />
      <Route path="walk-forward" element={<WalkForwardCvPage />} />
      <Route path="monte-carlo" element={<MonteCarloStressPage />} />
      <Route path="overfitting" element={<OverfittingValidationPage />} />
      <Route path="experiments" element={<ExperimentTrackerPage />} />
      <Route path="self-improvement" element={<SelfImprovementPage />} />
      <Route path="shadow" element={<ShadowMonitorPage />} />
      <Route path="registry" element={<StrategyRegistryPage />} />
      <Route path="champion-challenger" element={<ChampionChallengerPage />} />
      <Route path="ai-lab" element={<AiResearchLabPage />} />
      <Route path="attribution" element={<ExecutionAttributionPage />} />
      <Route path="reports" element={<ResearchReportsPage />} />
      <Route path="*" element={<Navigate to={integrated ? "/lab" : "/"} replace />} />
    </Routes>
  </LabLayout>
);

export const LabWorkspace: React.FC<{ integrated?: boolean }> = ({ integrated = false }) => (
  <LabProvider>
    <ResearchDashboardRoutes integrated={integrated} />
  </LabProvider>
);

export const App: React.FC = () => (
  <BrowserRouter>
    <LabWorkspace />
  </BrowserRouter>
);

export default App;
