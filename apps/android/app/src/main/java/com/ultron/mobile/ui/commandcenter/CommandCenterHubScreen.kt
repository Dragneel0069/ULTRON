package com.ultron.mobile.ui.commandcenter

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.ultron.mobile.domain.DisplayTimezone
import com.ultron.mobile.domain.OperatingMode
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.network.WsChannel
import com.ultron.mobile.network.WsConnectionState
import com.ultron.mobile.ui.broker.Mt5ChartBar
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronRed

@Composable
fun CommandCenterHubScreen(
    state: CommandCenterUiState,
    supportedSymbols: List<String>,
    timezone: DisplayTimezone,
    baseUrl: String,
    wsStates: Map<WsChannel, WsConnectionState>,
    mt5ChartBars: List<Mt5ChartBar>,
    initialSection: CommandCenterSection = CommandCenterSection.OVERVIEW,
    onSelectSymbol: (String) -> Unit,
    onSelectTimeframe: (Timeframe) -> Unit,
    onToggleTimezone: () -> Unit,
    onRefresh: () -> Unit,
    onOpenServerSettings: () -> Unit,
    onReplayControl: (action: String, speed: Double?, seekIndex: Int?) -> Unit,
    onRunAiWorkflow: () -> Unit,
    onEvaluateSignals: () -> Unit,
    onSubmitManualOrder: (symbol: String, side: String, lots: Double, sl: Double, tp: Double?) -> Unit,
    onClosePosition: (positionId: String, exitPrice: Double?) -> Unit,
    onCancelOrder: (orderId: String) -> Unit,
    onReconcileOrder: (orderId: String) -> Unit,
    onToggleKillSwitch: (active: Boolean, reason: String) -> Unit,
    onCreateJournalEntry: (symbol: String, category: String, title: String, body: String, tags: List<String>, pnl: Double?) -> Unit,
    onDeleteJournalEntry: (entryId: String) -> Unit,
    onExportJournal: (format: String) -> Unit,
    onRequestConfirmToken: () -> Unit,
    onTransitionMode: (targetMode: OperatingMode, reason: String) -> Unit,
) {
    var selectedSection by remember(initialSection) { mutableStateOf(initialSection) }

    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                CommandCenterSection.entries.forEach { sec ->
                    FilterChip(
                        selected = selectedSection == sec,
                        onClick = { selectedSection = sec },
                        label = { Text(sec.title) },
                    )
                }
            }
        }

        item {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                supportedSymbols.forEach { sym ->
                    FilterChip(
                        selected = state.symbol == sym,
                        onClick = { onSelectSymbol(sym) },
                        label = { Text(sym) },
                    )
                }
            }
        }

        state.lastErrorMessage?.let { err ->
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = UltronRed.copy(alpha = 0.2f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = err,
                        color = UltronRed,
                        fontWeight = FontWeight.SemiBold,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.padding(10.dp),
                    )
                }
            }
        }

        state.lastActionMessage?.let { msg ->
            item {
                Card(
                    colors = CardDefaults.cardColors(containerColor = UltronEmerald.copy(alpha = 0.14f)),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text(
                        text = msg,
                        style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.padding(10.dp),
                    )
                }
            }
        }

        item {
            when (selectedSection) {
                CommandCenterSection.OVERVIEW -> OverviewSection(
                    state = state,
                    timezone = timezone,
                    onRefresh = onRefresh,
                    onOpenServerSettings = onOpenServerSettings,
                )
                CommandCenterSection.LIVE_CHARTS -> LiveChartsSection(
                    state = state,
                    timezone = timezone,
                    mt5ChartBars = mt5ChartBars,
                    onSelectTimeframe = onSelectTimeframe,
                    onToggleTimezone = onToggleTimezone,
                    onReplayControl = onReplayControl,
                )
                CommandCenterSection.MARKET_INTELLIGENCE -> MarketIntelligenceSection(state = state)
                CommandCenterSection.AI_ANALYSIS -> AiAnalysisSection(
                    state = state,
                    timezone = timezone,
                    onRunAiWorkflow = onRunAiWorkflow,
                )
                CommandCenterSection.SIGNAL_CENTER -> SignalCenterSection(
                    state = state,
                    timezone = timezone,
                    onEvaluateSignals = onEvaluateSignals,
                )
                CommandCenterSection.POSITIONS_ORDERS -> PositionsOrdersSection(
                    state = state,
                    timezone = timezone,
                    onSubmitManualOrder = onSubmitManualOrder,
                    onClosePosition = onClosePosition,
                    onCancelOrder = onCancelOrder,
                    onReconcileOrder = onReconcileOrder,
                )
                CommandCenterSection.RISK_CENTER -> RiskCenterSection(
                    state = state,
                    timezone = timezone,
                    onToggleKillSwitch = onToggleKillSwitch,
                )
                CommandCenterSection.ECONOMIC_CALENDAR -> EconomicCalendarSection(
                    state = state,
                    timezone = timezone,
                )
                CommandCenterSection.TRADE_JOURNAL -> TradeJournalSection(
                    state = state,
                    timezone = timezone,
                    onCreateEntry = onCreateJournalEntry,
                    onDeleteEntry = onDeleteJournalEntry,
                    onExportJournal = onExportJournal,
                )
                CommandCenterSection.PERFORMANCE_ANALYTICS -> PerformanceAnalyticsSection(state = state)
                CommandCenterSection.SYSTEM_HEALTH -> SystemHealthSection(
                    state = state,
                    wsStates = wsStates,
                )
                CommandCenterSection.SETTINGS -> SettingsSection(
                    state = state,
                    timezone = timezone,
                    baseUrl = baseUrl,
                    onRequestConfirmToken = onRequestConfirmToken,
                    onTransitionMode = onTransitionMode,
                    onToggleTimezone = onToggleTimezone,
                    onOpenServerSettings = onOpenServerSettings,
                )
            }
        }
    }
}
