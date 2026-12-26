package dev.jester.app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.app.SearchManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Path
import android.graphics.Rect
import android.net.Uri
import android.os.Bundle
import android.os.SystemClock
import android.view.Display
import android.view.KeyEvent
import android.view.WindowInsets
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import dev.jester.agent.ActionResult
import dev.jester.agent.Apps
import dev.jester.agent.Device
import dev.jester.agent.Observation
import dev.jester.agent.Point
import dev.jester.agent.Search
import dev.jester.agent.list
import dev.jester.agent.num
import dev.jester.agent.str
import dev.jester.agent.truthy
import kotlin.math.ceil
import kotlin.math.floor
import kotlinx.coroutines.flow.MutableStateFlow
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * The Android device: reads the screen through the accessibility tree and takeScreenshot(), and acts with
 * gestures, ACTION_SET_TEXT and global actions. It only acts while a task the user started is running.
 */
class JesterService : AccessibilityService(), Device {
    override val platform = "android"

    lateinit var overlay: Overlay; private set
    private val tree by lazy { A11yTree(this) }
    @Volatile private var nodes: Map<Int, AccessibilityNodeInfo> = emptyMap()
    private val shotExecutor = Executors.newSingleThreadExecutor()
    @Volatile private var lastShotAt = 0L
    private var lastVolumeDown = 0L

    /** Our own gestures are in flight until this uptime: touches seen before it are not the user's. */
    @Volatile var injectingUntil = 0L; private set

    override fun onServiceConnected() {
        instance = this
        overlay = Overlay(this)
        connected.value = true
        Scheduled.tick()
    }

    override fun onUnbind(intent: Intent?): Boolean {
        TaskRunner.stop("The accessibility service was turned off")
        if (::overlay.isInitialized) overlay.destroy()
        instance = null
        connected.value = false
        return super.onUnbind(intent)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}

    /** Volume-down twice within a second stops a running task (the volume itself is left alone). */
    override fun onKeyEvent(event: KeyEvent): Boolean {
        if (event.keyCode != KeyEvent.KEYCODE_VOLUME_DOWN || !TaskRunner.isRunning) return false
        if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
            val now = SystemClock.uptimeMillis()
            if (now - lastVolumeDown < 1000) { TaskRunner.stop("Stopped with volume-down"); lastVolumeDown = 0 } else lastVolumeDown = now
        }
        return true
    }

    // ------------------------------------------------------------------ observe

    private fun screenSize(): Pair<Int, Int> {
        val b = getSystemService(WindowManager::class.java).currentWindowMetrics.bounds
        return b.width() to b.height()
    }

    private fun statusBar(): Int = runCatching {
        getSystemService(WindowManager::class.java).currentWindowMetrics.windowInsets
            .getInsetsIgnoringVisibility(WindowInsets.Type.statusBars()).top
    }.getOrDefault(0)

    override fun observe(): Observation {
        val (w, h) = screenSize()
        val snap = tree.read()
        nodes = snap.nodes
        val image = screenshot(w, h)
        return Observation("android", w, h, snap.elements, System.currentTimeMillis() / 1000.0, snap.app, snap.title,
            a11yAvailable = snap.elements.isNotEmpty(), image = image)
    }

    /** takeScreenshot() is rate-limited by the system (about 3 per second): wait out the interval if needed. */
    private fun screenshot(screenW: Int, screenH: Int): BitmapImage? {
        val wait = 350 - (SystemClock.uptimeMillis() - lastShotAt)
        if (wait > 0) Thread.sleep(wait)
        repeat(2) { attempt ->
            val latch = CountDownLatch(1)
            var result: Bitmap? = null
            var error = 0
            lastShotAt = SystemClock.uptimeMillis()
            takeScreenshot(Display.DEFAULT_DISPLAY, shotExecutor, object : TakeScreenshotCallback {
                override fun onSuccess(s: ScreenshotResult) {
                    try {
                        val hw = Bitmap.wrapHardwareBuffer(s.hardwareBuffer, s.colorSpace)
                        if (hw != null) {
                            // Downscale while copying to a readable bitmap; the model never needs more than this.
                            val scale = minOf(1.0, MAX_EDGE.toDouble() / max(hw.width, hw.height))
                            val soft = hw.copy(Bitmap.Config.ARGB_8888, false)
                            hw.recycle()
                            result = if (scale < 1.0) Bitmap.createScaledBitmap(soft, (soft.width * scale).roundToInt(),
                                (soft.height * scale).roundToInt(), true).also { if (it !== soft) soft.recycle() }.copy(Bitmap.Config.ARGB_8888, true)
                            else soft.copy(Bitmap.Config.ARGB_8888, true).also { soft.recycle() }
                        }
                    } finally {
                        s.hardwareBuffer.close()
                        latch.countDown()
                    }
                }
                override fun onFailure(code: Int) { error = code; latch.countDown() }
            })
            latch.await(3, TimeUnit.SECONDS)
            result?.let { bmp ->
                val sx = bmp.width.toFloat() / screenW; val sy = bmp.height.toFloat() / screenH
                val ours = overlay.captureRects()
                BitmapImage.mask(bmp, ours, sx, sy)
                // The clock, battery and network speed change by themselves: no sign that a step did something.
                return BitmapImage(bmp, (ours + Rect(0, 0, screenW, statusBar())).map {
                    Rect(floor(it.left * sx).toInt(), floor(it.top * sy).toInt(), ceil(it.right * sx).toInt(), ceil(it.bottom * sy).toInt())
                })
            }
            if (error != ERROR_TAKE_SCREENSHOT_INTERVAL_TIME_SHORT || attempt == 1) return null
            Thread.sleep(400)
        }
        return null
    }

    // ------------------------------------------------------------------ act

    override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult = when (action["action"]) {
        "tap" -> gesture(listOf(points.getValue("target")), stroke(points.getValue("target"), points.getValue("target"), 0, 60))
        "long_press" -> gesture(listOf(points.getValue("target")),
            stroke(points.getValue("target"), points.getValue("target"), 0, (action.num("ms") ?: 700.0).toLong()))
        "swipe" -> swipe(action, points)
        "type" -> type(action)
        "back" -> global(GLOBAL_ACTION_BACK)
        "home" -> global(GLOBAL_ACTION_HOME)
        "recents" -> global(GLOBAL_ACTION_RECENTS)
        "open_app" -> openApp(action.str("package"), action.str("name"))
        else -> ActionResult(false, "${action["action"]} is not supported on Android")
    }

    private fun stroke(from: Point, to: Point, start: Long, duration: Long, willContinue: Boolean = false): GestureDescription.StrokeDescription {
        val p = Path().apply { moveTo(from.first.toFloat(), from.second.toFloat()); if (to != from) lineTo(to.first.toFloat(), to.second.toFloat()) }
        return GestureDescription.StrokeDescription(p, start, max(1L, duration), willContinue)
    }

    /** [at]: the points the gesture touches; the HUD pill gets out of their way first, or it would take the touch. */
    private fun gesture(at: List<Point>, vararg strokes: GestureDescription.StrokeDescription): ActionResult {
        overlay.clearOf(at)
        try { return dispatch(*strokes) } finally { overlay.release() }
    }

    private fun dispatch(vararg strokes: GestureDescription.StrokeDescription): ActionResult {
        val g = GestureDescription.Builder().apply { strokes.forEach { addStroke(it) } }.build()
        val total = strokes.maxOf { it.startTime + it.duration }
        injectingUntil = SystemClock.uptimeMillis() + total + 400
        val latch = CountDownLatch(1)
        var ok = false
        val sent = dispatchGesture(g, object : GestureResultCallback() {
            override fun onCompleted(d: GestureDescription?) { ok = true; latch.countDown() }
            override fun onCancelled(d: GestureDescription?) { latch.countDown() }
        }, null)
        if (!sent) return ActionResult(false, "the system refused the gesture")
        latch.await(total + 3000, TimeUnit.MILLISECONDS)
        injectingUntil = SystemClock.uptimeMillis() + 250
        return if (ok) ActionResult(true) else ActionResult(false, "the gesture was interrupted")
    }

    private fun swipe(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
        val ms = (action.num("ms") ?: 300.0).toLong()
        if ("from" in points && "to" in points) {
            // A drag: hold first so lists and launchers treat it as a pick-up, then move.
            val from = points.getValue("from"); val to = points.getValue("to")
            return gesture(listOf(from, to), stroke(from, to, 0, max(ms, 600L)))
        }
        val (w, h) = screenSize()
        val start = points["target"] ?: (w / 2 to h / 2)
        val dx = (w * 0.35).toInt(); val dy = (h * 0.35).toInt()
        val end = when (action.str("direction")) {
            "up" -> start.first to (start.second - dy).coerceAtLeast(h / 12)
            "down" -> start.first to (start.second + dy).coerceAtMost(h - h / 12)
            "left" -> (start.first - dx).coerceAtLeast(w / 20) to start.second
            "right" -> (start.first + dx).coerceAtMost(w - w / 20) to start.second
            else -> return ActionResult(false, "swipe needs a direction, or from and to")
        }
        return gesture(listOf(start, end), stroke(start, end, 0, ms))
    }

    override fun lineBreaks(action: Map<String, Any?>): String = "text"  // ACTION_SET_TEXT: no key is pressed

    private fun type(action: Map<String, Any?>): ActionResult {
        val target = action["target"] as? Map<*, *>
        val node = (target?.get("element") as? Number)?.let { nodes[it.toInt()] }
            ?: findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: nodes.values.firstOrNull { it.isFocused && it.isEditable }
            ?: return ActionResult(false, "no text field is focused")
        if (!node.isEditable) return ActionResult(false, "that element is not a text field")
        if (!node.isFocused) node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
        if (action.str("text").isEmpty() && !truthy(action["clear"]) && truthy(action["submit"])) return pressEnter(node)
        val current = if (node.isShowingHintText) "" else node.text?.toString() ?: ""
        val text = action.str("text")
        // A one-line field (search box, address bar, name) that still holds an old value is replaced, not added to:
        // otherwise searching again on a results page gives "skydiveskydive". Message bodies keep what's there.
        val replace = truthy(action["clear"]) || current.isEmpty() || !node.isMultiLine || current == text
        val next = if (replace) text else current + text
        val args = Bundle().apply { putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, next) }
        if (!node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) return ActionResult(false, "the field did not accept text")
        return if (truthy(action["submit"])) pressEnter(node) else ActionResult(true)
    }

    private fun pressEnter(node: AccessibilityNodeInfo): ActionResult =
        if (node.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)) ActionResult(true)
        else ActionResult(false, "typed the text, but the field has no Enter action")

    private fun global(a: Int) = if (performGlobalAction(a)) ActionResult(true) else ActionResult(false, "the system refused the action")

    private fun launchers() = packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)

    /** The apps with an icon: package name and the name you see. */
    fun apps(): List<Pair<String, String>> = launchers().map { it.activityInfo.packageName to it.loadLabel(packageManager).toString() }

    private var named: Pair<Long, List<Pair<String, String>>> = 0L to emptyList()

    /** The same, read once a minute at most: a hundred names take a moment. */
    @Synchronized private fun known(): List<Pair<String, String>> {
        val now = SystemClock.elapsedRealtime()
        if (named.second.isEmpty() || now - named.first > 60_000) named = now to apps()
        return named.second
    }

    override fun appNames(): List<String> = known().map { it.second }
    @Synchronized override fun appName(app: String): String? {
        if (app.isBlank()) return null
        if (SystemClock.elapsedRealtime() - named.first <= 60_000)
            named.second.firstOrNull { it.first == app }?.let { return it.second }
        // A single foreground check must not enumerate every installed app or load its labels.
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setPackage(app)
        return packageManager.queryIntentActivities(intent, 0).firstOrNull()?.loadLabel(packageManager)?.toString()
    }

    /** Which app is in front, without a picture. Null: it can't be told. */
    override fun front(): Observation? = tree.read(0).let { if (it.app.isEmpty()) null else Observation("android", 0, 0, app = it.app, windowTitle = it.title) }

    /** Open this one app and nothing else. */
    fun openEarly(pkg: String): ActionResult = openApp(pkg, "")

    /** The results for these words, in this app: its own link or search request, for the apps in spec/search.json. */
    override fun search(app: String, query: String, inside: String): ActionResult? {
        val have = known()
        val pkg = have.firstOrNull { it.first == app }?.first
            ?: (if (app == "browser") packageManager.resolveActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://example.com")), PackageManager.MATCH_DEFAULT_ONLY)
                ?.activityInfo?.packageName else Apps.choose(app, have.map { it.second })?.let { have[it.index].first }) ?: return null
        val link = Search.direct(pkg, query) ?: return null
        val intent = if (link.isEmpty()) Intent(Intent.ACTION_SEARCH).putExtra(SearchManager.QUERY, query) else Intent(Intent.ACTION_VIEW, Uri.parse(link))
        try { startActivity(intent.setPackage(pkg).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) } catch (e: Exception) { return ActionResult(false, e.javaClass.simpleName) }
        val end = SystemClock.uptimeMillis() + (Search.appWaitS * 1000).toLong()
        while (tree.read(0).app != pkg) {
            if (SystemClock.uptimeMillis() > end) return ActionResult(false, "it didn't come to the front")
            Thread.sleep(50)
        }
        return ActionResult(true)
    }

    private fun openApp(pkg: String, name: String): ActionResult {
        val pm = packageManager
        val intent = when {
            pkg.isNotEmpty() -> pm.getLaunchIntentForPackage(pkg)
            else -> {
                val q = name.trim().lowercase()
                val apps = launchers().map { it to it.loadLabel(pm).toString().lowercase() }
                val hit = Apps.choose(name, apps.map { it.second })?.let { apps[it.index] } ?: apps.firstOrNull { it.second.startsWith(q) }
                    ?: apps.firstOrNull { q in it.second } ?: apps.firstOrNull { it.first.activityInfo.packageName.lowercase().endsWith(".$q") }
                hit?.first?.activityInfo?.let { Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER).setClassName(it.packageName, it.name) }
            }
        } ?: return ActionResult(false, "no app called “${pkg.ifEmpty { name }}” is installed")
        return try {
            startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED))
            ActionResult(true)
        } catch (e: Exception) {
            ActionResult(false, "could not open it: ${e.javaClass.simpleName}")
        }
    }

    companion object {
        const val MAX_EDGE = 1280
        @Volatile var instance: JesterService? = null; private set
        val connected = MutableStateFlow(false)
    }
}
