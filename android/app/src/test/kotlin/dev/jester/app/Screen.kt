package dev.jester.app

import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.node.RootForTest
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.unit.dp
import org.robolectric.Robolectric
import org.robolectric.Shadows.shadowOf
import java.io.File
import java.time.Duration

/**
 * A part of the app on a pretend phone: read it, tap it. Under Robolectric, Compose redraws only in the first test of a
 * process (later ones get a new main thread), so a test that taps needs a class of its own; build.gradle.kts gives every class a process.
 * [draws]: draw while waiting too: a long list lays out new rows only when it is drawn.
 */
internal class Screen(private val draws: Boolean = false, content: @Composable () -> Unit) {
    private val activity = Robolectric.buildActivity(MainActivity::class.java).create()

    init {
        activity.get().setContent { JesterTheme { Surface { Column(Modifier.padding(24.dp)) { content() } } } }
        activity.start().resume().visible()
        shadowOf(Looper.getMainLooper()).idle()
    }

    fun close() { activity.pause().stop().destroy() }

    /** Every window's root, the newest (a dialog) last. */
    private fun roots() = WindowInspector.getGlobalWindowViews()

    private fun nodes(): List<SemanticsNode> = roots().flatMap { root ->
        val out = mutableListOf<SemanticsNode>()
        fun walk(n: SemanticsNode) { out += n; n.children.forEach(::walk) }
        fun find(v: View) {
            if (v is RootForTest) walk(v.semanticsOwner.rootSemanticsNode)
            if (v is ViewGroup) for (i in 0 until v.childCount) find(v.getChildAt(i))
        }
        find(root); out
    }

    private fun text(n: SemanticsNode) = n.config.getOrNull(SemanticsProperties.Text).orEmpty().map { it.text }
    fun texts() = nodes().flatMap { text(it) }

    fun tap(label: String) {
        fun find() = nodes().lastOrNull { n -> n.config.getOrNull(SemanticsActions.OnClick) != null && label in text(n) }
        until("“$label”") { draw(); find() != null }
        find()!!.config[SemanticsActions.OnClick].action!!.invoke()
    }

    /** Wait until [text] is on the screen. */
    fun sees(text: String) = until("“$text” in ${texts()}") { draw(); text in texts() }

    private fun draw() { if (draws) image() }
    private fun image(): Bitmap = roots().last().let { v -> Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888).also { v.draw(Canvas(it)) } }

    fun picture(name: String) {
        val dir = System.getenv("JESTER_PICTURES") ?: return
        val b = image()
        File(dir, "$name.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}

/** Let the app's main thread go on until something is true (5 s at most). */
internal fun until(what: String, done: () -> Boolean) {
    repeat(500) { shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(16)); if (done()) return; Thread.sleep(10) }
    throw AssertionError("$what never happened; log: ${ListenService.log.value.take(6)}")
}

/** Files where the detector's would be. A test that uses this puts its own ears in [ListenService.openEars]. */
internal fun pretendDetector(app: JesterApp) {
    val dir = File(app.noBackupFilesDir, "wake")
    val model = (dev.jester.agent.Spec.loadJson("wake.json")["models"] as Map<*, *>)["en"] as Map<*, *>
    for (f in listOf("libvosk.so") + (model["files"] as Map<*, *>).keys.map { "wake-model/$it" })
        File(dir, f).apply { parentFile!!.mkdirs(); writeText("x") }
}
