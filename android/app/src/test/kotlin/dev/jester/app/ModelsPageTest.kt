package dev.jester.app

import dev.jester.agent.CatList
import dev.jester.agent.CatModel
import dev.jester.agent.Slots
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** The model picker on the phone: what you tap is what the next task uses. */
@RunWith(RobolectricTestRunner::class)
@Config(qualifiers = "w411dp-h1500dp-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class ModelsPageTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    private val app get() = RuntimeEnvironment.getApplication() as JesterApp
    private fun m(id: String, name: String, vision: Boolean = true, kind: String = "chat", iq: Double? = 40.0) = CatModel("openrouter", id, name, "Maker", kind,
        "What $name is good at.", priceIn = 1e-7, priceOut = if (kind == "chat") 5e-7 else 0.0, vision = vision, json = true, intelligence = iq, ranks = mapOf("speed" to 3))
    private val list get() = CatList(listOf(m("a/big", "Big One"), m("a/blind", "Blind One", vision = false), m("a/small", "Small One", iq = 20.0),
        m("a/pick", "Picker", kind = "decision", iq = null), m("a/ears", "Ears", kind = "stt", iq = null)), System.currentTimeMillis())   // fresh: nothing is fetched

    @Test fun whatYouTapIsWhatTheNextTaskUses() {
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        ModelLists.list.value = list
        val s = Screen(draws = true) { ModelList("planner") {} }
        s.sees("Big One")
        assertFalse("Picker" in s.texts() || "Ears" in s.texts())
        s.tap("1 hidden: can't see the screen. Show all")
        s.sees("Blind One")
        s.tap("Big One")
        s.sees("What Big One is good at.")
        s.picture("models-planner")
        s.tap("Use as planner")
        s.sees("✓ Planner")
        assertEquals("openrouter:a/big", app.prefs.chainOf("planner").first())
        s.tap("Small One")
        s.tap("Add as fallback")
        until("the fallback") { app.prefs.chainOf("planner").last() == "openrouter:a/small" }
        val cfg = app.prefs.agentConfig(app.keys)
        assertEquals("openrouter:a/big", cfg.roles["planner"]!!.first())
        assertTrue(cfg.modelInfo("openrouter", "a/big").vision)            // known without the list
        s.tap("Order")
        s.sees("5. Small One")
        s.tap("Use the preset's")
        until("the preset") { app.prefs.chainOf("planner").isEmpty() }
    }

    @Test fun everyJobHasItsList() {
        ModelLists.list.value = list
        for ((slot, name) in listOf("clicker" to "Picker", "grounder" to "Big One", "stt" to "Ears")) Screen(draws = true) { ModelList(slot) {} }.also { it.sees(name); it.picture("models-$slot"); it.close() }
        Screen(draws = true) { ModelsSettings {} }.also { s -> Slots.TITLES.values.forEach { s.sees(it) }; s.picture("models") }
    }

    @Test fun aPresetSetsEveryJobButTheVoice() {
        val prefs = app.prefs
        prefs.choose("clicker", listOf(Slots.OFF), list)
        assertEquals(emptyList<String>(), prefs.agentConfig(app.keys).roles["chooser"])
        prefs.choose("clicker", listOf("openrouter:a/pick"), list)
        prefs.choose("stt", listOf("openrouter:a/ears"), list)
        assertTrue(prefs.agentConfig(app.keys).modelInfo("openrouter", "a/pick").decisions)
        prefs.usePreset("fast-cheap")
        assertEquals(listOf(emptyList(), listOf("openrouter:a/ears")), listOf("clicker", "stt").map { prefs.chainOf(it) })
        prefs.usePreset("jester-0.5")
        assertTrue(prefs.asItWas && prefs.chainOf("stt").isEmpty())
    }
}
