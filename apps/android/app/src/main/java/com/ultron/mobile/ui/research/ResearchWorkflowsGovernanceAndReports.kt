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
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronCyan
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronGold
import com.ultron.mobile.ui.theme.UltronRed
import java.util.Locale

// 17. 12-State Strategy Registry & Approvals
@Composable
fun StrategyRegistrySection(
    state: ResearchUiState,
    onSelectStrategy: (String) -> Unit,
    onFilterState: (String) -> Unit,
    onSelectVersion: (String) -> Unit,
    onCreateVersion: (String, String) -> Unit,
    onTransitionVersion: (String, RegistryState, String) -> Unit,
    onRollbackVersion: (String, String) -> Unit,
) {
    var newVersionText by remember { mutableStateOf("1.1.0") }
    var rationaleText by remember { mutableStateOf("Validated OOS & cost-stress 2x passed") }
    val allStates = listOf("ALL") + RegistryState.entries.map { it.wireValue }
    val filtered = state.registryVersions.filter {
        state.registryStateFilter == "ALL" || it.state.wireValue == state.registryStateFilter
    }
    val selected = state.registryVersions.firstOrNull { it.versionId == state.selectedRegistryVersionId }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Create Immutable Strategy Version") {
            StrategySelectorChips(state.selectedStrategy, onSelectStrategy)
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = newVersionText,
                    onValueChange = { newVersionText = it },
                    label = { Text("Version") },
                    singleLine = true,
                    modifier = Modifier.weight(1f),
                )
                Button(onClick = { onCreateVersion(state.selectedStrategy, newVersionText) }) {
                    Text("Create Version")
                }
            }
        }

        SectionCard(title = "12-State Registry Filter (${filtered.size}/${state.registryVersions.size})") {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                allStates.forEach { st ->
                    FilterChip(
                        selected = state.registryStateFilter == st,
                        onClick = { onFilterState(st) },
                        label = { Text(st) },
                    )
                }
            }

            filtered.forEach { v ->
                val isSel = v.versionId == state.selectedRegistryVersionId
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { onSelectVersion(v.versionId) }
                        .padding(vertical = 5.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "${v.versionId} · ${v.strategyId} (${v.version})",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = if (isSel) FontWeight.Bold else FontWeight.SemiBold,
                            color = if (isSel) UltronGold else MaterialTheme.colorScheme.onSurface,
                        )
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
                    Text(
                        text = "config_sha256: ${v.configSha256}",
                        style = MaterialTheme.typography.labelSmall,
                        fontFamily = FontFamily.Monospace,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }

        if (selected != null) {
            SectionCard(title = "State Transition & Rollback (${selected.versionId})") {
                OutlinedTextField(
                    value = rationaleText,
                    onValueChange = { rationaleText = it },
                    label = { Text("Governance Rationale") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(
                        onClick = { onTransitionVersion(selected.versionId, RegistryState.APPROVED, rationaleText) },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Approve")
                    }
                    OutlinedButton(
                        onClick = { onTransitionVersion(selected.versionId, RegistryState.REJECTED, rationaleText) },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Reject")
                    }
                    Button(
                        onClick = { onTransitionVersion(selected.versionId, RegistryState.LIVE_CHAMPION, rationaleText) },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Promote")
                    }
                }
                OutlinedButton(
                    onClick = { onRollbackVersion(selected.versionId, rationaleText) },
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Safe Rollback to Prior APPROVED")
                }
            }
        }

        SectionCard(title = "Approval Audit History (${state.registryApprovals.size})") {
            state.registryApprovals.forEach { apr ->
                Column(modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                    Text("${apr.fromState} -> ${apr.toState} by ${apr.actor} (${apr.actorRole})", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.SemiBold)
                    Text("${apr.rationale} · ${apr.tsUtc}", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

// 18. Champion-Challenger Comparison
@Composable
fun ChampionChallengerSection(state: ResearchUiState) {
    val champions = state.registryVersions.filter {
        it.state == RegistryState.LIVE_CHAMPION || it.state == RegistryState.APPROVED
    }
    val challengers = state.registryVersions.filter {
        it.state == RegistryState.SHADOW_ACTIVE || it.state == RegistryState.PENDING_APPROVAL || it.state == RegistryState.VALIDATED
    }
    val shadowByVersion = state.shadowEvaluations.associateBy { it.versionId }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(
            title = "Champions (LIVE_CHAMPION / APPROVED: ${champions.size})",
            subtitle = "Production-eligible approved strategy baselines",
        ) {
            if (champions.isEmpty()) {
                Text("No champion versions found.", style = MaterialTheme.typography.bodySmall)
            } else {
                champions.forEach { ch ->
                    val sh = shadowByVersion[ch.versionId]
                    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("${ch.strategyId} (${ch.versionId})", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.Bold)
                            StatusBadge(ch.state.wireValue, UltronEmerald)
                        }
                        KeyValueRow("Val Sharpe / MaxDD", "${"%.2f".format(Locale.US, ch.sharpe)} / ${"%.1f".format(Locale.US, ch.maxDrawdownPct)}%")
                        if (sh != null) {
                            KeyValueRow("Shadow PnL / Trades", "${"%.2f".format(Locale.US, sh.netPnlAcct)} / ${sh.tradesCount}", UltronCyan)
                        }
                    }
                }
            }
        }

        SectionCard(
            title = "Challengers (SHADOW_ACTIVE / PENDING_APPROVAL / VALIDATED: ${challengers.size})",
            subtitle = "Joined with Shadow Trading evaluation metrics",
        ) {
            if (challengers.isEmpty()) {
                Text("No challenger versions found.", style = MaterialTheme.typography.bodySmall)
            } else {
                challengers.forEach { cl ->
                    val sh = shadowByVersion[cl.versionId]
                    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("${cl.strategyId} (${cl.versionId})", style = MaterialTheme.typography.bodySmall, fontWeight = FontWeight.Bold)
                            StatusBadge(cl.state.wireValue, UltronAmber)
                        }
                        KeyValueRow("Val Sharpe / MaxDD", "${"%.2f".format(Locale.US, cl.sharpe)} / ${"%.1f".format(Locale.US, cl.maxDrawdownPct)}%")
                        if (sh != null) {
                            KeyValueRow("Shadow PnL / SR / Rec", "${"%.2f".format(Locale.US, sh.netPnlAcct)} | SR ${"%.2f".format(Locale.US, sh.sharpeRatio)} | ${sh.recommendation}", UltronGold)
                        }
                    }
                }
            }
        }
    }
}

// 21. Research & Validation Reports Export
@Composable
fun ReportsExportSection(
    state: ResearchUiState,
    onGenerateReport: (String, Boolean, Boolean) -> Unit,
    onExportReport: (String, String) -> Unit,
) {
    var titleText by remember { mutableStateOf("ULTRON Quantitative Ecosystem Report") }
    var includeBacktests by remember { mutableStateOf(true) }
    var includeRegistry by remember { mutableStateOf(true) }

    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SectionCard(title = "Research & Validation Report Builder") {
            OutlinedTextField(
                value = titleText,
                onValueChange = { titleText = it },
                label = { Text("Report Title") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("include_backtests", style = MaterialTheme.typography.bodySmall)
                Switch(checked = includeBacktests, onCheckedChange = { includeBacktests = it })
                Text("include_registry", style = MaterialTheme.typography.bodySmall)
                Switch(checked = includeRegistry, onCheckedChange = { includeRegistry = it })
            }
            Button(
                onClick = { onGenerateReport(titleText, includeBacktests, includeRegistry) },
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text("Generate Summary")
            }
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                listOf("csv", "json", "html", "pdf").forEach { fmt ->
                    OutlinedButton(
                        onClick = { onExportReport(fmt, titleText) },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text(fmt.uppercase(Locale.US))
                    }
                }
            }
        }

        state.reportSummary?.let { rep ->
            SectionCard(title = "Generated Summary") {
                KeyValueRow("Title", rep.title)
                KeyValueRow("Operating Mode", rep.operatingMode, UltronGold)
                KeyValueRow("Backtests / Registry / SI", "${rep.backtestsCount} / ${rep.registryVersionsCount} / ${rep.selfImprovementCyclesCount}")
                Text(rep.summaryText, style = MaterialTheme.typography.bodySmall)
            }
        }

        if (state.exportedReportContent.isNotBlank()) {
            SectionCard(title = "Export Preview (${state.exportedReportFormat.uppercase(Locale.US)})") {
                Text(
                    text = state.exportedReportContent.take(1600),
                    style = MaterialTheme.typography.labelSmall,
                    fontFamily = FontFamily.Monospace,
                    color = UltronCyan,
                )
            }
        }
    }
}
