package dev.jester.app

import android.graphics.Rect
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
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
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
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
fun HudPill(state: Map<String, Any?>, pending: Pending?, dark: Boolean) {
    val s = state.str("state", "hidden")
    if (s == "hidden" && pending == null) { Box(Modifier.size(1.dp)); return }
    val g = if (dark) JColors.darkGlass else JColors.lightGlass
    val accent = JColors.stateColor(if (pending is Pending.Approve) "approval" else s)
    val shape = RoundedCornerShape(26.dp)
    Box(Modifier.padding(horizontal = 12.dp)) { // no size animation: an approval must be readable the moment it appears
        // Glass: a blurred glow of the three juggling balls (RenderEffect blur on Android 12+) under a tinted surface.
        Box(Modifier.matchParentSize().clip(shape)) {
            Row(Modifier.matchParentSize().blur(28.dp), horizontalArrangement = Arrangement.SpaceEvenly, verticalAlignment = Alignment.CenterVertically) {
                (JColors.balls + accent).forEach { c -> Box(Modifier.size(64.dp).background(c.copy(alpha = if (dark) 0.35f else 0.28f), CircleShape)) }
            }
            Box(Modifier.matchParentSize().background(g.surface))
        }
        // The width limits sit on the content, so the glass behind it and the border always match.
        Column(Modifier.widthIn(min = 220.dp, max = 440.dp).border(1.dp, g.border, shape).padding(horizontal = 16.dp, vertical = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                StateDot(accent, busy = s in setOf("thinking", "acting", "listening", "ready") && pending == null)
                Spacer(Modifier.width(10.dp))
                Text(headline(state, pending), color = g.text, fontSize = 15.sp, fontWeight = FontWeight.Medium,
                    maxLines = if (pending is Pending.Approve) 18 else 3,  // what you approve is never cut
                    overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
            }
            // Replies and notes are wrapped in full, never cut to the pill's width.
            val reply = state.str("reply").takeIf { it.isNotEmpty() && it != headline(state, pending) && pending == null }
            val note = state["note"].asMap()?.str("text")?.takeIf { it.isNotEmpty() && pending == null }
            (reply ?: note)?.let {
                Spacer(Modifier.height(6.dp))
                Text(it, color = g.text, fontSize = 14.sp, maxLines = 12, overflow = TextOverflow.Ellipsis)
            }
            val steps = state["steps"].asList().orEmpty().mapNotNull { it.asMap() }.takeLast(3)
            if (steps.size > 1 && pending == null && s in setOf("thinking", "acting")) {
                Spacer(Modifier.height(6.dp))
                steps.dropLast(1).forEach { st ->
                    val mark = when (st.str("status")) { "done" -> "✓"; "failed" -> "✗"; else -> "•" }
                    Text("$mark  ${st.str("text")}", color = g.dim, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            // While the microphone is open for you: who gets what you say, if it can leave the phone.
            val where by ListenService.where.collectAsState()
            where?.short?.takeIf { it.isNotEmpty() && pending == null && s in setOf("ready", "listening") }?.let {
                Spacer(Modifier.height(4.dp))
                Text(it, color = g.dim, fontSize = 12.sp)
            }
            state.str("warning").takeIf { it.isNotEmpty() }?.let { Text(it, color = JColors.stateColor("approval"), fontSize = 12.sp) }
            if (pending is Pending.Approve) Countdown(pending.deadline, accent)
            val buttons = buttons(state, pending)
            if (buttons.isNotEmpty()) {
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.align(Alignment.End)) {
                    buttons.forEach { (label, primary, onClick) -> Chip(label, if (primary) accent else g.chip, if (primary) Color.White else g.text, onClick) }
                }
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
            if ("stop" in b) add(Btn("Stop", "resume" !in b) { TaskRunner.stop() })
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
private fun Chip(label: String, bg: Color, fg: Color, onClick: () -> Unit) {
    Box(Modifier.clip(RoundedCornerShape(18.dp)).background(bg).clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 9.dp)) {
        Text(label, color = fg, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun StateDot(color: Color, busy: Boolean) {
    val t = rememberInfiniteTransition(label = "dot")
    val pulse by t.animateFloat(0.55f, 1f, infiniteRepeatable(tween(700, easing = LinearEasing), RepeatMode.Reverse), label = "pulse")
    Box(Modifier.size(12.dp).background(color.copy(alpha = if (busy) pulse else 1f), CircleShape))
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
fun PointerLayer(state: Map<String, Any?>, pending: Pending?) {
    val density = LocalDensity.current
    val cursor = state["cursor"].asMap()
    val pt = (pending as? Pending.Point)
    Box(Modifier.fillMaxSize()) {
        if (cursor != null && state.str("state") == "acting") {
            val x = cursor.num("x")!!.toFloat(); val y = cursor.num("y")!!.toFloat()
            val ripple = remember(x, y) { Animatable(0f) }
            LaunchedEffect(x, y) { ripple.animateTo(1f, tween(550)) }
            val color = JColors.stateColor("acting")
            Canvas(Modifier.fillMaxSize()) {
                val r = 18.dp.toPx() + 26.dp.toPx() * ripple.value
                drawCircle(color.copy(alpha = 0.9f * (1 - ripple.value)), r, Offset(x, y), style = Stroke(3.dp.toPx()))
                drawCircle(color.copy(alpha = 0.35f * (1 - ripple.value)), 14.dp.toPx(), Offset(x, y))
            }
            SideEffect { val s = with(density) { 48.dp.toPx() }.toInt(); PointerMarks.set(listOf(Rect(x.toInt() - s, y.toInt() - s, x.toInt() + s, y.toInt() + s))) }
        } else if (pt == null) SideEffect { PointerMarks.set(emptyList()) }

        AnimatedVisibility(pt != null, enter = fadeIn() + scaleIn(initialScale = 0.6f), exit = fadeOut() + scaleOut()) {
            if (pt == null) return@AnimatedVisibility
            val x = pt.point.first.toFloat(); val y = pt.point.second.toFloat()
            val color = JColors.stateColor("pointing")
            val t = rememberInfiniteTransition(label = "point")
            val pulse by t.animateFloat(0f, 1f, infiniteRepeatable(tween(1100, easing = LinearEasing)), label = "ring")
            Canvas(Modifier.fillMaxSize()) {
                val base = 22.dp.toPx()
                when (pt.shape) {
                    "box" -> drawRoundRect(color, Offset(x - base * 1.6f, y - base), androidx.compose.ui.geometry.Size(base * 3.2f, base * 2f),
                        androidx.compose.ui.geometry.CornerRadius(10.dp.toPx()), style = Stroke(3.dp.toPx()))
                    "arrow" -> {
                        val p = androidx.compose.ui.graphics.Path().apply {
                            moveTo(x, y); lineTo(x - base * 0.6f, y - base * 1.6f); lineTo(x + base * 0.6f, y - base * 1.6f); close()
                        }
                        drawPath(p, color)
                    }
                    else -> drawCircle(color, base, Offset(x, y), style = Stroke(4.dp.toPx()))
                }
                drawCircle(color.copy(alpha = 0.5f * (1 - pulse)), base * (1 + pulse), Offset(x, y), style = Stroke(2.dp.toPx()))
            }
            if (pt.label.isNotEmpty()) {
                val labelY = with(density) { (y + 34.dp.toPx()).toDp() }
                val labelX = with(density) { (x - 90.dp.toPx()).coerceAtLeast(8.dp.toPx()).toDp() }
                Box(Modifier.offset(labelX, labelY).widthIn(max = 220.dp).clip(RoundedCornerShape(14.dp)).background(color).padding(horizontal = 12.dp, vertical = 7.dp)) {
                    Text(pt.label, color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                }
            }
            SideEffect { val s = with(density) { 120.dp.toPx() }.toInt(); PointerMarks.set(listOf(Rect(x.toInt() - s, y.toInt() - s, x.toInt() + s, y.toInt() + s * 2))) }
        }
    }
}
