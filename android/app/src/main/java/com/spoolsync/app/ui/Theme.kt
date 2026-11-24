package com.spoolsync.app.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// Same colours as the web app (site/css/style.css).
private val Accent = Color(0xFF22B8CF)
private val AccentDark = Color(0xFF0E7C8C)

private val Dark = darkColorScheme(
    primary = Accent,
    onPrimary = Color(0xFF071316),
    primaryContainer = Color(0xFF16424A),
    onPrimaryContainer = Color(0xFFCDF3F9),
    secondary = Accent,
    onSecondary = Color(0xFF071316),
    secondaryContainer = Color(0xFF23272F),
    onSecondaryContainer = Color(0xFFE8EAEF),
    background = Color(0xFF111317),
    onBackground = Color(0xFFE8EAEF),
    surface = Color(0xFF1A1D23),
    onSurface = Color(0xFFE8EAEF),
    surfaceVariant = Color(0xFF23272F),
    onSurfaceVariant = Color(0xFF959CAB),
    surfaceContainer = Color(0xFF1A1D23),
    surfaceContainerHigh = Color(0xFF23272F),
    surfaceContainerHighest = Color(0xFF2C313B),
    surfaceContainerLow = Color(0xFF16181D),
    outline = Color(0xFF3C4352),
    outlineVariant = Color(0xFF2F3440),
    error = Color(0xFFF85149),
    onError = Color.White,
)

private val Light = lightColorScheme(
    primary = AccentDark,
    onPrimary = Color.White,
    primaryContainer = Color(0xFFCDF3F9),
    onPrimaryContainer = Color(0xFF00363E),
    secondary = AccentDark,
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFE3F4F6),
    onSecondaryContainer = Color(0xFF0B2A2F),
    background = Color(0xFFF7F8FA),
    onBackground = Color(0xFF16181D),
    surface = Color.White,
    onSurface = Color(0xFF16181D),
    surfaceVariant = Color(0xFFEEF0F3),
    onSurfaceVariant = Color(0xFF5B6270),
    outline = Color(0xFFC4C9D2),
    error = Color(0xFFC62828),
)

/** Follows the phone's light / dark setting. */
@Composable
fun SpoolSyncTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, content = content)
}
