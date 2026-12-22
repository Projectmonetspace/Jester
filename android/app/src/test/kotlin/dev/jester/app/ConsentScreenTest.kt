package dev.jester.app

import dev.jester.agent.HearsWhere.Where
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** Sending every sentence to your key needs a yes to the plain question. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class ConsentScreenTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Test fun `the question before every sentence is sent`() {
        val app = RuntimeEnvironment.getApplication() as JesterApp
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        app.getSharedPreferences("jester_settings", 0).edit().clear().commit()
        val screen = Screen { HandsFreeEngine() }
        screen.picture("engine")
        screen.tap("OpenRouter for every sentence")
        screen.sees("Everything you say near the phone will be sent to OpenRouter")
        assertEquals("" to "", app.prefs.handsFreeEngine to app.prefs.cloudYes)   // not before you said yes
        screen.picture("consent")
        screen.tap("No")
        until("the question goes away") { "Yes, send it" !in screen.texts() }
        assertEquals("" to "", app.prefs.handsFreeEngine to app.prefs.cloudYes)
        assertEquals(Where.NOBODY, ListenService.hearsWhere(app).where)
        screen.tap("OpenRouter for every sentence")
        screen.tap("Yes, send it")
        assertEquals("cloud" to "openrouter", app.prefs.handsFreeEngine to app.prefs.cloudYes)
        assertEquals(Where.CLOUD, ListenService.hearsWhere(app).where)
        screen.close()
    }
}
