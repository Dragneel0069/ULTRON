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
import androidx.compose.material3.Switch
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

// 8. Backtest Studio
@Composable
fun BacktestStudioSection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onSelectSymbol: (String) -> Unit,
    onSelectTimeframe: (Timeframe) -> Unit,
    onRunBacktest: (String, String, Timeframe, Double, Double, Double, Int, Boolean, Boolean) -> Unit,
    onSelectBacktest: (BacktestRunItem) -> Unit,
) {
    var capitalText by remember { mutableStateOf("100000") }
    var spreadMultText by remember { mutableStateOf("1.0") }
    var slippageText by remember { mutableStateOf("0.5") }
    var delayBarsText by remember { mutableStateOf("0") }
    var includeSwap by remember { mutableStateOf(true) }
    var includeWeekendGaps by remember { mutableStateOf(true) }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Event-Driven Backtest Configuration") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            TimeframeSelectorChips(state.selectedTimeframe, onSelectTimeframe)

            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = capitalText,
                    onValueChange = { capitalText = it },
                    label = { Text("Initial Capital") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
                OutlinedTextField(
                    value = spreadMultText,
                    onValueChange = { spreadMultText = it },
                    label = { Text("Spread Mult") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    value = slippageText,
                    onValueChange = { slippageText = it },
                    label = { Text("Slippage (pips)") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
                OutlinedTextField(
                    value = delayBarsText,
                    onValueChange = { delayBarsText = it },
                    label = { Text("Delay Bars") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("Overnight Swap", style = MaterialTheme.typography.bodySmall)
                Switch(checked = includeSwap, onCheckedChange = { includeSwap = it })
                Text("Weekend Gaps", style = MaterialTheme.typography.bodySmall)
                Switch(checked = includeWeekendGaps, onCheckedChange = { includeWeekendGaps = it })
            }
            Button(
                onClick = {
                    onRunBacktest(
                        state.selectedStrategy,
                        state.selectedSymbol,
                        state.selectedTimeframe,
                        capitalText.toDoubleOrNull() ?: 100_000.0,
                        spreadMultText.toDoubleOrNull() ?: 1.0,
                        slippageText.toDoubleOrNull() ?: 0.5,
                        delayBarsText.toIntOrNull() ?: 0,
                        includeSwap,
                        includeWeekendGaps,
                    )
                },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Run Event-Driven Backtest")
            }
        }

        state.selectedBacktest?.let { bt ->
            SectionCard(title = "Equity Curve & Metrics (${bt.backtestId})") {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    StatusBadge(bt.engineBadge, UltronCyan)
                    StatusBadge("VectorizedScreener Ready", UltronGold)
                }
                EquityCurveCanvas(bt.equityCurve)
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("Return %", "${"%.2f".format(Locale.US, bt.metrics.totalReturnPct)}%", Modifier.weight(1f), if (bt.metrics.totalReturnPct >= 0) UltronEmerald else UltronRed)
                    MetricTile("Sharpe", "%.2f".format(Locale.US, bt.metrics.sharpeRatio), Modifier.weight(1f), UltronCyan)
                    MetricTile("Max DD %", "${"%.2f".format(Locale.US, bt.metrics.maxDrawdownPct)}%", Modifier.weight(1f), UltronAmber)
                }
                KeyValueRow("Profit Factor / Win Rate", "${"%.2f".format(Locale.US, bt.metrics.profitFactor)} / ${"%.1f".format(Locale.US, bt.metrics.winRatePct)}%")
                KeyValueRow("Trades / Exposure %", "${bt.metrics.tradesCount} / ${"%.1f".format(Locale.US, bt.metrics.exposureTimePct)}%")
                KeyValueRow("Net PnL (Acct)", "%.2f".format(Locale.US, bt.metrics.netPnlAcct))
            }
        }

        SectionCard(title = "Historical Backtest Runs (${state.backtests.size})") {
            state.backtests.forEach { bt ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onSelectBacktest(bt) }
                        .padding(vertical = 5.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("${bt.backtestId} · ${bt.strategyIds.joinToString("+")}", fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodySmall)
                        Text("${bt.symbols.joinToString(",")} · ${bt.timeframe} · ${bt.engineBadge}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    StatusBadge(
                        text = "${"%.2f".format(Locale.US, bt.metrics.totalReturnPct)}%",
                        color = if (bt.metrics.totalReturnPct >= 0) UltronEmerald else UltronRed,
                    )
                }
            }
        }
    }
}

// 9. Portfolio Backtester
@Composable
fun PortfolioBacktesterSection(
    state: ResearchUiState,
    onToggleSymbol: (String) -> Unit,
    onToggleStrategy: (String) -> Unit,
    onRunPortfolio: () -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Multi-Instrument & Multi-Strategy Selection") {
            Text("Instruments (${state.portfolioSymbols.size} selected)", style = MaterialTheme.typography.labelMedium)
            Row(modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                ResearchCatalog.SYMBOLS.forEach { sym ->
                    FilterChip(
                        selected = sym in state.portfolioSymbols,
                        onClick = { onToggleSymbol(sym) },
                        label = { Text(sym) },
                    )
                }
            }
            Text("Strategies (${state.portfolioStrategies.size} selected)", style = MaterialTheme.typography.labelMedium)
            Row(modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                ResearchCatalog.STRATEGIES.forEach { sid ->
                    FilterChip(
                        selected = sid in state.portfolioStrategies,
                        onClick = { onToggleStrategy(sid) },
                        label = { Text(sid) },
                    )
                }
            }
            Button(onClick = onRunPortfolio, modifier = Modifier.fillMaxWidth()) {
                Text("Run Portfolio Simulation")
            }
        }

        val pbt = state.portfolioBacktest ?: state.backtests.firstOrNull()
        if (pbt != null) {
            SectionCard(title = "Portfolio Simulation Metrics (${pbt.backtestId})") {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("Portfolio Ret %", "${"%.2f".format(Locale.US, pbt.metrics.totalReturnPct)}%", Modifier.weight(1f), UltronEmerald)
                    MetricTile("Sharpe", "%.2f".format(Locale.US, pbt.metrics.sharpeRatio), Modifier.weight(1f), UltronCyan)
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("Max DD %", "${"%.2f".format(Locale.US, pbt.metrics.maxDrawdownPct)}%", Modifier.weight(1f), UltronAmber)
                    MetricTile("Exposure %", "${"%.1f".format(Locale.US, pbt.metrics.exposureTimePct)}%", Modifier.weight(1f), UltronGold)
                }
                EquityCurveCanvas(pbt.equityCurve, lineColor = UltronCyan)
            }
        }
    }
}

// 10. Optimization & Sweeps
@Composable
fun OptimizationSweepsSection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onSelectSymbol: (String) -> Unit,
    onRunSweep: (String, String, String, Int) -> Unit,
) {
    var sweepType by remember { mutableStateOf("optuna") }
    var nTrialsText by remember { mutableStateOf("6") }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Hyperparameter Sweep Launcher") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                FilterChip(selected = sweepType == "optuna", onClick = { sweepType = "optuna" }, label = { Text("optuna") })
                FilterChip(selected = sweepType == "grid", onClick = { sweepType = "grid" }, label = { Text("grid") })
                OutlinedTextField(
                    value = nTrialsText,
                    onValueChange = { nTrialsText = it },
                    label = { Text("n_trials") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
            }
            Button(
                onClick = { onRunSweep(state.selectedStrategy, state.selectedSymbol, sweepType, nTrialsText.toIntOrNull() ?: 6) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Launch Sweep")
            }
        }

        state.sweepResult?.let { sr ->
            SectionCard(title = "Sweep Summary: ${sr.experimentId}") {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("total_trials", "${sr.totalTrials}", Modifier.weight(1f), UltronCyan)
                    MetricTile("completed", "${sr.completedTrials}", Modifier.weight(1f), UltronEmerald)
                    MetricTile("failed", "${sr.failedTrials}", Modifier.weight(1f), UltronRed)
                }
                KeyValueRow("Best Params", sr.bestParamsSummary, UltronGold)
            }

            SectionCard(title = "All Trials (COMPLETED + FAILED / TIMEOUT)") {
                sr.trials.forEach { tr ->
                    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text("Trial #${tr.trialNumber} · ${tr.paramsSummary}", style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace, modifier = Modifier.weight(1f))
                            StatusBadge(
                                text = tr.status,
                                color = when (tr.status) {
                                    "COMPLETED" -> UltronEmerald
                                    "TIMEOUT" -> UltronAmber
                                    else -> UltronRed
                                },
                            )
                        }
                        if (tr.objectiveValue != null) {
                            Text("Objective: ${"%.3f".format(Locale.US, tr.objectiveValue)}", style = MaterialTheme.typography.labelSmall, color = UltronCyan)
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

// 11. Walk-Forward & Purged CV
@Composable
fun WalkForwardCvSection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onSelectSymbol: (String) -> Unit,
    onRunValidation: (String, String, Timeframe) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Statistical Validation Controls") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            Button(
                onClick = { onRunValidation(state.selectedStrategy, state.selectedSymbol, state.selectedTimeframe) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Run Validation (WF + Purged CV + MC)")
            }
        }

        state.validation?.let { v ->
            SectionCard(title = "Walk-Forward Validation") {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("Positive Folds", "${v.positiveFolds}/${v.totalFolds}", Modifier.weight(1f), UltronEmerald)
                    MetricTile("Stitched Ret %", "${"%.2f".format(Locale.US, v.stitchedReturnPct)}%", Modifier.weight(1f), UltronCyan)
                }
                KeyValueRow("Stitched Sharpe / PF", "${"%.2f".format(Locale.US, v.stitchedSharpe)} / ${"%.2f".format(Locale.US, v.stitchedProfitFactor)}")
                KeyValueRow("Stitched Max DD %", "${"%.2f".format(Locale.US, v.stitchedMaxDdPct)}%", UltronAmber)
                v.wfFolds.forEach { f ->
                    KeyValueRow(
                        key = "Fold ${f.foldIndex} (${f.testRange}, ${f.trades} tr)",
                        value = "Ret ${"%.1f".format(Locale.US, f.oosReturnPct)}% | SR ${"%.2f".format(Locale.US, f.oosSharpe)} | DD ${"%.1f".format(Locale.US, f.oosMaxDdPct)}%",
                        valueColor = if (f.oosReturnPct >= 0) UltronEmerald else UltronRed,
                    )
                }
            }

            SectionCard(title = "Purged & Embargoed Cross-Validation") {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("n_folds", "${v.cvNFolds}", Modifier.weight(1f))
                    MetricTile("purge_bars", "${v.purgeBars}", Modifier.weight(1f))
                    MetricTile("embargo_bars", "${v.embargoBars}", Modifier.weight(1f))
                }
                KeyValueRow("mean_oos_sharpe", "%.3f".format(Locale.US, v.meanOosSharpe), UltronCyan)
                KeyValueRow("mean_oos_return_pct", "${"%.2f".format(Locale.US, v.meanOosReturnPct)}%", UltronEmerald)
            }
        }
    }
}

// 12. Monte Carlo & Cost Stress
@Composable
fun MonteCarloStressSection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onRunValidation: (String, String, Timeframe) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Monte Carlo & Cost Stress Controls") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            OutlinedButton(
                onClick = { onRunValidation(state.selectedStrategy, state.selectedSymbol, state.selectedTimeframe) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Re-run Stress & Bootstrap")
            }
        }

        state.validation?.let { v ->
            SectionCard(title = "Monte Carlo (${v.mcSimulations} simulations) & Block Bootstrap CI") {
                KeyValueRow("Return p05 / p50 / p95", "${"%.1f".format(Locale.US, v.mcP05ReturnPct)}% / ${"%.1f".format(Locale.US, v.mcP50ReturnPct)}% / ${"%.1f".format(Locale.US, v.mcP95ReturnPct)}%", UltronEmerald)
                KeyValueRow("Max DD p05 / p50 / p95", "${"%.1f".format(Locale.US, v.mcP05MaxDdPct)}% / ${"%.1f".format(Locale.US, v.mcP50MaxDdPct)}% / ${"%.1f".format(Locale.US, v.mcP95MaxDdPct)}%", UltronAmber)
                KeyValueRow("probability_of_loss_pct", "${"%.1f".format(Locale.US, v.probabilityOfLossPct)}%", UltronRed)
                KeyValueRow("Block Bootstrap 95% CI", "[${"%.1f".format(Locale.US, v.bootstrapCiLowPct)}%, ${"%.1f".format(Locale.US, v.bootstrapCiHighPct)}%]", UltronCyan)
            }

            SectionCard(title = "Cost Stress Matrix (1.5x / 2.0x / 3.0x)") {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatusBadge("survives_2x: ${v.survives2x}", if (v.survives2x) UltronEmerald else UltronRed)
                    StatusBadge("survives_3x: ${v.survives3x}", if (v.survives3x) UltronEmerald else UltronAmber)
                }
                v.costStressRows.forEach { row ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("${row.multiplierLabel} Cost", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                        Text("Ret ${"%.1f".format(Locale.US, row.netReturnPct)}% | SR ${"%.2f".format(Locale.US, row.sharpe)}", style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace)
                        StatusBadge(if (row.passed) "PASS" else "FAIL", if (row.passed) UltronEmerald else UltronRed)
                    }
                }
            }
        }
    }
}

// 13. Overfitting & DSR/PBO (HoldoutGuard)
@Composable
fun OverfittingDsrPboSection(state: ResearchUiState) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        state.validation?.let { v ->
            SectionCard(title = "Overfitting Diagnostics (DSR / PBO / Plateau)") {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("DSR", "%.3f".format(Locale.US, v.dsr), Modifier.weight(1f), if (v.dsr >= 0.8) UltronEmerald else UltronAmber)
                    MetricTile("PBO (CSCV)", "%.3f".format(Locale.US, v.pbo), Modifier.weight(1f), if (v.pbo <= 0.25) UltronEmerald else UltronRed)
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("Sharpe", "%.2f".format(Locale.US, v.sharpe), Modifier.weight(1f), UltronCyan)
                    MetricTile("Tail Ratio", "%.2f".format(Locale.US, v.tailRatio), Modifier.weight(1f), UltronGold)
                }
                KeyValueRow("plateau_ratio", "%.3f".format(Locale.US, v.plateauRatio))
                KeyValueRow("is_stable", if (v.isPlateauStable) "TRUE (STABLE)" else "FALSE (FRAGILE)", if (v.isPlateauStable) UltronEmerald else UltronRed)
            }
        }

        SectionCard(
            title = "HoldoutGuard: Locked Final Holdout Slices (${state.holdouts.size})",
            subtitle = "Repeated tuning access raises HoldoutContaminationError",
        ) {
            state.holdouts.forEach { h ->
                Column(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("${h.symbol} · ${h.timeframe} (${h.lockId})", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                        StatusBadge(if (h.locked) "LOCKED" else "UNLOCKED", if (h.locked) UltronRed else UltronEmerald)
                    }
                    Text(
                        "Range: ${h.holdoutRange} | access_count=${h.accessCount} | sha256:${h.sliceSha256.take(16)}...",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}
