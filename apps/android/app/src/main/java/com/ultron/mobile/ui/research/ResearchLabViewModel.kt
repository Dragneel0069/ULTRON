package com.ultron.mobile.ui.research

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.Timeframe
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class ResearchUiState(
    val activeCategory: ResearchCategory = ResearchCategory.ALL,
    val activeTab: ResearchTab = ResearchTab.OVERVIEW,
    val isOnline: Boolean = false,
    val isLoading: Boolean = false,
    val sourceLabel: String = "STANDALONE (FIXTURE)",
    val feedState: DataFeedState = DataFeedState.FIXTURE,
    val statusBanner: String? = null,
    // Global selectors
    val selectedSymbol: String = "XAUUSD",
    val selectedTimeframe: Timeframe = Timeframe.H1,
    val selectedStrategy: String = "ts_momentum",
    // 1. Overview
    val overview: ResearchOverviewSnapshot? = null,
    // 2. Data Explorer
    val datasets: List<DatasetItem> = emptyList(),
    val selectedDataset: DatasetItem? = null,
    val qualityReport: DatasetQualityReport? = null,
    val barPreviews: List<BarPreviewItem> = emptyList(),
    // 3. Feature & Indicator Lab
    val indicators: IndicatorSnapshotItem? = null,
    // 4. Market Structure Lab
    val swingRadius: Int = 2,
    val equalHlToleranceAtr: Double = 0.25,
    val minFvgAtr: Double = 0.15,
    val marketStructure: MarketStructureResult? = null,
    // 5. Regime Research
    val regimeResearch: RegimeResearchResult? = null,
    // 6. Strategy Library
    val strategies: List<StrategyPluginItem> = emptyList(),
    val manifestStatus: ManifestIndexStatus? = null,
    // 7. Signal Diagnostics
    val signalSymbolFilter: String = "ALL",
    val signals: List<SignalDiagnosticItem> = emptyList(),
    val arbitrationClusters: List<ArbitrationClusterItem> = emptyList(),
    // 8 & 9 & 20. Backtest Studio, Portfolio Backtester & Attribution
    val backtests: List<BacktestRunItem> = emptyList(),
    val selectedBacktest: BacktestRunItem? = null,
    val portfolioSymbols: Set<String> = setOf("XAUUSD", "EURUSD"),
    val portfolioStrategies: Set<String> = setOf("ts_momentum", "ma_trend_following"),
    val portfolioBacktest: BacktestRunItem? = null,
    // 10. Optimization & Sweeps
    val sweepResult: SweepResult? = null,
    // 11, 12, 13. Validation & Holdouts
    val validation: ValidationResult? = null,
    val holdouts: List<HoldoutLockItem> = emptyList(),
    // 14. Experiment Tracker
    val experiments: List<ExperimentItem> = emptyList(),
    val selectedExperimentId: String? = null,
    val experimentTrials: List<SweepTrialItem> = emptyList(),
    // 15. Self-Improvement
    val selfImprovementCycles: List<SelfImprovementCycleItem> = emptyList(),
    // 16. Shadow Monitor
    val shadowEvaluations: List<ShadowEvaluationItem> = emptyList(),
    val shadowPositions: List<ShadowPositionItem> = emptyList(),
    // 17 & 18. Registry & Champion-Challenger
    val registryVersions: List<RegistryVersionItem> = emptyList(),
    val registryStateFilter: String = "ALL",
    val selectedRegistryVersionId: String? = null,
    val registryApprovals: List<RegistryApprovalItem> = emptyList(),
    // 19. AI Research & Prompt Lab
    val agentGatewayStatus: AgentGatewayStatus? = null,
    val agentRuns: List<AgentRunItem> = emptyList(),
    val selectedAgentRunId: String? = null,
    val agentEvidence: List<AgentEvidenceItem> = emptyList(),
    // 21. Reports
    val reportSummary: ReportSummaryResult? = null,
    val exportedReportContent: String = "",
    val exportedReportFormat: String = "json",
)

class ResearchLabViewModel(
    private val repository: ResearchLabRepository,
) : ViewModel() {

    private val _uiState = MutableStateFlow(ResearchUiState())
    val uiState: StateFlow<ResearchUiState> = _uiState.asStateFlow()

    fun setOnline(online: Boolean) {
        if (_uiState.value.isOnline != online) {
            _uiState.update { it.copy(isOnline = online) }
        }
    }

    fun selectCategory(category: ResearchCategory) {
        val visible = visibleTabsFor(category)
        _uiState.update { cur ->
            val nextTab = if (cur.activeTab in visible) cur.activeTab else visible.first()
            cur.copy(activeCategory = category, activeTab = nextTab)
        }
        loadTab(_uiState.value.activeTab)
    }

    fun selectTab(tab: ResearchTab) {
        _uiState.update { it.copy(activeTab = tab, statusBanner = null) }
        loadTab(tab)
    }

    fun visibleTabsFor(category: ResearchCategory = _uiState.value.activeCategory): List<ResearchTab> =
        if (category == ResearchCategory.ALL) {
            ResearchTab.entries
        } else {
            ResearchTab.entries.filter { it.category == category }
        }

    fun selectSymbol(symbol: String) {
        _uiState.update { it.copy(selectedSymbol = symbol) }
        loadTab(_uiState.value.activeTab)
    }

    fun selectTimeframe(timeframe: Timeframe) {
        _uiState.update { it.copy(selectedTimeframe = timeframe) }
        loadTab(_uiState.value.activeTab)
    }

    fun selectStrategy(strategyId: String) {
        _uiState.update { it.copy(selectedStrategy = strategyId) }
    }

    fun refreshActiveTab() {
        loadTab(_uiState.value.activeTab)
    }

    fun loadTab(tab: ResearchTab = _uiState.value.activeTab) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val s = _uiState.value
            val online = s.isOnline
            when (tab) {
                ResearchTab.OVERVIEW -> {
                    val res = repository.loadOverview(online)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            overview = res.data,
                            registryVersions = res.data.registrySnapshot,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.DATA_EXPLORER -> {
                    val res = repository.loadDatasets(online)
                    val first = s.selectedDataset ?: res.data.firstOrNull()
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            datasets = res.data,
                            selectedDataset = first,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                    if (first != null) selectDataset(first)
                }
                ResearchTab.FEATURE_LAB -> {
                    val res = repository.loadIndicators(online, s.selectedSymbol, s.selectedTimeframe)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            indicators = res.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.STRUCTURE_LAB -> {
                    val res = repository.loadMarketStructure(
                        online, s.selectedSymbol, s.selectedTimeframe,
                        s.swingRadius, s.equalHlToleranceAtr, s.minFvgAtr,
                    )
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            marketStructure = res.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.REGIME_RESEARCH -> {
                    val res = repository.loadRegimeResearch(online, s.selectedSymbol, s.selectedTimeframe)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            regimeResearch = res.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.STRATEGY_LIBRARY -> {
                    val res = repository.loadStrategiesAndManifests(online)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            strategies = res.data.first,
                            manifestStatus = res.data.second,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.SIGNAL_DIAGNOSTICS -> {
                    val res = repository.loadSignalDiagnostics(online, s.signalSymbolFilter)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            signals = res.data.first,
                            arbitrationClusters = res.data.second,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.BACKTEST_STUDIO, ResearchTab.PORTFOLIO_BACKTESTER, ResearchTab.EXECUTION_ATTRIBUTION -> {
                    val res = repository.loadBacktests(online)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            backtests = res.data,
                            selectedBacktest = it.selectedBacktest ?: res.data.firstOrNull(),
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.OPTIMIZATION_SWEEPS -> {
                    val res = repository.runSweep(online, s.selectedStrategy, s.selectedSymbol, "optuna", 5)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            sweepResult = res.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.WALK_FORWARD_CV, ResearchTab.MONTE_CARLO_STRESS, ResearchTab.OVERFITTING_DSR_PBO -> {
                    val valRes = if (s.validation == null) {
                        repository.runValidation(online, s.selectedStrategy, s.selectedSymbol, s.selectedTimeframe)
                    } else null
                    val holdRes = repository.loadHoldouts(online)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            validation = valRes?.data ?: it.validation,
                            holdouts = holdRes.data,
                            sourceLabel = holdRes.sourceLabel,
                            feedState = holdRes.feedState,
                            statusBanner = holdRes.errorMessage ?: valRes?.errorMessage,
                        )
                    }
                }
                ResearchTab.EXPERIMENT_TRACKER -> {
                    val res = repository.loadExperiments(online)
                    val firstId = s.selectedExperimentId ?: res.data.firstOrNull()?.experimentId
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            experiments = res.data,
                            selectedExperimentId = firstId,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                    if (firstId != null) selectExperiment(firstId)
                }
                ResearchTab.SELF_IMPROVEMENT -> {
                    val res = repository.loadSelfImprovementCycles(online)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            selfImprovementCycles = res.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.SHADOW_MONITOR -> {
                    val res = repository.loadShadowData(online)
                    val regRes = repository.loadRegistryVersions(online)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            shadowEvaluations = res.data.first,
                            shadowPositions = res.data.second,
                            registryVersions = regRes.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
                ResearchTab.STRATEGY_REGISTRY, ResearchTab.CHAMPION_CHALLENGER -> {
                    val regRes = repository.loadRegistryVersions(online)
                    val shRes = repository.loadShadowData(online)
                    val firstId = s.selectedRegistryVersionId ?: regRes.data.firstOrNull()?.versionId
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            registryVersions = regRes.data,
                            shadowEvaluations = shRes.data.first,
                            selectedRegistryVersionId = firstId,
                            sourceLabel = regRes.sourceLabel,
                            feedState = regRes.feedState,
                            statusBanner = regRes.errorMessage,
                        )
                    }
                    if (firstId != null) loadRegistryApprovals(firstId)
                }
                ResearchTab.AI_RESEARCH_LAB -> {
                    val res = repository.loadAgentLab(online)
                    val firstRun = s.selectedAgentRunId ?: res.data.second.firstOrNull()?.runId
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            agentGatewayStatus = res.data.first,
                            agentRuns = res.data.second,
                            selectedAgentRunId = firstRun,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                    if (firstRun != null) selectAgentRun(firstRun)
                }
                ResearchTab.REPORTS_EXPORT -> {
                    val res = repository.generateReport(online, "ULTRON Quantitative Ecosystem Report", true, true)
                    _uiState.update {
                        it.copy(
                            isLoading = false,
                            reportSummary = res.data,
                            sourceLabel = res.sourceLabel,
                            feedState = res.feedState,
                            statusBanner = res.errorMessage,
                        )
                    }
                }
            }
        }
    }

    // Workflow 2 action
    fun selectDataset(dataset: DatasetItem) {
        viewModelScope.launch {
            val res = repository.loadDatasetQuality(_uiState.value.isOnline, dataset)
            _uiState.update {
                it.copy(
                    selectedDataset = dataset,
                    qualityReport = res.data.first,
                    barPreviews = res.data.second,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: it.statusBanner,
                )
            }
        }
    }

    // Workflow 4 action
    fun recalculateStructure(swingRadius: Int, equalHlTol: Double, minFvg: Double) {
        val clamped = swingRadius.coerceIn(1, 10)
        _uiState.update {
            it.copy(swingRadius = clamped, equalHlToleranceAtr = equalHlTol, minFvgAtr = minFvg)
        }
        viewModelScope.launch {
            val s = _uiState.value
            val res = repository.loadMarketStructure(
                s.isOnline, s.selectedSymbol, s.selectedTimeframe, clamped, equalHlTol, minFvg,
            )
            _uiState.update {
                it.copy(
                    marketStructure = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage,
                )
            }
        }
    }

    // Workflow 6 action
    fun toggleStrategy(strategyId: String, target: String, enabled: Boolean) {
        viewModelScope.launch {
            val res = repository.toggleStrategy(_uiState.value.isOnline, strategyId, target, enabled)
            _uiState.update { cur ->
                val updated = cur.strategies.map {
                    if (it.strategyId == strategyId) res.data else it
                }
                cur.copy(
                    strategies = updated,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Updated $strategyId ($target=$enabled)",
                )
            }
        }
    }

    // Workflow 7 action
    fun setSignalSymbolFilter(symbol: String) {
        _uiState.update { it.copy(signalSymbolFilter = symbol) }
        loadTab(ResearchTab.SIGNAL_DIAGNOSTICS)
    }

    // Workflow 8 action
    fun runBacktest(
        strategyId: String,
        symbol: String,
        timeframe: Timeframe,
        initialCapital: Double,
        spreadMult: Double,
        slippagePips: Double,
        delayBars: Int,
        includeSwap: Boolean,
        includeWeekendGaps: Boolean,
    ) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.runBacktest(
                isOnline = _uiState.value.isOnline,
                strategyIds = listOf(strategyId),
                symbols = listOf(symbol),
                timeframe = timeframe,
                initialCapital = initialCapital,
                spreadMult = spreadMult,
                slippagePips = slippagePips,
                delayBars = delayBars,
                includeSwap = includeSwap,
                includeWeekendGaps = includeWeekendGaps,
            )
            _uiState.update { cur ->
                cur.copy(
                    isLoading = false,
                    backtests = listOf(res.data) + cur.backtests.filterNot { it.backtestId == res.data.backtestId },
                    selectedBacktest = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Backtest ${res.data.backtestId} complete",
                )
            }
        }
    }

    fun selectBacktest(backtest: BacktestRunItem) {
        _uiState.update { it.copy(selectedBacktest = backtest) }
    }

    // Workflow 9 actions
    fun togglePortfolioSymbol(symbol: String) {
        _uiState.update { cur ->
            val next = if (symbol in cur.portfolioSymbols && cur.portfolioSymbols.size > 1) {
                cur.portfolioSymbols - symbol
            } else {
                cur.portfolioSymbols + symbol
            }
            cur.copy(portfolioSymbols = next)
        }
    }

    fun togglePortfolioStrategy(strategyId: String) {
        _uiState.update { cur ->
            val next = if (strategyId in cur.portfolioStrategies && cur.portfolioStrategies.size > 1) {
                cur.portfolioStrategies - strategyId
            } else {
                cur.portfolioStrategies + strategyId
            }
            cur.copy(portfolioStrategies = next)
        }
    }

    fun runPortfolioBacktest() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val s = _uiState.value
            val res = repository.runBacktest(
                isOnline = s.isOnline,
                strategyIds = s.portfolioStrategies.toList(),
                symbols = s.portfolioSymbols.toList(),
                timeframe = s.selectedTimeframe,
                initialCapital = 100_000.0,
                spreadMult = 1.0,
                slippagePips = 0.5,
                delayBars = 0,
                includeSwap = true,
                includeWeekendGaps = true,
            )
            _uiState.update { cur ->
                cur.copy(
                    isLoading = false,
                    portfolioBacktest = res.data,
                    backtests = listOf(res.data) + cur.backtests,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Portfolio backtest ${res.data.backtestId} complete",
                )
            }
        }
    }

    // Workflow 10 action
    fun runSweep(strategyId: String, symbol: String, sweepType: String, nTrials: Int) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.runSweep(_uiState.value.isOnline, strategyId, symbol, sweepType, nTrials)
            _uiState.update {
                it.copy(
                    isLoading = false,
                    sweepResult = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Sweep ${res.data.experimentId} finished (${res.data.completedTrials}/${res.data.totalTrials} completed)",
                )
            }
        }
    }

    // Workflows 11, 12, 13 action
    fun runValidation(strategyId: String, symbol: String, timeframe: Timeframe) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.runValidation(_uiState.value.isOnline, strategyId, symbol, timeframe)
            val holdRes = repository.loadHoldouts(_uiState.value.isOnline)
            _uiState.update {
                it.copy(
                    isLoading = false,
                    validation = res.data,
                    holdouts = holdRes.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: holdRes.errorMessage ?: "Validation complete for $strategyId on $symbol",
                )
            }
        }
    }

    // Workflow 14 action
    fun selectExperiment(experimentId: String) {
        _uiState.update { it.copy(selectedExperimentId = experimentId) }
        viewModelScope.launch {
            val res = repository.loadExperimentTrials(_uiState.value.isOnline, experimentId)
            _uiState.update {
                it.copy(
                    experimentTrials = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: it.statusBanner,
                )
            }
        }
    }

    // Workflow 15 action
    fun runSelfImprovement(strategyId: String, symbol: String, minTrades: Int) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.runSelfImprovement(_uiState.value.isOnline, strategyId, symbol, minTrades)
            _uiState.update { cur ->
                cur.copy(
                    isLoading = false,
                    selfImprovementCycles = listOf(res.data) + cur.selfImprovementCycles,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Cycle ${res.data.cycleId}: ${res.data.outcome}",
                )
            }
        }
    }

    // Workflow 16 action
    fun stepShadow(strategyId: String, versionId: String) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.stepShadow(_uiState.value.isOnline, strategyId, versionId)
            _uiState.update { cur ->
                cur.copy(
                    isLoading = false,
                    shadowEvaluations = listOf(res.data) + cur.shadowEvaluations,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Shadow step complete (${res.data.recommendation})",
                )
            }
        }
    }

    // Workflow 17 actions
    fun setRegistryFilter(stateFilter: String) {
        _uiState.update { it.copy(registryStateFilter = stateFilter) }
    }

    fun selectRegistryVersion(versionId: String) {
        _uiState.update { it.copy(selectedRegistryVersionId = versionId) }
        loadRegistryApprovals(versionId)
    }

    private fun loadRegistryApprovals(versionId: String) {
        viewModelScope.launch {
            val res = repository.loadRegistryApprovals(_uiState.value.isOnline, versionId)
            _uiState.update {
                it.copy(
                    registryApprovals = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                )
            }
        }
    }

    fun createRegistryVersion(strategyId: String, version: String) {
        viewModelScope.launch {
            val res = repository.createRegistryVersion(_uiState.value.isOnline, strategyId, version)
            _uiState.update { cur ->
                cur.copy(
                    registryVersions = listOf(res.data) + cur.registryVersions,
                    selectedRegistryVersionId = res.data.versionId,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Created ${res.data.versionId} in DRAFT",
                )
            }
            loadRegistryApprovals(res.data.versionId)
        }
    }

    fun transitionRegistryVersion(versionId: String, targetState: RegistryState, rationale: String) {
        viewModelScope.launch {
            val res = repository.transitionRegistryVersion(_uiState.value.isOnline, versionId, targetState, rationale)
            _uiState.update { cur ->
                val updated = cur.registryVersions.map { if (it.versionId == versionId) res.data else it }
                cur.copy(
                    registryVersions = updated,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Transitioned $versionId -> ${res.data.state.wireValue}",
                )
            }
            loadRegistryApprovals(versionId)
        }
    }

    fun rollbackRegistryVersion(versionId: String, rationale: String) {
        viewModelScope.launch {
            val res = repository.rollbackRegistryVersion(_uiState.value.isOnline, versionId, rationale)
            _uiState.update { cur ->
                val updated = cur.registryVersions.map { if (it.versionId == versionId) res.data else it }
                cur.copy(
                    registryVersions = updated,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Rolled back $versionId -> ${res.data.state.wireValue}",
                )
            }
            loadRegistryApprovals(versionId)
        }
    }

    // Workflow 19 actions
    fun runAgents(symbol: String, timeframe: Timeframe) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.runAgents(_uiState.value.isOnline, symbol, timeframe)
            val firstId = res.data.firstOrNull()?.runId
            _uiState.update {
                it.copy(
                    isLoading = false,
                    agentRuns = res.data,
                    selectedAgentRunId = firstId,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "17-Agent advisory run completed",
                )
            }
            if (firstId != null) selectAgentRun(firstId)
        }
    }

    fun selectAgentRun(runId: String) {
        _uiState.update { it.copy(selectedAgentRunId = runId) }
        viewModelScope.launch {
            val res = repository.loadAgentEvidence(_uiState.value.isOnline, runId)
            _uiState.update {
                it.copy(
                    agentEvidence = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                )
            }
        }
    }

    // Workflow 21 actions
    fun generateReport(title: String, includeBacktests: Boolean, includeRegistry: Boolean) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true) }
            val res = repository.generateReport(_uiState.value.isOnline, title, includeBacktests, includeRegistry)
            _uiState.update {
                it.copy(
                    isLoading = false,
                    reportSummary = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Report summary generated",
                )
            }
        }
    }

    fun exportReport(format: String, title: String) {
        viewModelScope.launch {
            val res = repository.exportReport(_uiState.value.isOnline, format, title)
            _uiState.update {
                it.copy(
                    exportedReportFormat = format.lowercase(),
                    exportedReportContent = res.data,
                    sourceLabel = res.sourceLabel,
                    feedState = res.feedState,
                    statusBanner = res.errorMessage ?: "Exported ${format.uppercase()} preview",
                )
            }
        }
    }

    class Factory(private val repository: ResearchLabRepository) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T = ResearchLabViewModel(repository) as T
    }
}
