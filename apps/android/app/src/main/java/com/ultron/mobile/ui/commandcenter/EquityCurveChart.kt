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
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.ultron.mobile.ui.theme.UltronCyan
import com.ultron.mobile.ui.theme.UltronEmerald
import java.util.Locale

@Composable
fun EquityCurveChart(
    points: List<EquityPoint>,
    modifier: Modifier = Modifier,
) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.surface, MaterialTheme.shapes.medium)
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text("Equity Curve (${points.size} pts)", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
        if (points.size < 2) {
            Text("Insufficient equity points", style = MaterialTheme.typography.bodySmall)
            return@Column
        }
        val minEq = points.minOf { it.equity }
        val maxEq = points.maxOf { it.equity }
        val range = (maxEq - minEq).takeIf { it > 1e-6 } ?: 1.0

        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(150.dp),
        ) {
            val w = size.width
            val h = size.height
            val stepX = w / (points.size - 1).coerceAtLeast(1)

            fun yFor(eq: Double): Float {
                val norm = ((eq - minEq) / range).toFloat()
                return h - (norm * (h - 16f)) - 8f
            }

            val path = Path()
            points.forEachIndexed { idx, pt ->
                val x = idx * stepX
                val y = yFor(pt.equity)
                if (idx == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            drawPath(
                path = path,
                color = UltronEmerald,
                style = Stroke(width = 4f, cap = StrokeCap.Round),
            )

            // Draw latest point dot
            val lastX = (points.size - 1) * stepX
            val lastY = yFor(points.last().equity)
            drawCircle(color = UltronCyan, radius = 6f, center = Offset(lastX, lastY))
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("Min: $${String.format(Locale.US, "%,.2f", minEq)}", style = MaterialTheme.typography.labelSmall)
            Text("Latest: $${String.format(Locale.US, "%,.2f", points.last().equity)}", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
            Text("Max: $${String.format(Locale.US, "%,.2f", maxEq)}", style = MaterialTheme.typography.labelSmall)
        }
    }
}
