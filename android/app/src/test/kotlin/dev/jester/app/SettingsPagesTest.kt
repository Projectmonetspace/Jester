package dev.jester.app

import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.View
import androidx.activity.compose.setContent
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.ViewRootForTest
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import dev.jester.agent.JesterSettings
import dev.jester.agent.SettingError
import dev.jester.agent.map
import dev.jester.agent.num
import dev.jester.agent.str
import java.io.File
import java.time.Duration
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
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

/** The settings pages of the phone, and that every value they keep reaches the agent. */
@RunWith(RobolectricTestRunner::class)
@Config(qualifiers = "w411dp-h2400dp-xhdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class SettingsPagesTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    private val app get() = org.robolectric.RuntimeEnvironment.getApplication() as JesterApp
    private val prefs get() = app.prefs
    private lateinit var view: View

    @Before fun frames() {
        ShadowChoreographer.setPaused(true)
        ShadowChoreographer.setFrameDelay(Duration.ofMillis(16))
    }

    private fun settle(ms: Long = 300) = shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(ms))

    private fun show(name: String, content: @Composable () -> Unit) {
        val c = Robolectric.buildActivity(MainActivity::class.java).create()
        c.get().setContent { JesterTheme { Surface { content() } } }
        c.start().resume().visible()
        settle()
        view = c.get().window.decorView
        val b = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        view.draw(Canvas(b))
        System.getenv("JESTER_PICTURES")?.let { dir -> File(dir, "set-$name.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) } }
    }

    private fun nodes(): List<SemanticsNode> {
        fun find(v: View): ViewRootForTest? = v as? ViewRootForTest ?: (v as? android.view.ViewGroup)?.let { g -> (0 until g.childCount).firstNotNullOfOrNull { find(g.getChildAt(it)) } }
        fun all(n: SemanticsNode): List<SemanticsNode> = listOf(n) + n.children.flatMap(::all)
        return all(find(view)!!.semanticsOwner.unmergedRootSemanticsNode)
    }

    private fun words() = nodes().flatMap { it.config.getOrNull(SemanticsProperties.Text).orEmpty().map { t -> t.text } }
    private fun tap(label: String) {
        val all = nodes()
        val at = all.first { n -> n.config.getOrNull(SemanticsProperties.Text).orEmpty().any { it.text == label } || label in n.config.getOrNull(SemanticsProperties.ContentDescription).orEmpty() }
        val n = generateSequence(at) { it.parent }.first { SemanticsActions.OnClick in it.config }
        n.config[SemanticsActions.OnClick].action!!.invoke()
        settle()
    }

    @Test fun everyPageOpensAndShowsItsSettings() {
        show("home") { SettingsScreen {} }
        val home = words()
        for (p in listOf("Models", "Providers", "Voice", "Behaviour", "Appearance", "Privacy", "Safety", "Advanced", "About Jester")) assertTrue(p, p in home)
        for (page in listOf("voice", "behaviour", "appearance", "privacy", "safety", "advanced", "models", "providers", "about")) {
            show(page) { SettingsScreen(start = page) {} }
            val w = words()
            for (s in JesterSettings.all.filter { it.str("page") == page && it["advanced"] != true }) assertTrue("$page: ${s.str("label")}", s.str("label") in w)
            if (page == "safety") for (r in JesterSettings.locked) assertTrue(r.str("label") in w)
        }
    }

    @Test fun aTapSavesAndResetPutsItBack() {
        show("b") { SettingsScreen(start = "behaviour") {} }
        tap("More: Steps per task")
        assertEquals(45, prefs.maxSteps)
        tap("Steps per task: back to the default")
        assertEquals(40, prefs.maxSteps)
        tap("Show me")
        assertTrue(prefs.showMode)
        show("s") { SettingsScreen(start = "safety") {} }
        tap("Buy")
        assertEquals(listOf("purchase"), prefs.value("safety.never"))
    }

    @Test fun whatYouSetReachesTheAgent() {
        prefs.put("limits.max_cost_usd", 0)
        prefs.put("limits.max_daily_usd", null)
        prefs.put("limits.max_minutes", 3)
        prefs.put("instructions.text", "Use Firefox")
        prefs.put("instructions.apps", "WhatsApp: answer in Hindi")
        prefs.put("safety.extra_risk_words.other", "Publish")
        prefs.put("safety.approval_timeout_s", 40)
        prefs.put("observation.max_elements", 80)
        prefs.put("prompts.planner", "- Be quick")
        val cfg = prefs.agentConfig(app.keys)
        assertEquals(0.0, JesterSettings.limit(cfg.limits, "max_cost_usd"))
        assertNull(JesterSettings.limit(cfg.limits, "max_daily_usd"))
        assertEquals(3.0, cfg.limits.num("max_minutes")!!, 0.0)
        assertEquals("Use Firefox", cfg.instructions.str("text"))
        assertEquals(mapOf("other" to listOf("Publish")), cfg.safety.map("extra_risk_words"))
        assertEquals(40.0, cfg.safety.num("approval_timeout_s")!!, 0.0)
        assertEquals(80.0, cfg.observation.num("max_elements")!!, 0.0)
        assertEquals("- Be quick", cfg.prompts.str("planner"))
        assertThrows(SettingError::class.java) { prefs.put("safety.approval_timeout_s", 5) }
        assertEquals(40.0, prefs.num("safety.approval_timeout_s"), 0.0)
    }

    @Test fun settingsFromBeforeStillMeanTheSame() {
        prefs.maxDailyUsd = 0f                                   // 0.7 and earlier: no daily limit
        prefs.maxSteps = 23
        prefs.speak = "never"
        prefs.sendImage = "always"
        assertNull(prefs.value("limits.max_daily_usd"))
        assertEquals(23L, prefs.value("limits.max_steps"))
        val cfg = prefs.agentConfig(app.keys)
        assertNull(JesterSettings.limit(cfg.limits, "max_daily_usd"))
        assertEquals(0.05, JesterSettings.limit(cfg.limits, "max_cost_usd")!!, 0.0)
        assertEquals("always", cfg.observation.str("send_image"))
        for (s in JesterSettings.all) JesterSettings.check(s.str("key"), prefs.value(s.str("key")))
    }

    @Test fun theListOfTasksKeepsAsManyAsYouSay() {
        repeat(30) { prefs.remember("task $it") }
        assertEquals(20, prefs.history.size)
        prefs.put("log.history", 3)
        assertEquals(listOf("task 29", "task 28", "task 27"), prefs.history)
        prefs.put("log.history", 0)
        prefs.remember("secret")
        assertTrue(prefs.history.isEmpty())
    }

    @Test fun thePillInOtherSizesAndStyles() = show("looks") {
        androidx.compose.foundation.layout.Column(verticalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(androidx.compose.ui.unit.Dp(8f))) {
            for (l in listOf(Look(), Look(orb = "ring"), Look(orb = "dot"), Look(solid = 0.85f), Look(size = 1.6f)))
                for (st in listOf("acting" to "Opening Settings", "error" to "No internet")) HudPill(mapOf("state" to st.first, "text" to st.second, "buttons" to listOf("stop")), null, l)
        }
    }
}
