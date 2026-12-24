package dev.jester.app

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

/**
 * Every colour and font the phone app draws with: Project Monet's near-black, white and silver, the same values as the
 * desktop's hud/theme.py (test_theme.py checks that). Colour only ever means a status, and comes with an icon or words.
 */
object JColors {
    val bg = Color(0xFF050505)
    val surface = Color(0xFF111112)
    val selected = Color(0xFF191919)
    val chip = Color(0xFF232325)
    val text = Color(0xFFFAFAFA)
    val support = Color(0xFFA7A6A6)
    val nav = Color(0xFFB6B5B5)
    val muted = Color(0xFF8B8A8A)
    val white = Color(0xFFFFFFFF)
    val line = Color(250, 250, 250, 26)
    val border = Color(250, 250, 250, 46)
    val ok = Color(0xFFA1D0B5)
    val warn = Color(0xFFE6C07A)
    val bad = Color(0xFFFDA9A5)
    val balls = listOf(Color(0xFFFAFAFA), Color(0xFFD4D4D4), Color(0xFFA7A6A6))

    /** The orb's colour when it means a status; null is silver: Jester is at work or waiting for you. */
    fun status(state: String): Color? = when (state) { "approval" -> warn; "paused" -> muted; "done" -> ok; "error" -> bad; else -> null }
}

@OptIn(ExperimentalTextApi::class)
private val Manrope = FontFamily(listOf(FontWeight.Normal, FontWeight.Medium, FontWeight.SemiBold).map {
    Font(R.font.manrope, it, variationSettings = FontVariation.Settings(FontVariation.weight(it.weight)))
})

private val Type = Typography().run {
    fun TextStyle.ours() = copy(fontFamily = Manrope)
    Typography(displayLarge.ours(), displayMedium.ours(), displaySmall.ours(), headlineLarge.ours(), headlineMedium.ours(), headlineSmall.ours(),
        titleLarge.ours(), titleMedium.ours(), titleSmall.ours(), bodyLarge.ours().copy(letterSpacing = TextStyle.Default.letterSpacing),
        bodyMedium.ours(), bodySmall.ours(), labelLarge.ours(), labelMedium.ours(), labelSmall.ours())
}

private val Scheme = with(JColors) {
    darkColorScheme(
        primary = white, onPrimary = bg, primaryContainer = selected, onPrimaryContainer = text,
        secondary = nav, onSecondary = bg, secondaryContainer = selected, onSecondaryContainer = text,
        tertiary = nav, onTertiary = bg, tertiaryContainer = selected, onTertiaryContainer = text,
        background = bg, onBackground = text, surface = bg, onSurface = text, surfaceVariant = surface, onSurfaceVariant = support,
        surfaceTint = bg, inverseSurface = text, inverseOnSurface = bg, inversePrimary = bg,
        error = bad, onError = bg, errorContainer = surface, onErrorContainer = bad, outline = muted, outlineVariant = border,
        surfaceBright = chip, surfaceDim = bg, surfaceContainerLowest = bg, surfaceContainerLow = surface, surfaceContainer = surface,
        surfaceContainerHigh = surface, surfaceContainerHighest = chip)
}

/** Jester has one look, on every phone. */
@Composable
fun JesterTheme(content: @Composable () -> Unit) = MaterialTheme(Scheme,
    Shapes(RoundedCornerShape(10.dp), RoundedCornerShape(10.dp), RoundedCornerShape(14.dp), RoundedCornerShape(16.dp), RoundedCornerShape(20.dp)),
    Type) {
    // The quick sheet, the share screen and the pill draw no Surface, which would set this.
    CompositionLocalProvider(LocalContentColor provides JColors.text, content = content)
}
