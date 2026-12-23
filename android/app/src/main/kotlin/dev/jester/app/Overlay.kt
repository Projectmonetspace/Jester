package dev.jester.app

import android.annotation.SuppressLint
import android.graphics.PixelFormat
import android.graphics.Rect
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.WindowManager.LayoutParams as LP
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.platform.ComposeView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.setViewTreeLifecycleOwner
import androidx.savedstate.SavedStateRegistry
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner
import androidx.savedstate.setViewTreeSavedStateRegistryOwner
import dev.jester.agent.AgentControl
import dev.jester.agent.str
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * The on-screen parts, all TYPE_ACCESSIBILITY_OVERLAY windows (no "draw over other apps" permission needed):
 *  - the HUD pill at the top (state, steps, Stop / Approve / Resume),
 *  - a full-screen, untouchable layer for the tap ripple and point-mode markers,
 *  - a 1-pixel touch watcher: any touch the user makes while a task runs pauses the agent (takeover).
 */
class Overlay(private val service: JesterService) {
    private val wm = service.getSystemService(WindowManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private val owner = OverlayOwner()
    private var hud: ComposeView? = null
    private var pointer: ComposeView? = null
    private var watcher: View? = null
    @Volatile private var control: AgentControl? = null


    /** You put the pill at the bottom (Settings, Appearance). */
    private val low get() = JesterApp.instance.prefs.value("appearance.position") == "bottom"

    private fun compose(content: @androidx.compose.runtime.Composable () -> Unit) = ComposeView(service).apply {
        setViewTreeLifecycleOwner(owner)
        setViewTreeSavedStateRegistryOwner(owner)
        setContent(content)
    }

    private fun ensureHud() {
        owner.start()
        if (hud == null) {
            hud = compose {
                val state by TaskRunner.hud.collectAsState()
                val pending by TaskRunner.pending.collectAsState()
                JesterTheme { HudPill(state, pending, Look.of(JesterApp.instance.prefs)) }
            }.also { wm.addView(it, params(LP.WRAP_CONTENT, LP.WRAP_CONTENT, touchable = true).apply {
                gravity = (if (low) Gravity.BOTTOM else Gravity.TOP) or Gravity.CENTER_HORIZONTAL
                y = (service.resources.displayMetrics.density * if (low) 56 else 8).toInt()
            }) }
        }
    }

    /** Hands-free: show the pill without a task (waiting for your next one, or listening to you). */
    fun showIdle() = main.post { ensureHud() }

    /** Take the idle pill away again (a task keeps it). */
    fun hideIdle() = main.post {
        if (TaskRunner.isRunning || control != null) return@post
        hud?.let { runCatching { wm.removeView(it) } }
        hud = null; lastRects = emptyList()
        owner.stop()
    }

    fun taskStarted(ctl: AgentControl) = main.post {
        control = ctl
        ensureHud()
        moveHud(toBottom = low)
        if (pointer == null) {
            pointer = compose {
                val state by TaskRunner.hud.collectAsState()
                val pending by TaskRunner.pending.collectAsState()
                PointerLayer(state, pending, JesterApp.instance.prefs.on("appearance.cursor"))
            }.also { wm.addView(it, params(LP.MATCH_PARENT, LP.MATCH_PARENT, touchable = false)) }
        }
        if (watcher == null) addWatcher()
    }

    fun taskEnded() = main.postDelayed({
        control = null
        // Leave the final "done" / error pill up briefly, then remove everything.
        if (!TaskRunner.isRunning) {
            listOfNotNull(pointer, watcher).forEach { runCatching { wm.removeView(it) } }
            pointer = null; watcher = null
            // A reply stays long enough to read: about 20 characters a second, at most 12 s more.
            val keep = 3500L + minOf(12_000L, TaskRunner.hud.value.str("reply").length * 50L)
            main.postDelayed({ if (!TaskRunner.isRunning && !TaskRunner.keepPill) { hud?.let { runCatching { wm.removeView(it) } }; hud = null; lastRects = emptyList(); owner.stop() } }, keep)
        }
    }, 50)

    fun destroy() = main.post {
        listOfNotNull(hud, pointer, watcher).forEach { runCatching { wm.removeView(it) } }
        hud = null; pointer = null; watcher = null; lastRects = emptyList()
        owner.stop()
    }

    // ------------------------------------------------------------------ keeping out of the way

    private val density get() = service.resources.displayMetrics.density

    private fun hudRect(pad: Int): Rect? {
        val v = hud?.takeIf { it.isAttachedToWindow && it.width > 0 } ?: return null
        val loc = IntArray(2); v.getLocationOnScreen(loc)
        return Rect(loc[0] - pad, loc[1] - pad, loc[0] + v.width + pad, loc[1] + v.height + pad)
    }

    private fun onMain(block: () -> Unit) {
        val latch = CountDownLatch(1)
        main.post { try { block() } finally { latch.countDown() } }
        latch.await(1, TimeUnit.SECONDS)
    }

    private fun moveHud(toBottom: Boolean) {
        val v = hud ?: return
        val lp = v.layoutParams as? LP ?: return
        val gravity = (if (toBottom) Gravity.BOTTOM else Gravity.TOP) or Gravity.CENTER_HORIZONTAL
        val y = ((if (toBottom) 56 else 8) * density).toInt() // clear of the gesture bar at the bottom
        if (lp.gravity == gravity && lp.y == y) return
        lp.gravity = gravity; lp.y = y
        runCatching { wm.updateViewLayout(v, lp) }
    }

    private fun setTouchable(on: Boolean) {
        val v = hud ?: return
        val lp = v.layoutParams as? LP ?: return
        val flags = if (on) lp.flags and LP.FLAG_NOT_TOUCHABLE.inv() else lp.flags or LP.FLAG_NOT_TOUCHABLE
        if (flags == lp.flags) return
        lp.flags = flags
        runCatching { wm.updateViewLayout(v, lp) }
    }

    /**
     * Called on the agent thread just before a gesture. If a point of it is under the pill, the pill moves to the
     * other end of the screen (and stays there); if it still covers the point (a very tall pill, a small screen),
     * it lets touches through until [release]. Without this the tap lands on the pill and the app never gets it.
     */
    fun clearOf(points: List<Pair<Int, Int>>) {
        if (points.isEmpty()) return
        val pad = (12 * density).toInt()
        var moved = false
        onMain {
            val r = hudRect(pad) ?: return@onMain
            if (points.none { (x, y) -> r.contains(x, y) }) return@onMain
            val screenH = service.resources.displayMetrics.heightPixels
            moveHud(toBottom = points.first().second < screenH / 2)
            moved = true
        }
        if (!moved) return
        Thread.sleep(150) // the window manager lays the pill out again on the next frames
        onMain {
            val r = hudRect(pad)
            if (r != null && points.any { (x, y) -> r.contains(x, y) }) { setTouchable(false); passThrough = true }
            lastRects = emptyList() // measure again for the next screenshot mask
        }
    }

    @Volatile private var passThrough = false

    /** After the gesture: the pill takes touches again (Stop, Approve). */
    fun release() {
        if (!passThrough) return
        passThrough = false
        main.post { setTouchable(true) }
    }

    /** Last rects measured on the main thread; read from the agent thread when the main thread is busy. */
    @Volatile private var lastRects: List<Rect> = emptyList()

    /** Screen rects of our own drawings, so screenshots can be masked (the model must not read the HUD). */
    fun captureRects(): List<Rect> {
        val latch = CountDownLatch(1)
        main.post {
            val out = mutableListOf<Rect>()
            hud?.takeIf { it.isAttachedToWindow && it.width > 0 }?.let { v ->
                val loc = IntArray(2); v.getLocationOnScreen(loc)
                out += Rect(loc[0], loc[1], loc[0] + v.width, loc[1] + v.height)
            }
            out += PointerMarks.rects()
            lastRects = out
            latch.countDown()
        }
        // If the main thread is slow, fall back to the previous measurement (the pill rarely moves).
        latch.await(1, TimeUnit.SECONDS)
        return lastRects
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun addWatcher() {
        val v = View(service)
        v.setOnTouchListener { _, e ->
            if (e.actionMasked == MotionEvent.ACTION_OUTSIDE) onOutsideTouch()
            false
        }
        val p = params(1, 1, touchable = true).apply {
            gravity = Gravity.TOP or Gravity.START
            flags = flags or LP.FLAG_WATCH_OUTSIDE_TOUCH
        }
        wm.addView(v, p)
        watcher = v
    }

    /** A touch anywhere outside our windows. Our own injected gestures also arrive here: those are ignored. */
    private fun onOutsideTouch() {
        val ctl = control ?: return
        if (SystemClock.uptimeMillis() < service.injectingUntil) return
        if (TaskRunner.pending.value != null || ctl.paused || ctl.stopped) return // the user is meant to be using it now
        ctl.userActivity()
    }

    private fun params(w: Int, h: Int, touchable: Boolean) = LP(w, h, LP.TYPE_ACCESSIBILITY_OVERLAY,
        LP.FLAG_NOT_FOCUSABLE or LP.FLAG_NOT_TOUCH_MODAL or LP.FLAG_LAYOUT_IN_SCREEN or LP.FLAG_LAYOUT_NO_LIMITS or
            (if (touchable) 0 else LP.FLAG_NOT_TOUCHABLE), PixelFormat.TRANSLUCENT).apply {
        layoutInDisplayCutoutMode = LP.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
        title = "Jester overlay"
    }

    /** Compose needs a lifecycle and saved-state owner; a service window has neither, so we provide one. */
    private class OverlayOwner : LifecycleOwner, SavedStateRegistryOwner {
        private val registry = LifecycleRegistry(this)
        private val saved = SavedStateRegistryController.create(this).apply { performRestore(null) }
        override val lifecycle: Lifecycle get() = registry
        override val savedStateRegistry: SavedStateRegistry get() = saved.savedStateRegistry
        fun start() { if (registry.currentState < Lifecycle.State.RESUMED) registry.currentState = Lifecycle.State.RESUMED }
        fun stop() { if (registry.currentState > Lifecycle.State.CREATED) registry.currentState = Lifecycle.State.CREATED }
        init { registry.currentState = Lifecycle.State.CREATED }
    }
}
