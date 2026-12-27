package com.ultron.mobile.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val UltronGold = Color(0xFFD4AF37)
val UltronCyan = Color(0xFF38BDF8)
val UltronEmerald = Color(0xFF10B981)
val UltronAmber = Color(0xFFF59E0B)
val UltronRed = Color(0xFFEF4444)
val UltronSurface = Color(0xFF0F172A)
val UltronSurfaceVariant = Color(0xFF1E293B)
val UltronBackground = Color(0xFF020617)

private val UltronDarkColorScheme = darkColorScheme(
    primary = UltronCyan,
    onPrimary = Color(0xFF001E2B),
    secondary = UltronGold,
    onSecondary = Color(0xFF231A00),
    tertiary = UltronEmerald,
    background = UltronBackground,
    onBackground = Color(0xFFF1F5F9),
    surface = UltronSurface,
    onSurface = Color(0xFFF1F5F9),
    surfaceVariant = UltronSurfaceVariant,
    onSurfaceVariant = Color(0xFFCBD5E1),
    error = UltronRed,
)

@Composable
fun UltronTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = UltronDarkColorScheme,
        content = content,
    )
}
