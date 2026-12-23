package dev.jester.app

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin

/**
 * The orb: silver while Jester works, amber when it needs you, green when done, red when something is wrong. What it is
 * doing is the dark sign on it, how that moves, and the ring around it, never the colour alone. The same drawing as the
 * desktop's hud/view.py. With animations off in Android's settings it stands still, and the signs still differ.
 */
@Composable
fun Orb(state: String, size: Dp = 40.dp, style: String = "orb") {
    val lap = when (state) { "listening", "acting" -> 1100; "pointing" -> 1400; "thinking" -> 1600; else -> 0 }
    if (lap == 0) Orb(state, size, style) { 0f }            // at rest it costs nothing
    else {
        val beat = rememberInfiniteTransition(label = "orb").animateFloat(0f, 1f, infiniteRepeatable(tween(lap, easing = LinearEasing)), label = "beat")
        Orb(state, size, style) { beat.value }
    }
}

@Composable
private fun Orb(state: String, size: Dp, style: String, beat: () -> Float) {
    Canvas(Modifier.size(size)) {
        // Drawn in the desktop's units: an orb of radius 17.5 with room for its ring, around (0, 0).
        withTransform({ translate(center.x, center.y); scale(this@Canvas.size.width / 44, this@Canvas.size.width / 44, Offset.Zero) }) { orb(state, beat(), style) }
    }
}

private var Ink = JColors.bg                 // the sign on the orb; light inside a ring. Drawing is on one thread
private fun ink(width: Float) = Stroke(width, cap = StrokeCap.Round, join = StrokeJoin.Round)
private fun DrawScope.dot(x: Float, y: Float, r: Float) = drawCircle(Ink, r, Offset(x, y))
private fun DrawScope.bar(x1: Float, y1: Float, x2: Float, y2: Float, w: Float) = drawLine(Ink, Offset(x1, y1), Offset(x2, y2), w, StrokeCap.Round)
private fun DrawScope.ring(color: Color, start: Float, part: Float) {
    val at = Offset(-21f, -21f); val box = Size(42f, 42f)
    drawArc(color.copy(alpha = 0.22f), 0f, 360f, false, at, box, style = Stroke(2f))
    drawArc(color, start - 90, 360 * part, false, at, box, style = Stroke(2f, cap = StrokeCap.Round))
}

private fun DrawScope.orb(state: String, beat: Float, style: String) {
    val rad = if (style == "dot") 12.6f else 17.5f
    val color = JColors.status(state)
    Ink = if (style == "ring") color ?: JColors.text else JColors.bg
    if (style == "ring") drawCircle(Ink, rad - 0.9f, Offset.Zero, style = Stroke(1.8f))
    else if (color != null) drawCircle(color, rad, Offset.Zero)
    else drawCircle(Brush.radialGradient(listOf(JColors.white, JColors.nav), Offset(-rad * 0.28f, -rad * 0.44f), rad * 1.7f), rad, Offset.Zero)
    val k = rad / 17.5f
    withTransform({ scale(k, k, Offset.Zero) }) { sign(state, beat) }
}

private fun DrawScope.sign(state: String, beat: Float) {
    when (state) {
        "listening" -> listOf(2.5f, 5f, 8f, 5f, 2.5f).forEachIndexed { i, h ->          // bars that rise and fall
            val y = h * (0.8f + 0.25f * sin(beat * 2 * PI.toFloat() + i * 1.7f))
            bar((i - 2) * 4.3f, -y, (i - 2) * 4.3f, y, 2.6f)
        }
        "thinking" -> repeat(3) { i ->                                                  // three balls going round
            val a = 2 * PI.toFloat() * (beat + i / 3f) - PI.toFloat() / 2
            dot(cos(a) * 7, sin(a) * 7, 3.2f)
        }
        "acting" -> {                                                                   // a pointer, and a ring that runs
            val p = Path().apply { moveTo(-5f, -7.5f); lineTo(7.5f, -1.3f); lineTo(2.1f, 0.4f); lineTo(-0.3f, 5.6f); close() }
            drawPath(p, Ink); drawPath(p, Ink, style = ink(1.6f))
            ring(JColors.text, beat * 360, 0.28f)
        }
        "pointing" -> {                                                                 // cross-hairs, and one slow pulse
            drawCircle(Ink, 6.4f, Offset.Zero, style = Stroke(2.2f))
            for ((x, y) in listOf(0f to -1f, 0f to 1f, -1f to 0f, 1f to 0f)) bar(x * 7, y * 7, x * 10.4f, y * 10.4f, 2.2f)
            dot(0f, 0f, 1.8f)
            drawCircle(JColors.text.copy(alpha = 1 - beat), 18 + 3 * (1 - (1 - beat).pow(3)), Offset.Zero, style = Stroke(2f))
        }
        "approval" -> {
            val p = Path().apply { moveTo(-3.6f, -3.4f); cubicTo(-3.4f, -8.6f, 4.2f, -8.2f, 3.7f, -3.2f); cubicTo(3.3f, -0.7f, 0f, -0.6f, 0f, 2.6f) }
            drawPath(p, Ink, style = ink(2.6f)); dot(0f, 7f, 1.7f)
        }
        "paused" -> for (x in listOf(-5.6f, 1.8f)) drawRoundRect(Ink, Offset(x, -7f), Size(3.8f, 14f), CornerRadius(1.6f))
        "done" -> drawPath(Path().apply { moveTo(-7f, 0.5f); lineTo(-2.2f, 5.1f); lineTo(6.8f, -4.5f) }, Ink, style = ink(2.8f))
        "error" -> { bar(0f, -7.6f, 0f, 1.4f, 3f); dot(0f, 7f, 1.8f) }
        else -> dot(0f, 0f, 4f)                                                         // waiting for you: one dot, at rest
    }
}

/** Jester's mark: three silver balls in the air. */
@Composable
fun Mark(size: Int = 44) = Canvas(Modifier.size(size.dp)) {
    val k = this.size.width / 24
    listOf(12f to 6.2f, 5.4f to 16.8f, 18.6f to 16.8f).zip(JColors.balls).forEach { (at, c) -> drawCircle(c, 4.2f * k, Offset(at.first * k, at.second * k)) }
}

/** The icons, from Lucide (ISC; some from Feather, MIT; see NOTICE.md). */
object Icons {
    private fun lucide(vararg paths: String) = ImageVector.Builder("lucide", 24.dp, 24.dp, 24f, 24f).apply {
        paths.forEach { addPath(addPathNodes(it), stroke = SolidColor(Color.Black), strokeLineWidth = 1.8f,
            strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round) }
    }.build()
    val mic = lucide("M12 19v3", "M19 10v2a7 7 0 0 1-14 0v-2", "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z")
    val check = lucide("M20 6 9 17l-5-5")
    val x = lucide("M18 6 6 18", "m6 6 12 12")
    val alert = lucide("M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20z", "M12 8v4", "M12 16h.01")
    val brain = lucide("M12 18V5", "M15 13a4.17 4.17 0 0 1-3-4 4.17 4.17 0 0 1-3 4", "M17.707 6.294A3 3 0 1 0 12 5a3 3 0 1 0-5.707 1.294", "M17.996 5.125a4 4 0 0 1 2.526 5.77", "M18 18a4 4 0 0 0 2-7.465", "M19.967 17.482a4 4 0 1 1-7.967.517 4 4 0 1 1-7.967-.517", "M6 18a4 4 0 0 1-2-7.465", "M6.004 5.125a4 4 0 0 0-2.526 5.77")
    val key = lucide("M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1 0-4-4z", "M16.5 7a0.5 0.5 0 1 0 0 1a0.5 0.5 0 1 0 0 -1z")
    val sliders = lucide("M10 5H3", "M12 19H3", "M14 3v4", "M16 17v4", "M21 12h-9", "M21 19h-5", "M21 5h-7", "M8 10v4", "M8 12H3")
    val palette = lucide("M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z", "M13.5 6a0.5 0.5 0 1 0 0 1a0.5 0.5 0 1 0 0 -1z", "M17.5 10a0.5 0.5 0 1 0 0 1a0.5 0.5 0 1 0 0 -1z", "M6.5 12a0.5 0.5 0 1 0 0 1a0.5 0.5 0 1 0 0 -1z", "M8.5 7a0.5 0.5 0 1 0 0 1a0.5 0.5 0 1 0 0 -1z")
    val eye = lucide("M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0", "M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0 -6z")
    val shield = lucide("M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z", "m9 12 2 2 4-4")
    val tune = lucide("M14 17H5", "M19 7h-9", "M17 14a3 3 0 1 0 0 6a3 3 0 1 0 0 -6z", "M7 4a3 3 0 1 0 0 6a3 3 0 1 0 0 -6z")
    val info = lucide("M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0 -20z", "M12 16v-4", "M12 8h.01")
    val lock = lucide("M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-7a2 2 0 0 1 2 -2z", "M7 11V7a5 5 0 0 1 10 0v4")
    val reset = lucide("M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8", "M3 3v5h5")
    val minus = lucide("M5 12h14")
    val plus = lucide("M5 12h14", "M12 5v14")
    val next = lucide("m9 18 6-6-6-6")
    val search = lucide("m21 21-4.34-4.34", "M11 3a8 8 0 1 0 0 16a8 8 0 1 0 0 -16z")
    val trash = lucide("M10 11v6", "M14 11v6", "M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6", "M3 6h18", "M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2")
    val warning = lucide("m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3", "M12 9v4", "M12 17h.01")
}

/** One of [Icons], beside words that say the same (so a screen reader skips it), unless it stands alone and has a [label]. */
@Composable
fun Sign(icon: ImageVector, color: Color = LocalContentColor.current, size: Dp = 16.dp, label: String? = null) =
    Icon(icon, label, Modifier.size(size), tint = color)
