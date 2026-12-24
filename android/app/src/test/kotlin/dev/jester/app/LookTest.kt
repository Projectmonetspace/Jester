package dev.jester.app

import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import java.io.File
import java.time.Duration
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowChoreographer

/** The look: the states can be told apart without their colours. Set JESTER_PICTURES to a folder to look for yourself. */
@RunWith(RobolectricTestRunner::class)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class LookTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    private val app get() = org.robolectric.RuntimeEnvironment.getApplication() as JesterApp

    @Before fun frames() {
        ShadowChoreographer.setPaused(true)                 // frames are drawn when time passes, they don't make it pass
        ShadowChoreographer.setFrameDelay(Duration.ofMillis(16))
    }

    private fun shot(name: String, content: @Composable () -> Unit): Bitmap {
        val c = Robolectric.buildActivity(MainActivity::class.java).create()
        c.get().setContent { JesterTheme { content() } }
        c.start().resume().visible()
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(300))
        val v = c.get().window.decorView
        val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
        v.draw(Canvas(b))
        System.getenv("JESTER_PICTURES")?.let { dir -> File(dir, "look-$name.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) } }
        return b
    }

    @Test fun everyStateHasASignOfItsOwn() {
        val states = listOf("ready", "listening", "thinking", "acting", "pointing", "approval", "paused", "done", "error")
        val b = shot("orbs") { Row { states.forEach { Orb(it) } } }
        val side = 80                                    // 40 dp at xhdpi
        // Where the dark sign is on the orb, whatever its colour.
        val signs = states.indices.map { i -> BooleanArray(side * side) { k ->
            val x = k % side; val y = k / side
            (x - 40) * (x - 40) + (y - 40) * (y - 40) < 28 * 28 && Color(b.getPixel(i * side + x, y)).run { red + green + blue } < 0.9f
        } }
        for (i in states.indices) for (j in 0 until i) {
            val apart = signs[i].indices.count { signs[i][it] != signs[j][it] }
            assertTrue("${states[i]} looks like ${states[j]}: $apart", apart > 40)
        }
    }

    @Test fun wordsAreLightWithoutASurface() {
        val b = shot("bare") { androidx.compose.material3.Text("Jester") }
        val brightest = (0 until 120).maxOf { x -> (0 until 60).maxOf { y -> Color(b.getPixel(x, y)).run { if (alpha > 0.5f) red else 0f } } }
        assertTrue("black words on a dark sheet: $brightest", brightest > 0.8f)
    }

    @Test fun pills() {
        val steps = listOf(mapOf("text" to "Opened Settings", "status" to "done"), mapOf("text" to "Tapped Display", "status" to "failed"), mapOf("text" to "x"))
        shot("pills") {
            Column(Modifier.fillMaxSize().background(Color(0xFF8E9196)).padding(top = 16.dp), Arrangement.spacedBy(10.dp)) {
                HudPill(mapOf("state" to "ready", "text" to "Ready for your next task", "buttons" to listOf("hide")), null)
                HudPill(mapOf("state" to "listening", "text" to "Listening", "buttons" to listOf("stop")), null)
                HudPill(mapOf("state" to "acting", "text" to "Turning on dark mode", "steps" to steps, "buttons" to listOf("stop"), "warning" to "Cost \$0.031 of \$0.05 limit"), null)
                HudPill(mapOf("state" to "approval", "text" to ""), Pending.Approve("Send the email to Asha?", "send", System.currentTimeMillis() + 20_000))
                HudPill(mapOf("state" to "paused", "text" to "Paused: you touched the screen", "buttons" to listOf("stop", "resume")), null)
                HudPill(mapOf("state" to "done", "text" to "Done", "reply" to "Dark mode is on."), null)
                HudPill(mapOf("state" to "error", "text" to "No internet connection", "buttons" to listOf("hide")), null)
            }
        }
    }

    @Test fun screens() {
        app.prefs.onboarded = false
        shotApp("setup")
        app.prefs.onboarded = true
        shotApp("home")
        shot("models") { Surface { Column(Modifier.padding(20.dp)) { CommandBox { _, _ -> }; KeyAndModels(); Providers {} } } }
    }

    private fun shotApp(name: String) {
        val c = Robolectric.buildActivity(MainActivity::class.java).setup()
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(300))
        val v = c.get().window.decorView
        val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
        v.draw(Canvas(b))
        System.getenv("JESTER_PICTURES")?.let { dir -> File(dir, "look-$name.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) } }
    }
}
