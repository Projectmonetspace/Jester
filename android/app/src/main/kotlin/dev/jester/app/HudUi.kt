package dev.jester.app

import android.graphics.Rect
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.asList
import dev.jester.agent.asMap
import dev.jester.agent.num
import dev.jester.agent.str
import kotlinx.coroutines.delay

/** The HUD pill: what Jester is doing, the last steps, and the buttons that matter right now. */
@Composable
fun HudPill(state: Map<String, Any?>, pending: Pending?, look: Look = Look()) {
    val d = LocalDensity.current
    CompositionLocalProvider(LocalDensity provides androidx.compose.ui.unit.Density(d.density * look.size, d.fontScale)) { Pill(state, pending, look) }
}

/** How the pill looks (Settings, Appearance). */
data class Look(val size: Float = 1f, val solid: Float = 1f, val orb: String = "orb") {
    companion object {
        fun of(p: Prefs) = Look((p.num("appearance.size") / 100).toFloat(), (p.num("appearance.opacity") / 100).toFloat(), p.value("appearance.orb").toString())
    }
}

@Composable
private fun Pill(state: Map<String, Any?>, pending: Pending?, look: Look) {
    val s = state.str("state", "hidden")
    if (s == "hidden" && pending == null) { Box(Modifier.size(1.dp)); return }
    val shown = if (pending is Pending.Approve) "approval" else s
    val shape = RoundedCornerShape(26.dp)
    // No size animation: an approval must be readable the moment it appears.
    Column(Modifier.padding(horizontal = 12.dp).widthIn(min = 220.dp, max = 440.dp).clip(shape).background(JColors.surface.copy(alpha = look.solid))
        .border(1.dp, JColors.border, shape).padding(horizontal = 12.dp, vertical = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Orb(shown, style = look.orb)
            Spacer(Modifier.width(10.dp))
            Text(headline(state, pending), color = JColors.text, fontSize = 15.sp, fontWeight = FontWeight.Medium,
                maxLines = if (pending is Pending.Approve) 18 else 3,  // what you approve is never cut
                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
        }
        // Replies and notes are wrapped in full, never cut to the pill's width.
        val reply = state.str("reply").takeIf { it.isNotEmpty() && it != headline(state, pending) && pending == null }
        val note = state["note"].asMap()?.str("text")?.takeIf { it.isNotEmpty() && pending == null }
        (reply ?: note)?.let {
            Spacer(Modifier.height(6.dp))
            Text(it, color = JColors.text, fontSize = 14.sp, maxLines = 12, overflow = TextOverflow.Ellipsis)
        }
        val steps = state["steps"].asList().orEmpty().mapNotNull { it.asMap() }.takeLast(3)
        if (steps.size > 1 && pending == null && s in setOf("thinking", "acting")) {
            Spacer(Modifier.height(6.dp))
            steps.dropLast(1).forEach { st ->
                val status = st.str("status")
                Row(Modifier.padding(vertical = 1.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                    when (status) {
                        "done" -> Sign(Icons.check, JColors.ok, 14.dp)
                        "failed" -> Sign(Icons.x, JColors.bad, 14.dp)
                        else -> Text("•", Modifier.width(14.dp), JColors.support, fontSize = 12.sp, textAlign = TextAlign.Center)
                    }
                    Text(st.str("text"), color = JColors.support, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        val next by TaskRunner.waiting.collectAsState()
        if (next.isNotEmpty() && pending == null && s in setOf("thinking", "acting", "paused")) {
            Spacer(Modifier.height(4.dp))
            Text("Next: ${next[0]}" + if (next.size > 1) " (and ${next.size - 1} more)" else "", color = JColors.support, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        // While the microphone is open for you: who gets what you say, if it can leave the phone.
        val where by ListenService.where.collectAsState()
        where?.short?.takeIf { it.isNotEmpty() && pending == null && s in setOf("ready", "listening") }?.let {
            Spacer(Modifier.height(4.dp))
            Text(it, color = JColors.support, fontSize = 12.sp)
        }
        state.str("warning").takeIf { it.isNotEmpty() }?.let {
            Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
                Sign(Icons.warning, JColors.warn, 14.dp)
                Text(it, color = JColors.warn, fontSize = 12.sp)
            }
        }
        if (pending is Pending.Approve) Countdown(pending.deadline, JColors.warn)
        val buttons = buttons(state, pending)
        if (buttons.isNotEmpty()) {
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.align(Alignment.End)) {
                buttons.forEach { Chip(it) }
            }
        }
    }
}

private fun headline(state: Map<String, Any?>, pending: Pending?): String = when (pending) {
    is Pending.Approve -> pending.prompt
    is Pending.Handoff -> pending.prompt
    is Pending.Point -> pending.label.ifEmpty { "Here" }
    is Pending.Question -> pending.question
    null -> state.str("text").ifEmpty { state.str("task") }
}

private data class Btn(val label: String, val primary: Boolean, val onClick: () -> Unit)

private fun buttons(state: Map<String, Any?>, pending: Pending?): List<Btn> = when (pending) {
    is Pending.Approve -> listOf(Btn("Cancel", false) { TaskRunner.reply(false) }, Btn("Approve", true) { TaskRunner.reply(true) })
    is Pending.Handoff -> listOf(Btn("Stop", false) { TaskRunner.stop() }, Btn("Resume", true) { TaskRunner.resume() })
    is Pending.Point -> listOf(Btn("Stop", false) { TaskRunner.stop() }, Btn("Done", true) { TaskRunner.reply(true) })
    is Pending.Question -> listOf(Btn("Stop", false) { TaskRunner.stop() })
    null -> {
        val b = state["buttons"].asList().orEmpty().map { it.toString() }
        buildList {
            if ("stop" in b) add(Btn("Stop", false) { TaskRunner.stop() })
            if ("hide" in b) add(Btn("Hide", false) { TaskRunner.hideReady() })
            if ("skip" in b) add(Btn("Skip", false) { Scheduled.skip() })
            if ("start" in b) add(Btn("Start now", true) { Scheduled.startNow() })
            if ("resume" in b) add(Btn("Resume", true) { TaskRunner.resume() })
            if ("retry" in b) TaskRunner.lastTask?.let { (task, mode) ->
                add(Btn("Retry", true) { JesterService.instance?.let { TaskRunner.start(it, task, mode) } })
            }
        }
    }
}

@Composable
private fun Chip(b: Btn) {
    Row(Modifier.clip(RoundedCornerShape(24.dp)).background(if (b.primary) JColors.white else JColors.chip).clickable(role = Role.Button, onClick = b.onClick)
        .heightIn(min = 48.dp).padding(horizontal = 18.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        if (b.label == "Stop") Box(Modifier.size(10.dp).background(JColors.bad, RoundedCornerShape(2.dp)))
        Text(b.label, color = if (b.primary) JColors.bg else JColors.text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
    }
}

@Composable
private fun Countdown(deadline: Long, color: Color) {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    val total = remember(deadline) { (deadline - System.currentTimeMillis()).coerceAtLeast(1) }
    LaunchedEffect(deadline) { while (now < deadline) { delay(100); now = System.currentTimeMillis() } }
    Spacer(Modifier.height(8.dp))
    LinearProgressIndicator(progress = { ((deadline - now).toFloat() / total).coerceIn(0f, 1f) }, color = color,
        trackColor = color.copy(alpha = 0.2f), modifier = Modifier.fillMaxWidth().height(3.dp).clip(RoundedCornerShape(2.dp)))
}

/** Where our own marks are on screen, so screenshots can mask them. */
object PointerMarks {
    @Volatile private var current: List<Rect> = emptyList()
    fun set(r: List<Rect>) { current = r }
    fun rects(): List<Rect> = current
}

/** Full-screen, untouchable layer: a ripple where Jester taps, and the marker in "show me" mode. */
@Composable
fun PointerLayer(state: Map<String, Any?>, pending: Pending?, showTaps: Boolean = true) {
    val density = LocalDensity.current
    val cursor = state["cursor"].asMap()
    val pt = (pending as? Pending.Point)
    Box(Modifier.fillMaxSize()) {
        if (showTaps && cursor != null && state.str("state") == "acting") {
            val x = cursor.num("x")!!.toFloat(); val y = cursor.num("y")!!.toFloat()
            val ripple = remember(x, y) { Animatable(0f) }
            LaunchedEffect(x, y) { ripple.animateTo(1f, tween(550)) }
            Canvas(Modifier.fillMaxSize()) {
                val r = 18.dp.toPx() + 26.dp.toPx() * ripple.value
                val left = 1 - ripple.value
                drawCircle(JColors.bg.copy(alpha = 0.7f * left), r, Offset(x, y), style = Stroke(6.dp.toPx()))      // seen on light screens
                drawCircle(JColors.white.copy(alpha = left), r, Offset(x, y), style = Stroke(3.dp.toPx()))
                drawCircle(JColors.white.copy(alpha = 0.35f * left), 14.dp.toPx(), Offset(x, y))
            }
            SideEffect { val s = with(density) { 48.dp.toPx() }.toInt(); PointerMarks.set(listOf(Rect(x.toInt() - s, y.toInt() - s, x.toInt() + s, y.toInt() + s))) }
        } else if (pt == null) SideEffect { PointerMarks.set(emptyList()) }

        AnimatedVisibility(pt != null, enter = fadeIn() + scaleIn(initialScale = 0.6f), exit = fadeOut() + scaleOut()) {
            if (pt == null) return@AnimatedVisibility
            val x = pt.point.first.toFloat(); val y = pt.point.second.toFloat()
            val t = rememberInfiniteTransition(label = "point")
            val pulse by t.animateFloat(0f, 1f, infiniteRepeatable(tween(1100, easing = LinearEasing)), label = "ring")
            Canvas(Modifier.fillMaxSize()) {
                val base = 22.dp.toPx()
                // White with a dark edge, so it is seen on any screen.
                for ((color, wider) in listOf(JColors.bg to 4.dp.toPx(), JColors.white to 0f)) {
                    when (pt.shape) {
                        "box" -> drawRoundRect(color, Offset(x - base * 1.6f, y - base), androidx.compose.ui.geometry.Size(base * 3.2f, base * 2f),
                            androidx.compose.ui.geometry.CornerRadius(10.dp.toPx()), style = Stroke(3.dp.toPx() + wider))
                        "arrow" -> {
                            val p = androidx.compose.ui.graphics.Path().apply {
                                moveTo(x, y); lineTo(x - base * 0.6f, y - base * 1.6f); lineTo(x + base * 0.6f, y - base * 1.6f); close()
                            }
                            if (wider > 0) drawPath(p, color, style = Stroke(wider)) else drawPath(p, color)
                        }
                        else -> drawCircle(color, base, Offset(x, y), style = Stroke(4.dp.toPx() + wider))
                    }
                    drawCircle(color.copy(alpha = 0.6f * (1 - pulse)), base * (1 + pulse), Offset(x, y), style = Stroke(2.dp.toPx() + wider / 2))
                }
            }
            if (pt.label.isNotEmpty()) {
                val labelY = with(density) { (y + 34.dp.toPx()).toDp() }
                val labelX = with(density) { (x - 90.dp.toPx()).coerceAtLeast(8.dp.toPx()).toDp() }
                Box(Modifier.offset(labelX, labelY).widthIn(max = 220.dp).clip(RoundedCornerShape(14.dp)).background(JColors.surface)
                    .border(1.dp, JColors.border, RoundedCornerShape(14.dp)).padding(horizontal = 14.dp, vertical = 9.dp)) {
                    Text(pt.label, color = JColors.text, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                }
            }
            SideEffect { val s = with(density) { 120.dp.toPx() }.toInt(); PointerMarks.set(listOf(Rect(x.toInt() - s, y.toInt() - s, x.toInt() + s, y.toInt() + s * 2))) }
        }
    }
}
