package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Before every action: is what was chosen still there? The shared rules, and the loop (port of core/tests/test_again.py). */
class AgainTest {
    @TempDir lateinit var tmp: File

    private fun obs(d: Map<String, Any?>) = Observation("desktop", (d["width"] as Number).toInt(), (d["height"] as Number).toInt(),
        d.list("elements").map { Element.fromMap(it.asMap()!!) }, app = d.str("app"), windowTitle = d.str("window_title"))

    @TestFactory
    fun sharedCases(): List<DynamicTest> = Spec.loadJson("fixtures/again.json").list("cases").map { c0 ->
        val c = c0.asMap()!!
        DynamicTest.dynamicTest(c.str("name")) {
            val (act, why) = Again.find(c.map("action"), obs(c.map("old")), obs(c.map("new")), c["approved"] == true)
            if ("stop" in c) { assertEquals(null to c.str("stop"), act to why); assertTrue(Again.WHY.getValue(why).isNotEmpty()) }
            else assertEquals(Json.write(c["target"]), Json.write(act?.get("target") ?: emptyMap<String, Any?>()), why)
        }
    }

    private class Picture(val spots: List<Pair<Int, Int>>) : ScreenImage {
        override val width = 1080
        override val height = 2400
        override fun encode(maxEdge: Int, format: String, quality: Int) = EncodedImage("", "image/png", 1, 1)
        override fun dhash() = "00"
        override fun grey() = Grey(320, 711, IntArray(320 * 711) { i -> if (spots.any { (x, y) -> kotlin.math.abs(i % 320 - x) < 8 && kotlin.math.abs(i / 320 - y) < 8 }) 0 else 255 })
    }

    @Test fun aPlaceInAPicture() {
        val tap = mapOf("action" to "tap", "target" to mapOf("x" to 0.5, "y" to 0.5))
        fun on(vararg s: Pair<Int, Int>) = Observation("android", 1080, 2400, emptyList(), app = "Game", image = Picture(s.toList()))
        assertEquals("", Again.find(tap, on(160 to 355), on(160 to 355, 60 to 60)).second)
        assertEquals("picture", Again.find(tap, on(160 to 355), on(60 to 60)).second)
    }

    /** Two buttons change places at a moment the test chooses; remembers what the tap really hit. */
    private class Moves(val names: List<String>, val at: Int = 0, val gone: Boolean = false) : SimDevice("android", screens = mapOf(
        "home" to SimScreen("home", "App", two(names, false).toMutableList(), mapOf(1 to "end", 2 to "end")),
        "end" to SimScreen("end", "App", mutableListOf(button(1, "Finished", 0.0))))) {
        var looks = 0
        val hit = mutableListOf<String>()
        fun swap() { screens.getValue("home").elements = (if (gone) listOf(button(1, names[1], 100.0)) else two(names, true)).toMutableList() }
        override fun observe(): Observation = super.observe().also { if (++looks == at) swap() }
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            points["target"]?.let { p -> screen.elements.firstOrNull { p.second.toDouble() in it.bounds[1]..it.bounds[1] + it.bounds[3] }?.let { hit += it.name } }
            return super.perform(action, points)
        }
        companion object {
            fun button(id: Int, name: String, y: Double) = Element(id, "button", listOf(100.0, y, 160.0, 40.0), name = name, clickable = true)
            fun two(names: List<String>, swapped: Boolean) = listOf(button(1, names[0], if (swapped) 300.0 else 100.0), button(2, names[1], if (swapped) 100.0 else 300.0))
        }
    }

    private val tap = mapOf("action" to "tap", "target" to mapOf("element" to 1L))
    private val done = mapOf("action" to "done", "summary" to "ok", "success" to true)

    private fun run(dev: SimDevice, task: String, ui: NullInteraction = NullInteraction(), control: AgentControl = AgentControl(),
                    script: List<Any> = listOf(tap, done), limits: Map<String, Any?> = emptyMap()): Pair<TaskResult, FakeProvider> {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo")), "limits" to limits))
        val fake = FakeProvider("fake", script)
        val a = Agent(cfg, dev, ui, Router(cfg, providers = mapOf("fake" to fake)), control = control, settleS = 0.0, logDir = tmp)
        return a.run(task) to fake
    }

    private class Yes(val meanwhile: () -> Unit) : NullInteraction() {
        var asked = 0
        override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean { asked++; meanwhile(); return true }
    }

    @Test fun theLayoutMovesWhileTheModelThinks() {
        val dev = Moves(listOf("Open report", "Archive everything"), at = 1)
        run(dev, "show me the report")
        assertEquals(listOf("Open report"), dev.hit)
    }

    @Test fun itWentAwayWhileTheModelWasThinking() {
        val dev = Moves(listOf("Open report", "Archive everything"), at = 1, gone = true)
        val (_, fake) = run(dev, "show me the report")
        assertEquals(emptyList(), dev.hit)
        assertTrue("not done: it isn't there any more" in fake.requests[1].messages.last().text)
    }

    @Test fun theLayoutMovesWhileTheCardIsUp() {
        val dev = Moves(listOf("Delete draft", "Delete account"))
        val ui = Yes { dev.swap() }
        run(dev, "delete the draft", ui)
        assertEquals(1, ui.asked)
        assertEquals(listOf("Delete draft"), dev.hit)
    }

    @Test fun whatYouApprovedWentAway() {
        val dev = Moves(listOf("Delete draft", "Delete account"), gone = true)
        run(dev, "delete the draft", Yes { dev.swap() })
        assertEquals(emptyList(), dev.hit)
    }

    @Test fun youSpeakForAWhileAndTheLayoutMoves() {
        val control = AgentControl()
        val dev = Moves(listOf("Open report", "Archive everything"))
        control.hold(0.4)
        val t = kotlin.concurrent.thread { Thread.sleep(200); dev.swap() }
        run(dev, "show me the report", control = control)
        t.join()
        assertEquals(listOf("Open report"), dev.hit)
    }

    @Test fun aScreenThatNeverStandsStillEnds() {
        val dev = object : SimDevice("android") {
            var n = 0
            override fun observe(): Observation {
                screens.getValue("home").elements = mutableListOf(Moves.button(1, "Offer number ${++n}", 100.0))
                return super.observe()
            }
        }
        val (res, _) = run(dev, "take the offer", script = List(40) { tap }, limits = mapOf("max_steps" to 30L))
        assertEquals("limit", res.status)
        assertTrue(res.steps < 12 && dev.performed.isEmpty())
    }
}
