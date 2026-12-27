package com.ultron.mobile.ui.research

import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Button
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.ultron.mobile.domain.Timeframe
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronCyan
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronGold
import com.ultron.mobile.ui.theme.UltronRed
import java.util.Locale

// 14. Experiment Tracker
@Composable
fun ExperimentTrackerSection(
    state: ResearchUiState,
    onSelectExperiment: (String) -> Unit,
    onRefresh: () -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Experiments (${state.experiments.size})") {
            OutlinedButton(onClick = onRefresh, modifier = Modifier.fillMaxWidth()) {
                Text("Refresh Experiments")
            }
            state.experiments.forEach { exp ->
                val selected = exp.experimentId == state.selectedExperimentId
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onSelectExperiment(exp.experimentId) }
                        .padding(vertical = 5.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "${exp.name} (${exp.strategyId})",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = if (selected) FontWeight.Bold else FontWeight.SemiBold,
                            color = if (selected) UltronGold else MaterialTheme.colorScheme.onSurface,
                        )
                        StatusBadge(exp.status, UltronEmerald)
                    }
                    Text(
                        text = "mlflow_run_id: ${exp.mlflowRunId} | artifact: ${exp.artifactPath}",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }

        SectionCard(title = "Trial Drill-Down (${state.selectedExperimentId ?: "None"})") {
            if (state.experimentTrials.isEmpty()) {
                Text("Select an experiment to inspect trials.", style = MaterialTheme.typography.bodySmall)
            } else {
                state.experimentTrials.forEach { tr ->
                    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text("#${tr.trialNumber} ${tr.paramsSummary}", style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace, modifier = Modifier.weight(1f))
                            StatusBadge(
                                text = tr.status,
                                color = when (tr.status) {
                                    "COMPLETED" -> UltronEmerald
                                    "TIMEOUT" -> UltronAmber
                                    else -> UltronRed
                                },
                            )
                        }
                        if (!tr.failureReason.isNullOrBlank()) {
                            Text("failure_reason: ${tr.failureReason}", style = MaterialTheme.typography.labelSmall, color = UltronRed)
                        }
                    }
                }
            }
        }
    }
}

// 15. 6-Layer Self-Improvement Engine
@Composable
fun SelfImprovementSection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onRunCycle: (String, String, Int) -> Unit,
) {
    var minTradesText by remember { mutableStateOf("30") }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        GuardrailBanner(
            title = "Layer 6 Governance Guardrail (N >= 30)",
            message = "SelfImprovementEngine NEVER rewrites production code, NEVER relaxes risk limits, and NEVER auto-promotes to LIVE_CHAMPION. Challengers enter PENDING_APPROVAL for ADMIN review.",
            color = UltronAmber,
        )

        SectionCard(title = "Run 6-Layer Self-Improvement Cycle") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            OutlinedTextField(
                value = minTradesText,
                onValueChange = { minTradesText = it },
                label = { Text("min_trades_for_diagnosis (N >= 30 guard)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Button(
                onClick = {
                    val n = (minTradesText.toIntOrNull() ?: 30)
                    onRunCycle(state.selectedStrategy, state.selectedSymbol, n)
                },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Run 6-Layer Cycle")
            }
        }

        SectionCard(title = "Self-Improvement Cycles History (${state.selfImprovementCycles.size})") {
            state.selfImprovementCycles.forEach { cy ->
                Column(modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("${cy.cycleId} · ${cy.strategyId} (${cy.symbol})", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                        StatusBadge(
                            text = cy.outcome,
                            color = when (cy.outcome) {
                                "CHALLENGER_PENDING_APPROVAL" -> UltronGold
                                "NO_IMPROVEMENT_JUSTIFIED" -> UltronCyan
                                else -> UltronRed
                            },
                        )
                    }
                    Text(
                        "Trades: ${cy.observedTrades} (min ${cy.minTradesForDiagnosis}) | ${cy.diagnosisSummary}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}

// 16. Shadow Trading Monitor
@Composable
fun ShadowMonitorSection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onStepShadow: (String, String) -> Unit,
) {
    val shadowVersions = state.registryVersions.ifEmpty {
        listOf(RegistryVersionItem("ver-dbk-102", "donchian_breakout", "1.0.2", RegistryState.SHADOW_ACTIVE, "0".repeat(64), 1.6, 3.8, ""))
    }
    var selectedVersionId by remember(shadowVersions) { mutableStateOf(shadowVersions.first().versionId) }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Shadow Evaluation Controls") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            Text("Version Selector", style = MaterialTheme.typography.labelMedium)
            Row(modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                shadowVersions.take(8).forEach { v ->
                    FilterChip(
                        selected = v.versionId == selectedVersionId,
                        onClick = { selectedVersionId = v.versionId },
                        label = { Text("${v.versionId} (${v.state.wireValue})") },
                    )
                }
            }
            Button(
                onClick = { onStepShadow(state.selectedStrategy, selectedVersionId) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Step Shadow Eval")
            }
        }

        SectionCard(title = "Shadow Evaluations (${state.shadowEvaluations.size})") {
            state.shadowEvaluations.forEach { ev ->
                Column(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text("${ev.versionId} · ${ev.strategyId}", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                        StatusBadge(ev.recommendation, UltronCyan)
                    }
                    Text(
                        "trades=${ev.tradesCount} | net_pnl=${"%.2f".format(Locale.US, ev.netPnlAcct)} | SR=${"%.2f".format(Locale.US, ev.sharpeRatio)} | MaxDD=${"%.2f".format(Locale.US, ev.maxDrawdownPct)}%",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }

        SectionCard(title = "Shadow Positions (${state.shadowPositions.size})") {
            state.shadowPositions.forEach { p ->
                KeyValueRow(
                    key = "${p.symbol} ${p.side} ${p.lots} lots (${p.versionId})",
                    value = "uPnL ${"%.2f".format(Locale.US, p.unrealizedPnlAcct)}",
                    valueColor = if (p.unrealizedPnlAcct >= 0) UltronEmerald else UltronRed,
                )
            }
        }
    }
}

// 19. AI Research & Prompt Lab
@Composable
fun AiResearchLabSection(
    state: ResearchUiState,
    onSelectSymbol: (String) -> Unit,
    onRunAgents: (String, Timeframe) -> Unit,
    onSelectAgentRun: (String) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        GuardrailBanner(
            title = "AI Execution Isolation (Advisory Only)",
            message = "17-agent LLM workflows emit structured AgentReports only. Zero order-submission or risk-override capability.",
            color = UltronCyan,
        )

        state.agentGatewayStatus?.let { gw ->
            SectionCard(title = "LLM Gateway Status") {
                KeyValueRow("Mode", gw.mode, UltronGold)
                KeyValueRow("Active Agents", "${gw.activeAgents}")
                KeyValueRow("Budget Remaining", "${"%.1f".format(Locale.US, gw.budgetRemainingPct)}%")
                KeyValueRow("Advisory Only", "${gw.advisoryOnly}", UltronEmerald)
            }
        }

        SectionCard(title = "Trigger 17-Agent Research Run") {
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            Button(
                onClick = { onRunAgents(state.selectedSymbol, state.selectedTimeframe) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Run 17-Agent Analysis (${state.selectedSymbol})")
            }
        }

        SectionCard(title = "Agent Runs (${state.agentRuns.size})") {
            state.agentRuns.forEach { run ->
                val selected = run.runId == state.selectedAgentRunId
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onSelectAgentRun(run.runId) }
                        .padding(vertical = 5.dp),
                ) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(
                            text = "${run.agentId} (${run.symbol})",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = if (selected) FontWeight.Bold else FontWeight.SemiBold,
                            color = if (selected) UltronGold else MaterialTheme.colorScheme.onSurface,
                        )
                        StatusBadge("unc=${"%.2f".format(Locale.US, run.uncertainty)}", UltronAmber)
                    }
                    Text("prompt=${run.promptVersion} | ${run.summary}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }

        SectionCard(title = "Evidence Citations (${state.agentEvidence.size})") {
            state.agentEvidence.forEach { ev ->
                Column(modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                    Text("${ev.sourceType} · sha256:${ev.contentSha256.take(12)}...", style = MaterialTheme.typography.labelSmall, fontFamily = FontFamily.Monospace, color = UltronCyan)
                    Text(ev.excerpt, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

// 20. Execution & Slippage Attribution
@Composable
fun ExecutionAttributionSection(state: ResearchUiState) {
    val bt = state.selectedBacktest ?: state.backtests.firstOrNull()
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (bt == null) {
            SectionCard(title = "Execution & Slippage Attribution") {
                Text("Run a backtest in Backtest Studio to inspect cost drag.", style = MaterialTheme.typography.bodySmall)
            }
        } else {
            val m = bt.metrics
            SectionCard(
                title = "Cost Drag Breakdown (${bt.backtestId})",
                subtitle = "${bt.strategyIds.joinToString("+")} · ${bt.symbols.joinToString(",")}",
            ) {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("Total Cost Drag", "%.2f".format(Locale.US, m.totalCostDragAcct), Modifier.weight(1f), UltronRed)
                    MetricTile("Net PnL (Acct)", "%.2f".format(Locale.US, m.netPnlAcct), Modifier.weight(1f), if (m.netPnlAcct >= 0) UltronEmerald else UltronRed)
                }
                KeyValueRow("total_commissions_acct", "%.2f".format(Locale.US, m.totalCommissionsAcct))
                KeyValueRow("total_spread_drag_acct", "%.2f".format(Locale.US, m.totalSpreadDragAcct))
                KeyValueRow("total_slippage_drag_acct", "%.2f".format(Locale.US, m.totalSlippageDragAcct))
                KeyValueRow("total_swap_drag_acct", "%.2f".format(Locale.US, m.totalSwapDragAcct))
                KeyValueRow("total_cost_drag_acct", "%.2f".format(Locale.US, m.totalCostDragAcct), UltronAmber)
            }

            SectionCard(title = "Trade-Level Cost Attribution (${bt.tradeAttributions.size})") {
                bt.tradeAttributions.forEach { tr ->
                    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        KeyValueRow("${tr.tradeId} (${tr.symbol} ${tr.side})", "Net ${"%.2f".format(Locale.US, tr.netPnlAcct)}", if (tr.netPnlAcct >= 0) UltronEmerald else UltronRed)
                        Text(
                            "Gross=${"%.2f".format(Locale.US, tr.grossPnlAcct)} | Comm=${"%.2f".format(Locale.US, tr.commissionAcct)} | Spread=${"%.2f".format(Locale.US, tr.spreadDragAcct)} | Slip=${"%.2f".format(Locale.US, tr.slippageDragAcct)} | Swap=${"%.2f".format(Locale.US, tr.swapDragAcct)}",
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }
    }
}
