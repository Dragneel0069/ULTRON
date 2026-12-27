package com.ultron.mobile.ui.commandcenter

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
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
import com.ultron.mobile.domain.UtcTimeFormatter
import com.ultron.mobile.network.WsChannel
import com.ultron.mobile.network.WsConnectionState
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronRed
import java.util.Locale

@Composable
fun RiskCenterSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    onToggleKillSwitch: (active: Boolean, reason: String) -> Unit,
) {
    val limits = state.riskLimits
    val exp = state.riskExposure

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(
            colors = CardDefaults.cardColors(
                containerColor = if (limits.killSwitchActive) UltronRed.copy(alpha = 0.2f) else MaterialTheme.colorScheme.surface,
            ),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    text = "Emergency Kill Switch: ${if (limits.killSwitchActive) "ACTIVE (HALTED)" else "INACTIVE"}",
                    fontWeight = FontWeight.Bold,
                    color = if (limits.killSwitchActive) UltronRed else UltronEmerald,
                )
                Text("Current Mode: ${limits.operatingMode.name} (Triggering auto-downgrades to SIGNAL_ONLY)", style = MaterialTheme.typography.bodySmall)
                if (limits.killSwitchReason.isNotBlank()) {
                    Text("Reason: ${limits.killSwitchReason}", style = MaterialTheme.typography.bodySmall)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = { onToggleKillSwitch(true, "Manual operator emergency halt") },
                        colors = ButtonDefaults.buttonColors(containerColor = UltronRed),
                        enabled = !limits.killSwitchActive,
                    ) {
                        Text("Trigger Kill Switch")
                    }
                    OutlinedButton(
                        onClick = { onToggleKillSwitch(false, "Operator reset") },
                        enabled = limits.killSwitchActive,
                    ) {
                        Text("Reset Kill Switch")
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Deterministic Risk Limits", fontWeight = FontWeight.Bold)
                Text("Max Risk/Trade: ${limits.maxRiskPerTradePct}% | Max Daily Loss: ${limits.maxDailyLossPct}%")
                Text("Max Drawdown Halt: ${limits.maxDrawdownHaltPct}% | Max Open Positions: ${limits.maxOpenPositions}")
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Portfolio & Cluster Exposure", fontWeight = FontWeight.Bold)
                Text("Total Exposure: ${exp.totalExposurePct}% | USD_XAU_CLUSTER: ${exp.usdXauClusterPct}%")
                Text("Open Positions: ${exp.openPositionsCount} | Equity: $${String.format(Locale.US, "%,.2f", exp.equity)}")
                exp.currencyExposure.forEach { (ccy, pct) ->
                    Text("$ccy: $pct%", style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        Text("Risk Decisions (${state.riskDecisions.size})", fontWeight = FontWeight.Bold)
        state.riskDecisions.forEach { dec ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        "${dec.symbol} • ${if (dec.approved) "APPROVED" else "VETOED"} (${dec.approvedLots}L)",
                        fontWeight = FontWeight.Bold,
                        color = if (dec.approved) UltronEmerald else UltronRed,
                    )
                    Text("Risk: ${dec.estimatedRiskPct}% | ${UtcTimeFormatter.format(dec.decidedAtUtc, timezone)}", style = MaterialTheme.typography.bodySmall)
                    if (dec.vetoReasons.isNotEmpty()) {
                        Text("Vetoes: ${dec.vetoReasons.joinToString(", ")}", style = MaterialTheme.typography.bodySmall, color = UltronRed)
                    }
                }
            }
        }
    }
}

@Composable
fun EconomicCalendarSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (state.blackouts.isNotEmpty()) {
            Text("Event Blackout Windows", fontWeight = FontWeight.Bold)
            state.blackouts.forEach { blk ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("[${blk.currency}] ${blk.title} (${if (blk.active) "ACTIVE" else "UPCOMING"})", fontWeight = FontWeight.SemiBold)
                        Text("${UtcTimeFormatter.format(blk.startUtc, timezone)} -> ${UtcTimeFormatter.format(blk.endUtc, timezone)}", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }

        Text("Point-in-Time Calendar Events (${state.calendarEvents.size})", fontWeight = FontWeight.Bold)
        state.calendarEvents.forEach { evt ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("[${evt.currency}] ${evt.title}", fontWeight = FontWeight.SemiBold)
                        Text(evt.impact, style = MaterialTheme.typography.labelSmall, color = UltronAmber)
                    }
                    Text("Event: ${UtcTimeFormatter.format(evt.eventTimeUtc, timezone)}", style = MaterialTheme.typography.bodySmall)
                    Text("Available: ${UtcTimeFormatter.format(evt.availableAtUtc, timezone)}", style = MaterialTheme.typography.labelSmall)
                    Text("Forecast: ${evt.forecast ?: "-"} | Prev: ${evt.previous ?: "-"} | Actual: ${evt.actual ?: "Pending"}", style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        if (state.macroSeries.isNotEmpty()) {
            Text("Macro Series", fontWeight = FontWeight.Bold)
            state.macroSeries.forEach { m ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(12.dp)) {
                        Text("[${m.currency}] ${m.name} (${m.seriesId})", fontWeight = FontWeight.SemiBold)
                        Text("Latest: ${m.latestValue} | Previous: ${m.previousValue}", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
fun TradeJournalSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    onCreateEntry: (symbol: String, category: String, title: String, body: String, tags: List<String>, pnl: Double?) -> Unit,
    onDeleteEntry: (entryId: String) -> Unit,
    onExportJournal: (format: String) -> Unit,
) {
    var title by remember { mutableStateOf("") }
    var body by remember { mutableStateOf("") }
    var tagsText by remember { mutableStateOf("XAUUSD, review") }
    var pnlText by remember { mutableStateOf("") }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("New Journal Entry (${state.symbol})", fontWeight = FontWeight.Bold)
                OutlinedTextField(
                    value = title,
                    onValueChange = { title = it },
                    label = { Text("Title") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = body,
                    onValueChange = { body = it },
                    label = { Text("Observation / Post-Trade Notes") },
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = tagsText,
                        onValueChange = { tagsText = it },
                        label = { Text("Tags (comma-sep)") },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedTextField(
                        value = pnlText,
                        onValueChange = { pnlText = it },
                        label = { Text("Realized PnL") },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = {
                            val tags = tagsText.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                            onCreateEntry(state.symbol, "TRADE_NOTE", title, body, tags, pnlText.toDoubleOrNull())
                            title = ""
                            body = ""
                        },
                        enabled = title.isNotBlank() && body.isNotBlank(),
                    ) {
                        Text("Save Entry")
                    }
                    OutlinedButton(onClick = { onExportJournal("csv") }) { Text("Export CSV") }
                    OutlinedButton(onClick = { onExportJournal("json") }) { Text("Export JSON") }
                }
            }
        }

        state.journalExportPreview?.let { preview ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp)) {
                    Text("Export Preview", fontWeight = FontWeight.Bold)
                    Text(preview.take(500), style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        state.journalEntries.forEach { entry ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("[${entry.symbol}] ${entry.title}", fontWeight = FontWeight.Bold)
                        OutlinedButton(onClick = { onDeleteEntry(entry.entryId) }) { Text("Delete") }
                    }
                    Text(entry.body, style = MaterialTheme.typography.bodySmall)
                    Text(
                        "Tags: ${entry.tags.joinToString(", ")} | PnL: ${entry.realizedPnl ?: "-"} | ${UtcTimeFormatter.format(entry.createdAtUtc, timezone)}",
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            }
        }
    }
}

@Composable
fun PerformanceAnalyticsSection(
    state: CommandCenterUiState,
) {
    val m = state.performanceMetrics
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        EquityCurveChart(points = state.equityCurve)
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Execution Attribution & Analytics", fontWeight = FontWeight.Bold)
                Text("Total Return: ${m.totalReturnPct}% | Net PnL: $${String.format(Locale.US, "%,.2f", m.netPnl)}")
                Text("Win Rate: ${m.winRatePct}% | Profit Factor: ${m.profitFactor} | Sharpe: ${m.sharpeRatio}")
                Text("Max Drawdown: ${m.maxDrawdownPct}% | Total Trades: ${m.totalTrades}")
            }
        }
    }
}

@Composable
fun SystemHealthSection(
    state: CommandCenterUiState,
    wsStates: Map<WsChannel, WsConnectionState>,
) {
    val h = state.systemHealth
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Probes & Runtime", fontWeight = FontWeight.Bold)
                Text("Live: ${h.liveStatus} | Ready: ${h.readyStatus}")
                Text("Core DB: ${h.coreDb} | Lab DB: ${h.labDb}")
                Text("Mode: ${h.operatingMode.name} | LIVE_AUTOMATIC enabled: ${h.enableLiveAutomatic}")
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Adapter Capabilities", fontWeight = FontWeight.Bold)
                h.adapterCapabilities.forEach { cap ->
                    Text("• $cap", style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("WebSocket Channels & Subscribers", fontWeight = FontWeight.Bold)
                wsStates.forEach { (ch, st) ->
                    val subs = h.wsSubscribers[ch.name.lowercase()] ?: 0
                    Text("${ch.path}: $st (backend subs: $subs)", style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Prometheus /metrics Preview", fontWeight = FontWeight.Bold)
                Text(h.prometheusPreview.ifBlank { "No metrics fetched" }, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
fun SettingsSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    baseUrl: String,
    onRequestConfirmToken: () -> Unit,
    onTransitionMode: (targetMode: OperatingMode, reason: String) -> Unit,
    onToggleTimezone: () -> Unit,
    onOpenServerSettings: () -> Unit,
) {
    var reason by remember { mutableStateOf("Operator mode change") }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("8-Mode Operating State Machine", fontWeight = FontWeight.Bold)
                Text("Active Mode: ${state.operatingMode.name}", color = UltronEmerald, fontWeight = FontWeight.SemiBold)
                Text("ULTRON_ENABLE_LIVE_AUTOMATIC = ${state.enableLiveAutomatic} (hard-locked false)", style = MaterialTheme.typography.bodySmall)
                OutlinedTextField(
                    value = reason,
                    onValueChange = { reason = it },
                    label = { Text("Transition Reason") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = onRequestConfirmToken) {
                        Text("Issue 30s SEMI_AUTOMATIC Token")
                    }
                }
                state.confirmToken?.let { tok ->
                    Text(
                        "Token: $tok (exp: ${state.confirmTokenExpiresAtUtc?.let { UtcTimeFormatter.format(it, timezone) } ?: "-"})",
                        style = MaterialTheme.typography.labelSmall,
                        color = UltronAmber,
                    )
                }
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    OperatingMode.entries.forEach { mode ->
                        FilterChip(
                            selected = state.operatingMode == mode,
                            onClick = { onTransitionMode(mode, reason) },
                            label = { Text(mode.name) },
                        )
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Display & Backend Settings", fontWeight = FontWeight.Bold)
                Text("Display Timezone: ${timezone.label} | Backend: $baseUrl", style = MaterialTheme.typography.bodySmall)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = onToggleTimezone) { Text("Toggle UTC / IST") }
                    OutlinedButton(onClick = onOpenServerSettings) { Text("Configure Backend URL") }
                }
            }
        }

        if (state.modeAuditHistory.isNotEmpty()) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("Mode Audit History", fontWeight = FontWeight.Bold)
                    state.modeAuditHistory.take(8).forEach { aud ->
                        Text("${aud.fromMode} -> ${aud.toMode} (${aud.reason})", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}
