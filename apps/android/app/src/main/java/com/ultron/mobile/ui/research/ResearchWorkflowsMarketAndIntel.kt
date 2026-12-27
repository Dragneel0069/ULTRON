package com.ultron.mobile.ui.research

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronCyan
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronGold
import com.ultron.mobile.ui.theme.UltronRed
import java.util.Locale

// 1. Research Overview
@Composable
fun ResearchOverviewSection(
    state: ResearchUiState,
    onRefresh: () -> Unit,
) {
    val ov = state.overview
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(
            title = "Lab Telemetry Summary",
            subtitle = "Zero-lookahead research & validation counters",
        ) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricTile("Backtest Runs", "${ov?.backtestRunsCount ?: 0}", Modifier.weight(1f), UltronCyan)
                MetricTile("Experiments", "${ov?.experimentsCount ?: 0}", Modifier.weight(1f), UltronGold)
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                MetricTile("Registry Versions", "${ov?.registryVersionsCount ?: 0}", Modifier.weight(1f), UltronEmerald)
                MetricTile("Locked Holdouts", "${ov?.lockedHoldoutsCount ?: 0}", Modifier.weight(1f), UltronAmber)
            }
            OutlinedButton(onClick = onRefresh, modifier = Modifier.fillMaxWidth()) {
                Text("Refresh Overview")
            }
        }

        SectionCard(title = "Strategy Registry Snapshot") {
            val versions = ov?.registrySnapshot.orEmpty()
            if (versions.isEmpty()) {
                Text("No registry versions loaded.", style = MaterialTheme.typography.bodySmall)
            } else {
                versions.take(12).forEach { v ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 4.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "${v.strategyId} (${v.version})",
                                style = MaterialTheme.typography.bodySmall,
                                fontWeight = FontWeight.SemiBold,
                            )
                            Text(
                                text = "ID: ${v.versionId} | SHA: ${v.configSha256.take(12)}...",
                                style = MaterialTheme.typography.labelSmall,
                                fontFamily = FontFamily.Monospace,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        StatusBadge(
                            text = v.state.wireValue,
                            color = when (v.state) {
                                RegistryState.LIVE_CHAMPION, RegistryState.APPROVED -> UltronEmerald
                                RegistryState.REJECTED, RegistryState.DEGRADED -> UltronRed
                                RegistryState.PENDING_APPROVAL, RegistryState.SHADOW_ACTIVE -> UltronAmber
                                else -> UltronCyan
                            },
                        )
                    }
                }
            }
        }
    }
}

// 2. Data Explorer & Quality Auditor
@Composable
fun DataExplorerSection(
    state: ResearchUiState,
    onSelectDataset: (DatasetItem) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Registered Datasets (${state.datasets.size})") {
            state.datasets.forEach { ds ->
                val selected = ds.datasetId == state.selectedDataset?.datasetId
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onSelectDataset(ds) }
                        .padding(vertical = 6.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "${ds.symbol} · ${ds.timeframe} (${ds.rowCount} rows)",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = if (selected) FontWeight.Bold else FontWeight.Normal,
                            color = if (selected) UltronGold else MaterialTheme.colorScheme.onSurface,
                        )
                        Text(
                            text = "v${ds.version} | ${ds.sourceAdapter} | sha256:${ds.sha256.take(12)}...",
                            style = MaterialTheme.typography.labelSmall,
                            fontFamily = FontFamily.Monospace,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    StatusBadge(
                        text = if (ds.qualityPassed) "PASSED" else "FAILED",
                        color = if (ds.qualityPassed) UltronEmerald else UltronRed,
                    )
                }
            }
        }

        state.qualityReport?.let { qr ->
            SectionCard(title = "MarketDataQualityAuditor: ${qr.datasetId}") {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Audit Status", style = MaterialTheme.typography.bodySmall)
                    StatusBadge(
                        text = qr.status,
                        color = if (qr.status == "PASSED") UltronEmerald else UltronRed,
                    )
                }
                KeyValueRow("missing_bars", "${qr.missingBars}")
                KeyValueRow("duplicate_bars", "${qr.duplicateBars}")
                KeyValueRow("non_monotonic_count", "${qr.nonMonotonicCount}")
                KeyValueRow("invalid_ohlc_count", "${qr.invalidOhlcCount}")
                KeyValueRow("outlier_count", "${qr.outlierCount}")
                if (qr.notes.isNotBlank()) {
                    Text(qr.notes, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }

        SectionCard(title = "Bar Preview (${state.barPreviews.size})") {
            state.barPreviews.take(8).forEach { bar ->
                KeyValueRow(
                    key = "${bar.timeUtc.take(19)} (${bar.feedState.name})",
                    value = "O:${"%.4f".format(Locale.US, bar.open)} H:${"%.4f".format(Locale.US, bar.high)} L:${"%.4f".format(Locale.US, bar.low)} C:${"%.4f".format(Locale.US, bar.close)}",
                )
            }
        }
    }
}

// 3. Feature & Indicator Lab
@Composable
fun FeatureLabSection(
    state: ResearchUiState,
    onSelectSymbol: (String) -> Unit,
    onSelectTimeframe: (com.ultron.mobile.domain.Timeframe) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Instrument & Timeframe") {
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            TimeframeSelectorChips(state.selectedTimeframe, onSelectTimeframe)
        }

        state.indicators?.let { ind ->
            SectionCard(
                title = "Zero-Lookahead TA Indicators",
                subtitle = "${ind.symbol} ${ind.timeframe} | as_of_utc: ${ind.asOfUtc}",
            ) {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("EMA 20", "%.4f".format(Locale.US, ind.ema20), Modifier.weight(1f))
                    MetricTile("EMA 50", "%.4f".format(Locale.US, ind.ema50), Modifier.weight(1f))
                    MetricTile("EMA 200", "%.4f".format(Locale.US, ind.ema200), Modifier.weight(1f))
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricTile("RSI 14", "%.2f".format(Locale.US, ind.rsi14), Modifier.weight(1f), if (ind.rsi14 > 70 || ind.rsi14 < 30) UltronAmber else UltronEmerald)
                    MetricTile("ATR 14", "%.5f".format(Locale.US, ind.atr14), Modifier.weight(1f))
                    MetricTile("ADX 14", "%.2f".format(Locale.US, ind.adx14), Modifier.weight(1f))
                }
                KeyValueRow("MACD / Signal", "${"%.5f".format(Locale.US, ind.macd)} / ${"%.5f".format(Locale.US, ind.macdSignal)}")
                KeyValueRow("Bollinger Upper / Lower", "${"%.4f".format(Locale.US, ind.bbUpper)} / ${"%.4f".format(Locale.US, ind.bbLower)}")
                KeyValueRow("VWAP", "%.4f".format(Locale.US, ind.vwap))
                KeyValueRow("Z-Score (20)", "%.3f".format(Locale.US, ind.zScore20))
            }
        }
    }
}

// 4. Market Structure Lab
@Composable
fun MarketStructureLabSection(
    state: ResearchUiState,
    onSelectSymbol: (String) -> Unit,
    onRecalculate: (Int, Double, Double) -> Unit,
) {
    var radius by remember(state.swingRadius) { mutableIntStateOf(state.swingRadius) }
    var eqTol by remember(state.equalHlToleranceAtr) { mutableFloatStateOf(state.equalHlToleranceAtr.toFloat()) }
    var minFvg by remember(state.minFvgAtr) { mutableFloatStateOf(state.minFvgAtr.toFloat()) }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Market Structure Parameters") {
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            Text("swing_radius: $radius (1-10)", style = MaterialTheme.typography.bodySmall)
            Slider(
                value = radius.toFloat(),
                onValueChange = { radius = it.toInt().coerceIn(1, 10) },
                valueRange = 1f..10f,
                steps = 8,
            )
            Text("equal_hl_tolerance_atr: ${"%.2f".format(Locale.US, eqTol)}", style = MaterialTheme.typography.bodySmall)
            Slider(
                value = eqTol,
                onValueChange = { eqTol = it },
                valueRange = 0.05f..1.0f,
            )
            Text("min_fvg_atr: ${"%.2f".format(Locale.US, minFvg)}", style = MaterialTheme.typography.bodySmall)
            Slider(
                value = minFvg,
                onValueChange = { minFvg = it },
                valueRange = 0.05f..1.0f,
            )
            Button(
                onClick = { onRecalculate(radius, eqTol.toDouble(), minFvg.toDouble()) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Recalculate Structure")
            }
        }

        state.marketStructure?.let { ms ->
            SectionCard(title = "Confirmed Swings (HH/HL/LH/LL) & Breaks (BOS/CHoCH)") {
                KeyValueRow("Trend Bias", ms.bias, if (ms.bias == "BULLISH") UltronEmerald else UltronRed)
                ms.swings.forEach { s ->
                    KeyValueRow("${s.label} @ ${s.timeUtc.take(16)}", "%.4f".format(Locale.US, s.price))
                }
                ms.breaks.forEach { b ->
                    KeyValueRow("${b.type} (${b.direction})", "%.4f".format(Locale.US, b.level), UltronGold)
                }
            }

            SectionCard(title = "Fair Value Gaps (FVG) & Liquidity Pools") {
                ms.fvgs.forEach { f ->
                    KeyValueRow(
                        key = "FVG ${f.direction} (${"%.2f".format(Locale.US, f.sizeAtr)} ATR)",
                        value = "${"%.4f".format(Locale.US, f.lower)} - ${"%.4f".format(Locale.US, f.upper)} [${if (f.filled) "FILLED" else "OPEN"}]",
                    )
                }
                ms.liquidityPools.forEach { p ->
                    KeyValueRow(
                        key = "${p.side} (${p.touches} touches)",
                        value = "${"%.4f".format(Locale.US, p.level)} [${if (p.swept) "SWEPT" else "INTACT"}]",
                        valueColor = if (p.swept) UltronAmber else UltronCyan,
                    )
                }
            }
        }
    }
}

// 5. Regime Research
@Composable
fun RegimeResearchSection(
    state: ResearchUiState,
    onSelectSymbol: (String) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "10-Regime Probabilities") {
            SymbolSelectorChips(state.selectedSymbol, onSelectSymbol)
            state.regimeResearch?.let { rr ->
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Dominant: ${rr.dominantRegime}", fontWeight = FontWeight.Bold, color = UltronGold)
                    StatusBadge(
                        text = if (rr.noTradeRecommended) "NO_TRADE HYSTERESIS ACTIVE" else "HYSTERESIS OK (${rr.hysteresisTicks} ticks)",
                        color = if (rr.noTradeRecommended) UltronRed else UltronEmerald,
                    )
                }
                ResearchCatalog.REGIMES.forEach { reg ->
                    val prob = rr.probabilities[reg] ?: 0.0
                    HorizontalProbabilityBar(
                        label = reg,
                        probability = prob,
                        highlight = reg == rr.dominantRegime,
                    )
                }
            }
        }

        SectionCard(title = "Regime-Specific Strategy Performance") {
            state.regimeResearch?.strategyPerformance?.forEach { perf ->
                KeyValueRow(
                    key = "${perf.strategyId} (${perf.regime})",
                    value = "Ret ${"%.1f".format(Locale.US, perf.returnPct)}% | SR ${"%.2f".format(Locale.US, perf.sharpe)} | WR ${"%.0f".format(Locale.US, perf.winRatePct)}%",
                    valueColor = if (perf.returnPct >= 0) UltronEmerald else UltronRed,
                )
            }
        }
    }
}

// 6. Strategy Library & Manifests
@Composable
fun StrategyLibrarySection(
    state: ResearchUiState,
    onToggleStrategy: (String, String, Boolean) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        state.manifestStatus?.let { ms ->
            SectionCard(title = "manifest_index.json Status") {
                KeyValueRow("Loaded", if (ms.loaded) "YES" else "NO", if (ms.loaded) UltronEmerald else UltronRed)
                KeyValueRow("Approved Manifests", "${ms.manifestCount}")
                KeyValueRow("Index Path", ms.indexPath)
                if (ms.approvedIds.isNotEmpty()) {
                    Text("Approved: ${ms.approvedIds.joinToString(", ")}", style = MaterialTheme.typography.labelSmall, color = UltronCyan)
                }
            }
        }

        SectionCard(title = "10 RESEARCH_ONLY Strategy Families") {
            state.strategies.forEach { st ->
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("${st.strategyId} v${st.version}", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.bodySmall)
                            Text(
                                "${st.hypothesisType} | Data: ${st.requiredData.joinToString(",")}",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                            )
                        }
                        StatusBadge(
                            text = if (st.researchOnly) "RESEARCH_ONLY" else "APPROVED",
                            color = if (st.researchOnly) UltronAmber else UltronEmerald,
                        )
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Paper", style = MaterialTheme.typography.labelSmall)
                            Switch(checked = st.paperEnabled, onCheckedChange = { onToggleStrategy(st.strategyId, "paper", it) })
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Shadow", style = MaterialTheme.typography.labelSmall)
                            Switch(checked = st.shadowEnabled, onCheckedChange = { onToggleStrategy(st.strategyId, "shadow", it) })
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("Disabled", style = MaterialTheme.typography.labelSmall)
                            Switch(checked = st.disabled, onCheckedChange = { onToggleStrategy(st.strategyId, "disabled", it) })
                        }
                    }
                }
            }
        }
    }
}

// 7. Signal Diagnostics & Decay
@Composable
fun SignalDiagnosticsSection(
    state: ResearchUiState,
    onSelectSymbolFilter: (String) -> Unit,
) {
    val active = state.signals.count { it.status == "ACTIVE" }
    val blocked = state.signals.count { it.status == "BLOCKED" }
    val insuf = state.signals.count { it.status == "INSUFFICIENT_DATA" }
    val rejected = state.signals.count { it.status == "REJECTED" }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Signal Status Counts") {
            SymbolSelectorChips(state.signalSymbolFilter, onSelectSymbolFilter, includeAll = true)
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                MetricTile("ACTIVE", "$active", Modifier.weight(1f), UltronEmerald)
                MetricTile("BLOCKED", "$blocked", Modifier.weight(1f), UltronAmber)
                MetricTile("INSUF_DATA", "$insuf", Modifier.weight(1f), UltronCyan)
                MetricTile("REJECTED", "$rejected", Modifier.weight(1f), UltronRed)
            }
        }

        SectionCard(title = "SignalArbitrator Correlation Clusters") {
            state.arbitrationClusters.forEach { c ->
                KeyValueRow(
                    key = "${c.clusterName} (suppressed: ${c.suppressedCount})",
                    value = "${c.outcome} | pen ${"%.2f".format(Locale.US, c.correlationPenalty)}",
                    valueColor = UltronGold,
                )
            }
        }

        SectionCard(title = "Diagnostic Signals (${state.signals.size})") {
            state.signals.forEach { sig ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 4.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("${sig.symbol} ${sig.action} · ${sig.strategyId}", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                        Text("${sig.regime} | ${sig.reason}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    StatusBadge(
                        text = sig.status,
                        color = when (sig.status) {
                            "ACTIVE" -> UltronEmerald
                            "BLOCKED" -> UltronAmber
                            "REJECTED" -> UltronRed
                            else -> UltronCyan
                        },
                    )
                }
            }
        }
    }
}
