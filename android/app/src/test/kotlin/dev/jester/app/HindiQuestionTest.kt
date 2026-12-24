package dev.jester.app

import dev.jester.agent.Spec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/** Jester's own detector asks once whether you also speak Hindi, and first setup doesn't go on without an answer. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class HindiQuestionTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Test fun `it asks until you answer`() {
        val app = RuntimeEnvironment.getApplication() as JesterApp
        val saved = app.getSharedPreferences("jester_settings", 0)
        saved.edit().clear().putString("hands_free_engine", "phone").commit()
        pretendDetector(app)
        assertFalse(hindiOpen())                                    // the phone's own recogniser listens: nothing to ask
        saved.edit().putString("hands_free_engine", "jester").commit()
        assertTrue(hindiOpen())
        val screen = Screen { HandsFreeEngine(remind = true) }
        screen.sees("Do you also speak Hindi?")
        screen.sees("One more question before you go on.")
        assertTrue(screen.texts().any { it == "A download of 44 MB, once." } && screen.texts().any { "9 times in 10" in it })
        screen.picture("hindi")
        screen.tap("No, only English")
        until("the answer is kept") { !hindiOpen() && app.prefs.hindiAnswered && !app.prefs.hindi }
        until("the reminder goes") { screen.texts().none { "One more question" in it } }
        for (f in ((Spec.loadJson("wake.json")["models"] as Map<*, *>)["hi"] as Map<*, *>)["files"].let { (it as Map<*, *>).keys })
            File(app.noBackupFilesDir, "wake/wake-model-hindi/$f").apply { parentFile!!.mkdirs(); writeText("x") }
        assertTrue(app.wakeFiles.here(true))
        screen.tap("Yes, I also speak Hindi")
        until("Hindi is on") { app.prefs.hindi }
        assertEquals(null, WakeDownload.state.value.progress)       // its files were there: nothing is fetched
        screen.close()
    }
}
