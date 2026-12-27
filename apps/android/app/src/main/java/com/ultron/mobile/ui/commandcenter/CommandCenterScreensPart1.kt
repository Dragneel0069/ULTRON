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
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.DisplayTimezone
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.domain.UtcTimeFormatter
import com.ultron.mobile.ui.broker.Mt5ChartBar
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronRed
import java.util.Locale

@Composable
fun OverviewSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    onRefresh: () -> Unit,
    onOpenServerSettings: () -> Unit,
) {
    val portfolio = state.portfolio
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Portfolio Snapshot", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    Text(
                        text = portfolio?.feedState?.name ?: DataFeedState.FIXTURE.name,
                        style = MaterialTheme.typography.labelSmall,
                        color = UltronAmber,
                        fontWeight = FontWeight.Bold,
                    )
                }
                if (portfolio != null) {
                    Text("Account: ${portfolio.accountId} (${portfolio.currency})")
                    Text("Balance: $${String.format(Locale.US, "%,.2f", portfolio.balance)} | Equity: $${String.format(Locale.US, "%,.2f", portfolio.equity)}")
                    Text("Unrealized PnL: $${String.format(Locale.US, "%,.2f", portfolio.unrealizedPnl)} | Free Margin: $${String.format(Locale.US, "%,.2f", portfolio.freeMargin)}")
                    Text("As of: ${UtcTimeFormatter.format(portfolio.tsUtc, timezone)}", style = MaterialTheme.typography.bodySmall)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = onRefresh, enabled = !state.isBusy) {
                        Text("Refresh")
                    }
                    OutlinedButton(onClick = onOpenServerSettings) {
                        Text("Backend URL")
                    }
                }
            }
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Operational Summary", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                Text("Mode: ${state.operatingMode.name} | Kill Switch: ${if (state.riskLimits.killSwitchActive) "ACTIVE" else "ARMED/IDLE"}")
                Text("Open Positions: ${state.positions.count { it.status == "OPEN" }} | Orders: ${state.orders.size}")
                Text("Signals: ${state.signals.size} | Regime (${state.symbol}): ${state.regime?.dominantRegime ?: "-"}")
                state.latestTick?.let { tick ->
                    Text("Latest ${tick.symbol}: Bid ${tick.bid} / Ask ${tick.ask} (${tick.spreadPips}p) [${tick.feedState.name}]")
                }
            }
        }
    }
}

@Composable
fun LiveChartsSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    mt5ChartBars: List<Mt5ChartBar>,
    onSelectTimeframe: (Timeframe) -> Unit,
    onToggleTimezone: () -> Unit,
    onReplayControl: (action: String, speed: Double?, seekIndex: Int?) -> Unit,
) {
    val replay = state.replayState
    val visibleBars = if (replay.active) {
        state.bars.take(replay.cursorIndex.coerceIn(1, state.bars.size.coerceAtLeast(1)))
            .map { it.copy(feedState = DataFeedState.REPLAY) }
    } else {
        state.bars
    }
    val effectiveFeed = if (replay.active) DataFeedState.REPLAY else (visibleBars.lastOrNull()?.feedState ?: DataFeedState.FIXTURE)

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Timeframe.entries.forEach { tf ->
                FilterChip(
                    selected = state.timeframe == tf,
                    onClick = { onSelectTimeframe(tf) },
                    label = { Text(tf.wireValue) },
                )
            }
            OutlinedButton(onClick = onToggleTimezone) {
                Text("TZ: ${timezone.label}")
            }
        }

        CandlestickChart(
            bars = visibleBars,
            structure = state.structure,
            feedState = effectiveFeed,
            timezone = timezone,
        )

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text("Deterministic Replay Engine", fontWeight = FontWeight.Bold)
                    Text(
                        text = if (replay.active) "REPLAY (${replay.cursorIndex}/${replay.totalBars})" else "STANDBY",
                        style = MaterialTheme.typography.labelSmall,
                        color = UltronAmber,
                    )
                }
                Row(
                    modifier = Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Button(onClick = { onReplayControl("step", null, null) }) { Text("Step") }
                    OutlinedButton(
                        onClick = { onReplayControl(if (replay.paused) "resume" else "pause", null, null) },
                    ) {
                        Text(if (replay.paused) "Resume" else "Pause")
                    }
                    OutlinedButton(onClick = { onReplayControl("reset", null, null) }) { Text("Reset") }
                    listOf(0.5, 1.0, 2.0, 4.0).forEach { spd ->
                        FilterChip(
                            selected = replay.speedMultiplier == spd,
                            onClick = { onReplayControl("speed", spd, null) },
                            label = { Text("${spd}x") },
                        )
                    }
                }
                if (state.bars.size > 1) {
                    Slider(
                        value = replay.cursorIndex.toFloat().coerceIn(1f, state.bars.size.toFloat()),
                        onValueChange = { onReplayControl("seek", null, it.toInt()) },
                        valueRange = 1f..state.bars.size.toFloat(),
                    )
                }
            }
        }

        if (mt5ChartBars.isNotEmpty()) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("MT5 Bridge Chart Preview (${mt5ChartBars.size} bars)", fontWeight = FontWeight.Bold)
                    mt5ChartBars.takeLast(3).reversed().forEach { b ->
                        Text(
                            "${b.symbol} ${UtcTimeFormatter.format(b.openTimeUtc, timezone)} O:${b.open} H:${b.high} L:${b.low} C:${b.close} [${b.feedState.name}]",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}

@Composable
fun MarketIntelligenceSection(
    state: CommandCenterUiState,
) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        state.indicators?.let { ind ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("Zero-Lookahead Indicators (${ind.symbol} ${ind.timeframe.wireValue})", fontWeight = FontWeight.Bold)
                    Text("RSI(14): ${String.format(Locale.US, "%.2f", ind.rsi14)} | ADX(14): ${String.format(Locale.US, "%.2f", ind.adx14)}")
                    Text("EMA20: ${String.format(Locale.US, "%.4f", ind.ema20)} | EMA50: ${String.format(Locale.US, "%.4f", ind.ema50)}")
                    Text("ATR(14): ${String.format(Locale.US, "%.4f", ind.atr14)} | MACD Hist: ${String.format(Locale.US, "%.4f", ind.macdHistogram)}")
                    Text("Feed: ${ind.feedState.name}", style = MaterialTheme.typography.labelSmall)
                }
            }
        }

        state.structure?.let { st ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("MarketStructureSnapshot (${st.symbol})", fontWeight = FontWeight.Bold)
                    Text("Trend Bias: ${st.trendBias} | BOS: ${st.bosCount} | CHoCH: ${st.chochCount} | FVG: ${st.fvgCount}")
                    Text("Swing High: ${String.format(Locale.US, "%.4f", st.swingHigh)} | Swing Low: ${String.format(Locale.US, "%.4f", st.swingLow)}")
                    st.liquiditySweepPrice?.let { sweep ->
                        Text("Liquidity Sweep: ${String.format(Locale.US, "%.4f", sweep)}", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }

        state.fxGoldIntel?.let { intel ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("FX & Gold Intelligence (${intel.symbol})", fontWeight = FontWeight.Bold)
                    Text("DXY Corr: ${intel.dxyCorrelation} | Session: ${intel.sessionName}")
                    Text("Real Yield: ${intel.realYieldImpact}")
                    Text("Carry: ${intel.carryBias} | Vol Pct: ${intel.volatilityPercentile}%")
                }
            }
        }

        state.regime?.let { reg ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("10-Regime Engine (${reg.symbol})", fontWeight = FontWeight.Bold)
                    Text("Dominant: ${reg.dominantRegime} | NO_TRADE: ${reg.noTradeRecommended}", fontWeight = FontWeight.SemiBold)
                    reg.probabilities.forEach { (name, prob) ->
                        Text("$name: ${String.format(Locale.US, "%.1f", prob * 100)}%", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
fun AiAnalysisSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    onRunAiWorkflow: () -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("LLM Gateway & 17-Agent Workflow", fontWeight = FontWeight.Bold)
                Text("Provider: ${state.llmGateway.provider} | Mode: ${state.llmGateway.mode}")
                Text("Agents: ${state.llmGateway.agentCount} | Healthy: ${state.llmGateway.healthy} | Advisory Only (Zero Execution)")
                Button(onClick = onRunAiWorkflow, enabled = !state.isBusy) {
                    Text("Run 17-Agent Analysis (${state.symbol})")
                }
            }
        }

        state.agentRuns.forEach { run ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("${run.agentId} (${run.symbol}) • ${run.providerMode}", fontWeight = FontWeight.Bold)
                    Text(run.summary, style = MaterialTheme.typography.bodySmall)
                    Text("Bull Thesis: ${run.bullThesis}", style = MaterialTheme.typography.bodySmall, color = UltronEmerald)
                    Text("Bear Thesis: ${run.bearThesis}", style = MaterialTheme.typography.bodySmall, color = UltronRed)
                    Text(
                        "Uncertainty: ${(run.uncertainty * 100).toInt()}% | Evidence: ${run.evidenceIds.joinToString(", ")} | ${UtcTimeFormatter.format(run.createdAtUtc, timezone)}",
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            }
        }

        if (state.agentEvidence.isNotEmpty()) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("Evidence Citations", fontWeight = FontWeight.Bold)
                    state.agentEvidence.forEach { ev ->
                        Text("[${ev.evidenceId}] (${ev.sourceType}) ${ev.excerpt}", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}

@Composable
fun SignalCenterSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    onEvaluateSignals: () -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Button(onClick = onEvaluateSignals, enabled = !state.isBusy) {
            Text("Evaluate Signals (${state.symbol})")
        }

        state.arbitrationClusters.forEach { cl ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("SignalArbitrator: ${cl.clusterName}", fontWeight = FontWeight.Bold)
                    Text("Direction: ${cl.netDirection} | Conflicts: ${cl.conflictCount} | Winner: ${cl.winnerSignalId}")
                    Text("Symbols: ${cl.symbols.joinToString(", ")}", style = MaterialTheme.typography.bodySmall)
                }
            }
        }

        state.signals.forEach { sig ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${sig.symbol} • ${sig.direction}", fontWeight = FontWeight.Bold)
                        Text(sig.feedState.name, style = MaterialTheme.typography.labelSmall, color = UltronAmber)
                    }
                    Text("Strategy: ${sig.strategyId} | Conf: ${(sig.confidence * 100).toInt()}%")
                    Text("Entry: ${sig.entryPrice} | SL: ${sig.stopLoss} | TP: ${sig.takeProfit}")
                    Text(UtcTimeFormatter.format(sig.tsUtc, timezone), style = MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}

@Composable
fun PositionsOrdersSection(
    state: CommandCenterUiState,
    timezone: DisplayTimezone,
    onSubmitManualOrder: (symbol: String, side: String, lots: Double, sl: Double, tp: Double?) -> Unit,
    onClosePosition: (positionId: String, exitPrice: Double?) -> Unit,
    onCancelOrder: (orderId: String) -> Unit,
    onReconcileOrder: (orderId: String) -> Unit,
) {
    var side by remember { mutableStateOf("BUY") }
    var lotsText by remember { mutableStateOf("0.10") }
    var slText by remember { mutableStateOf("2630.0") }
    var tpText by remember { mutableStateOf("2670.0") }

    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Card(modifier = Modifier.fillMaxWidth()) {
            Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Manual Paper Order (Mandatory Stop Loss)", fontWeight = FontWeight.Bold)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("BUY", "SELL").forEach { s ->
                        FilterChip(selected = side == s, onClick = { side = s }, label = { Text(s) })
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = lotsText,
                        onValueChange = { lotsText = it },
                        label = { Text("Lots") },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedTextField(
                        value = slText,
                        onValueChange = { slText = it },
                        label = { Text("Stop Loss (>0)") },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedTextField(
                        value = tpText,
                        onValueChange = { tpText = it },
                        label = { Text("Take Profit") },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                }
                Button(
                    onClick = {
                        val lots = lotsText.toDoubleOrNull() ?: 0.0
                        val sl = slText.toDoubleOrNull() ?: 0.0
                        val tp = tpText.toDoubleOrNull()
                        onSubmitManualOrder(state.symbol, side, lots, sl, tp)
                    },
                ) {
                    Text("Submit Paper Order (${state.symbol})")
                }
            }
        }

        Text("Positions (${state.positions.size})", fontWeight = FontWeight.Bold)
        state.positions.forEach { pos ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${pos.symbol} ${pos.side} ${pos.lots} lots", fontWeight = FontWeight.Bold)
                        Text(pos.status, style = MaterialTheme.typography.labelSmall)
                    }
                    Text("Entry: ${pos.entryPrice} | Cur: ${pos.currentPrice} | SL: ${pos.stopLoss}")
                    Text("Unrealized: $${String.format(Locale.US, "%.2f", pos.unrealizedPnl)} | Opened: ${UtcTimeFormatter.format(pos.openedAtUtc, timezone)}", style = MaterialTheme.typography.bodySmall)
                    if (pos.status == "OPEN") {
                        OutlinedButton(onClick = { onClosePosition(pos.positionId, pos.currentPrice) }) {
                            Text("Close Position")
                        }
                    }
                }
            }
        }

        Text("14-State Order Book (${state.orders.size})", fontWeight = FontWeight.Bold)
        state.orders.forEach { ord ->
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${ord.symbol} ${ord.side} ${ord.requestedLots}L", fontWeight = FontWeight.Bold)
                        Text(ord.status, style = MaterialTheme.typography.labelSmall, color = UltronAmber)
                    }
                    Text("SL: ${ord.stopLoss} | Fill: ${ord.avgFillPrice ?: "-"} | ${ord.reason}", style = MaterialTheme.typography.bodySmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { onCancelOrder(ord.orderId) }) { Text("Cancel") }
                        OutlinedButton(onClick = { onReconcileOrder(ord.orderId) }) { Text("Reconcile") }
                    }
                }
            }
        }

        if (state.selectedOrderEvents.isNotEmpty()) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text("Order State Event Timeline", fontWeight = FontWeight.Bold)
                    state.selectedOrderEvents.forEach { ev ->
                        Text("${ev.fromStatus ?: "START"} -> ${ev.toStatus}: ${ev.reason}", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}
