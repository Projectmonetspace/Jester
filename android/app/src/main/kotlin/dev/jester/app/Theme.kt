package dev.jester.app

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

/** Jester's own look (same as the desktop HUD): a frosted surface, one colour per state, three juggling balls. */
object JColors {
    val state = mapOf(
        "hidden" to Color(0xFF94A3B8), "listening" to Color(0xFF22D3EE), "thinking" to Color(0xFFA78BFA),
        "acting" to Color(0xFF60A5FA), "pointing" to Color(0xFFF472B6), "approval" to Color(0xFFF59E0B),
        "paused" to Color(0xFF94A3B8), "done" to Color(0xFF22C55E), "error" to Color(0xFFEF4444),
        "ready" to Color(0xFF22D3EE),
    )
    val balls = listOf(Color(0xFF22D3EE), Color(0xFFF472B6), Color(0xFFFBBF24))

    class Glass(val dark: Boolean, val surface: Color, val border: Color, val text: Color, val dim: Color, val chip: Color)

    val darkGlass = Glass(true, Color(18, 18, 26, 200), Color(255, 255, 255, 34), Color(0xFFF4F4F6), Color(0xFFA3A3B2), Color(255, 255, 255, 26))
    val lightGlass = Glass(false, Color(252, 252, 255, 214), Color(15, 15, 40, 26), Color(0xFF14141C), Color(0xFF5B5B6B), Color(20, 20, 40, 18))

    fun stateColor(s: String) = state[s] ?: state.getValue("acting")
}

@Composable
fun JesterTheme(dark: Boolean, content: @Composable () -> Unit) {
    val scheme = if (dark) darkColorScheme(primary = Color(0xFFA78BFA), secondary = Color(0xFF22D3EE), tertiary = Color(0xFFF472B6),
        background = Color(0xFF0F0F16), surface = Color(0xFF17171F), surfaceVariant = Color(0xFF22222C))
    else lightColorScheme(primary = Color(0xFF6D4AE0), secondary = Color(0xFF0891B2), tertiary = Color(0xFFDB2777),
        background = Color(0xFFF7F7FB), surface = Color.White, surfaceVariant = Color(0xFFEDEDF4))
    MaterialTheme(colorScheme = scheme, content = content)
}
