package dev.jester.app

import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import androidx.activity.compose.setContent
import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class HistoryScreenTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    private val app get() = RuntimeEnvironment.getApplication() as JesterApp
    private val file get() = File(app.filesDir, "history.json")
    private fun result(text: String, ok: Boolean = true) =
        dev.jester.agent.TaskResult("", if (ok) "done" else "failed", text, ok, 1, dev.jester.agent.UsageTracker())

    @Before fun clean() { app.prefs.onboarded = true; app.prefs.put("log.conversation_days", 0); file.delete() }

    @Test fun offAtFirstThenEncryptedAndOffAgainForgets() {
        Asked.keep("find a dentist", result("Dr. Rao"))
        assertFalse(file.exists())
        app.prefs.put("log.conversation_days", 30)
        Asked.keep("find a dentist", result("Dr. Rao"))
        assertEquals("Dr. Rao", Asked.history().entries.single().reply)
        assertFalse("dentist" in file.readText())
        app.prefs.put("log.conversation_days", 0)
        app.prefs.put("log.conversation_days", 30)
        assertEquals(0, Asked.history().entries.size)
    }

    /** One day passes: no new task, no restart, nobody looking (H3 of the 0.12.1 audit). */
    @Test fun itLeavesTheDiskWhenItsTimeHasCome() {
        app.prefs.put("log.conversation_days", 1)
        val now = System.currentTimeMillis() / 1000.0
        Asked.history().add("find a dentist", "Dr. Rao", now = now - 86400 + 2)
        Asked.expire()
        assertEquals(1, Asked.history().entries.size)
        Thread.sleep(2100)
        assertEquals(0, Asked.history().entries.size)
        val before = file.readText()
        shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofSeconds(5))
        repeat(100) { if (file.readText() == before) Thread.sleep(20) }
        assertFalse(file.readText() == before)
        assertEquals(null, Asked.history().due())
        app.prefs.put("log.conversation_days", 0)
    }

    @Test fun theScreenOpens() {
        app.prefs.put("log.conversation_days", 30)
        Asked.keep("Find a dentist in Pune that is open on Sunday", result("Dr. Rao, FC Road, Sunday 9 to 1."))
        Asked.keep("Open Spotify", result("Spotify didn't open.", ok = false))
        val c = Robolectric.buildActivity(MainActivity::class.java).create()
        val a = c.get()
        a.setContent { JesterTheme { HistoryScreen {} } }
        c.start().resume().visible()
        shadowOf(Looper.getMainLooper()).idle()
        val dir = System.getenv("JESTER_PICTURES") ?: return
        val v = a.window.decorView
        val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
        v.draw(Canvas(b))
        File(dir, "history.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}
