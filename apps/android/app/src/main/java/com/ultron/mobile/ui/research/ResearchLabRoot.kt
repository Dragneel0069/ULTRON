package com.ultron.mobile.ui.research

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import com.ultron.mobile.network.UltronApiClient
import com.ultron.mobile.offline.StandaloneOfflineEngine
import com.ultron.mobile.ui.theme.UltronBackground

@Composable
fun ResearchLabRoot(
    apiClient: UltronApiClient,
    offlineEngine: StandaloneOfflineEngine,
    isOnline: Boolean,
    modifier: Modifier = Modifier,
) {
    val repository = remember(apiClient, offlineEngine) {
        ResearchLabRepository(apiClient = apiClient, offlineEngine = offlineEngine)
    }
    val vm: ResearchLabViewModel = viewModel(
        factory = remember(repository) { ResearchLabViewModel.Factory(repository) },
    )
    val state by vm.uiState.collectAsState()

    LaunchedEffect(isOnline) {
        vm.setOnline(isOnline)
        vm.loadTab(state.activeTab)
    }

    val visibleTabs = remember(state.activeCategory) {
        vm.visibleTabsFor(state.activeCategory)
    }

    Column(
        modifier = modifier
            .fillMaxSize()
            .background(UltronBackground)
            .padding(vertical = 4.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        ResearchHeaderBanner(
            activeTab = state.activeTab,
            sourceLabel = state.sourceLabel,
            feedState = state.feedState,
            isLoading = state.isLoading,
            statusBanner = state.statusBanner,
            onRefresh = { vm.refreshActiveTab() },
        )

        // Category Filter Row
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            ResearchCategory.entries.forEach { category ->
                FilterChip(
                    selected = category == state.activeCategory,
                    onClick = { vm.selectCategory(category) },
                    label = { Text(category.label) },
                )
            }
        }

        // 21-Workflow Selector Strip
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            visibleTabs.forEach { tab ->
                FilterChip(
                    selected = tab == state.activeTab,
                    onClick = { vm.selectTab(tab) },
                    label = { Text("${tab.number}. ${tab.shortTitle}") },
                )
            }
        }

        // Active Workflow Content
        LazyColumn(
            modifier = Modifier
                .fillMaxWidth()
                .weight(1f),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            item(key = state.activeTab.name) {
                when (state.activeTab) {
                    ResearchTab.OVERVIEW -> ResearchOverviewSection(
                        state = state,
                        onRefresh = { vm.refreshActiveTab() },
                    )
                    ResearchTab.DATA_EXPLORER -> DataExplorerSection(
                        state = state,
                        onSelectDataset = { vm.selectDataset(it) },
                    )
                    ResearchTab.FEATURE_LAB -> FeatureLabSection(
                        state = state,
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onSelectTimeframe = { vm.selectTimeframe(it) },
                    )
                    ResearchTab.STRUCTURE_LAB -> MarketStructureLabSection(
                        state = state,
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onRecalculate = { r, eq, fvg -> vm.recalculateStructure(r, eq, fvg) },
                    )
                    ResearchTab.REGIME_RESEARCH -> RegimeResearchSection(
                        state = state,
                        onSelectSymbol = { vm.selectSymbol(it) },
                    )
                    ResearchTab.STRATEGY_LIBRARY -> StrategyLibrarySection(
                        state = state,
                        onToggleStrategy = { sid, target, en -> vm.toggleStrategy(sid, target, en) },
                    )
                    ResearchTab.SIGNAL_DIAGNOSTICS -> SignalDiagnosticsSection(
                        state = state,
                        onSelectSymbolFilter = { vm.setSignalSymbolFilter(it) },
                    )
                    ResearchTab.BACKTEST_STUDIO -> BacktestStudioSection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onSelectTimeframe = { vm.selectTimeframe(it) },
                        onRunBacktest = { sid, sym, tf, cap, spr, slip, del, swp, wk ->
                            vm.runBacktest(sid, sym, tf, cap, spr, slip, del, swp, wk)
                        },
                        onSelectBacktest = { vm.selectBacktest(it) },
                    )
                    ResearchTab.PORTFOLIO_BACKTESTER -> PortfolioBacktesterSection(
                        state = state,
                        onToggleSymbol = { vm.togglePortfolioSymbol(it) },
                        onToggleStrategy = { vm.togglePortfolioStrategy(it) },
                        onRunPortfolio = { vm.runPortfolioBacktest() },
                    )
                    ResearchTab.OPTIMIZATION_SWEEPS -> OptimizationSweepsSection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onRunSweep = { sid, sym, type, n -> vm.runSweep(sid, sym, type, n) },
                    )
                    ResearchTab.WALK_FORWARD_CV -> WalkForwardCvSection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onRunValidation = { sid, sym, tf -> vm.runValidation(sid, sym, tf) },
                    )
                    ResearchTab.MONTE_CARLO_STRESS -> MonteCarloStressSection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onRunValidation = { sid, sym, tf -> vm.runValidation(sid, sym, tf) },
                    )
                    ResearchTab.OVERFITTING_DSR_PBO -> OverfittingDsrPboSection(state = state)
                    ResearchTab.EXPERIMENT_TRACKER -> ExperimentTrackerSection(
                        state = state,
                        onSelectExperiment = { vm.selectExperiment(it) },
                        onRefresh = { vm.refreshActiveTab() },
                    )
                    ResearchTab.SELF_IMPROVEMENT -> SelfImprovementSection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onRunCycle = { sid, sym, minTrades -> vm.runSelfImprovement(sid, sym, minTrades) },
                    )
                    ResearchTab.SHADOW_MONITOR -> ShadowMonitorSection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onStepShadow = { sid, vid -> vm.stepShadow(sid, vid) },
                    )
                    ResearchTab.STRATEGY_REGISTRY -> StrategyRegistrySection(
                        state = state,
                        onSelectStrategy = { vm.selectStrategy(it) },
                        onFilterState = { vm.setRegistryFilter(it) },
                        onSelectVersion = { vm.selectRegistryVersion(it) },
                        onCreateVersion = { sid, ver -> vm.createRegistryVersion(sid, ver) },
                        onTransitionVersion = { vid, tgt, rat -> vm.transitionRegistryVersion(vid, tgt, rat) },
                        onRollbackVersion = { vid, rat -> vm.rollbackRegistryVersion(vid, rat) },
                    )
                    ResearchTab.CHAMPION_CHALLENGER -> ChampionChallengerSection(state = state)
                    ResearchTab.AI_RESEARCH_LAB -> AiResearchLabSection(
                        state = state,
                        onSelectSymbol = { vm.selectSymbol(it) },
                        onRunAgents = { sym, tf -> vm.runAgents(sym, tf) },
                        onSelectAgentRun = { vm.selectAgentRun(it) },
                    )
                    ResearchTab.EXECUTION_ATTRIBUTION -> ExecutionAttributionSection(state = state)
                    ResearchTab.REPORTS_EXPORT -> ReportsExportSection(
                        state = state,
                        onGenerateReport = { title, bt, reg -> vm.generateReport(title, bt, reg) },
                        onExportReport = { fmt, title -> vm.exportReport(fmt, title) },
                    )
                }
                Spacer(modifier = Modifier.height(16.dp))
            }
        }
    }
}
