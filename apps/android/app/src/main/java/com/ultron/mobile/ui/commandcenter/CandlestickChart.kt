package com.ultron.mobile.ui.commandcenter

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.ultron.mobile.domain.DataFeedState
import com.ultron.mobile.domain.DisplayTimezone
import com.ultron.mobile.domain.UtcTimeFormatter
import com.ultron.mobile.ui.theme.UltronAmber
import com.ultron.mobile.ui.theme.UltronCyan
import com.ultron.mobile.ui.theme.UltronEmerald
import com.ultron.mobile.ui.theme.UltronGold
import com.ultron.mobile.ui.theme.UltronRed
import java.util.Locale
import kotlin.math.abs

@Composable
fun CandlestickChart(
    bars: List<CandleBar>,
    structure: MarketStructureSnapshot?,
    feedState: DataFeedState,
    timezone: DisplayTimezone,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.surface, MaterialTheme.shapes.medium)
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val symbol = bars.firstOrNull()?.symbol ?: "XAUUSD"
            val tf = bars.firstOrNull()?.timeframe?.wireValue ?: "1h"
            Text(
                text = "$symbol ($tf) • ${bars.size} bars",
                style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.Bold,
            )
            Surface(
                color = if (feedState == DataFeedState.LIVE) UltronEmerald.copy(alpha = 0.2f) else UltronAmber.copy(alpha = 0.2f),
                shape = MaterialTheme.shapes.small,
            ) {
                Text(
                    text = feedState.name,
                    color = if (feedState == DataFeedState.LIVE) UltronEmerald else UltronAmber,
                    style = MaterialTheme.typography.labelSmall,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                )
            }
        }

        if (bars.isEmpty()) {
            Text("No bars available", style = MaterialTheme.typography.bodySmall)
            return@Column
        }

        val minPrice = minOf(
            bars.minOf { it.low },
            structure?.swingLow ?: Double.MAX_VALUE,
        )
        val maxPrice = maxOf(
            bars.maxOf { it.high },
            structure?.swingHigh ?: Double.MIN_VALUE,
        )
        val priceRange = (maxPrice - minPrice).takeIf { it > 1e-9 } ?: 1.0

        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(190.dp),
        ) {
            val w = size.width
            val h = size.height
            val slotW = w / bars.size.coerceAtLeast(1)
            val bodyW = (slotW * 0.62f).coerceAtLeast(2f)

            fun yFor(price: Double): Float {
                val norm = ((price - minPrice) / priceRange).toFloat()
                return h - (norm * (h - 16f)) - 8f
            }

            // Structure overlays: Swing High & Swing Low
            structure?.let { st ->
                val dash = PathEffect.dashPathEffect(floatArrayOf(10f, 8f), 0f)
                val highY = yFor(st.swingHigh)
                val lowY = yFor(st.swingLow)
                drawLine(
                    color = UltronCyan.copy(alpha = 0.7f),
                    start = Offset(0f, highY),
                    end = Offset(w, highY),
                    strokeWidth = 2f,
                    pathEffect = dash,
                )
                drawLine(
                    color = UltronGold.copy(alpha = 0.7f),
                    start = Offset(0f, lowY),
                    end = Offset(w, lowY),
                    strokeWidth = 2f,
                    pathEffect = dash,
                )
            }

            bars.forEachIndexed { idx, bar ->
                val cx = idx * slotW + slotW / 2f
                val isBull = bar.close >= bar.open
                val color = if (isBull) UltronEmerald else UltronRed

                val yHigh = yFor(bar.high)
                val yLow = yFor(bar.low)
                drawLine(
                    color = color,
                    start = Offset(cx, yHigh),
                    end = Offset(cx, yLow),
                    strokeWidth = 2f,
                )

                val yOpen = yFor(bar.open)
                val yClose = yFor(bar.close)
                val top = minOf(yOpen, yClose)
                val bodyH = abs(yClose - yOpen).coerceAtLeast(2f)
                drawRect(
                    color = color,
                    topLeft = Offset(cx - bodyW / 2f, top),
                    size = Size(bodyW, bodyH),
                )
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = UtcTimeFormatter.format(bars.first().openTimeUtc, timezone),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Text(
                text = "L: ${String.format(Locale.US, "%.4f", minPrice)}  H: ${String.format(Locale.US, "%.4f", maxPrice)}",
                style = MaterialTheme.typography.labelSmall,
            )
            Text(
                text = UtcTimeFormatter.format(bars.last().closeTimeUtc, timezone),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}
