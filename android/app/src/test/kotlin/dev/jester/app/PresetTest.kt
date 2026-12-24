package dev.jester.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

/** "Jester 0.5.0 (fast)" is that version's models, with none of your own over them. */
@RunWith(RobolectricTestRunner::class)
class PresetTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Test fun itClearsYourOwnPlannerAndOtherProfilesDoNot() {
        val app = RuntimeEnvironment.getApplication() as JesterApp
        val prefs = app.prefs
        prefs.plannerChain = "openrouter:slow/planner"; prefs.grounderChain = "openrouter:slow/grounder"
        prefs.useProfile("fast-cheap")
        assertEquals("openrouter:slow/planner", prefs.plannerChain)
        prefs.useProfile("jester-0.5")
        assertTrue(prefs.asItWas)
        val roles = prefs.agentConfig(app.keys).roles
        assertEquals("openrouter:liquid/d1.3", roles["chooser"]!!.first())
        assertEquals(listOf("openrouter:deepseek/deepseek-v4.1-flash-1214", "openrouter:qwen/qwen4-35b-a3b", "gemini:@free-flash"), roles["planner"])
        prefs.plannerChain = "openrouter:my/own"
        assertFalse(prefs.asItWas)
        prefs.useProfile("instant")
        assertFalse(prefs.asItWas)
    }
}
