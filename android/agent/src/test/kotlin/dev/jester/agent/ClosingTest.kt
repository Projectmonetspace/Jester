package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** No more tabs or windows are closed than you asked for: the same cases as core/tests/test_closing.py. */
class ClosingTest {
    @TempDir lateinit var tmp: File
    private val fix = Spec.loadJson("fixtures/closing.json")
    private val screen = fix.map("screen").let { s ->
        Observation(s.str("platform"), (s["width"] as Number).toInt(), (s["height"] as Number).toInt(), app = s.str("app"),
            elements = s.list("elements").map { it.asMap()!! }.map { e ->
                Element((e["id"] as Number).toInt(), e.str("role"), e.list("bounds").map { (it as Number).toDouble() }, name = e.str("name"), clickable = true) })
    }

    @TestFactory fun `what a step closes`(): List<DynamicTest> = fix.list("what").map { it.asMap()!! }.map { c ->
        dynamicTest(c["action"].toString()) { assertEquals(c["is"], Closing.what(c["action"].asMap()!!, screen)) }
    }

    @TestFactory fun `how many you asked for`(): List<DynamicTest> = fix.list("asked").map { it.asMap()!! }.map { c ->
        dynamicTest(c.str("say").ifEmpty { "nothing" }) { assertEquals((c["n"] as Number).toInt(), Closing.asked(c.str("say"))) }
    }

    /** Chrome's list of tabs on a phone: each with its Close button. */
    private class Tabs(val tabs: MutableList<String>) : Device {
        override val platform = "android"
        override fun observe() = Observation("android", 400, 800, tabs.mapIndexed { i, t ->
            Element(i + 1, "image_button", listOf(300.0, i * 100.0, 48.0, 48.0), name = "Close $t tab", clickable = true) }, app = "Chrome", windowTitle = "Chrome")
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            tabs.removeAt(points.getValue("target").second.toInt() / 100)
            return ActionResult(true)
        }
    }

    private fun run(task: String, ok: Boolean = false, steps: Int = 3): Triple<List<String>, List<String>, FakeProvider> {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val script = List(steps) { mapOf("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Closing the tab") } +
            mapOf("action" to "done", "summary" to "Closed", "success" to true)
        val fake = FakeProvider("fake", script)
        val dev = Tabs(mutableListOf("LLMs", "Mail", "Docs", "News"))
        val ui = LoopTest.UI(ok = ok)
        Agent(cfg, dev, ui, Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, logDir = tmp).run(task)
        return Triple(dev.tabs, ui.approvals.map { it.first }, fake)
    }

    @Test fun `a model that goes on closing is stopped`() {
        val (left, asked, fake) = run("close the tab about LLMs")
        assertEquals(listOf("Mail", "Docs", "News"), left)
        assertTrue(asked.isEmpty())
        assertTrue("what is in front now is another one" in fake.requests[1].messages.last().text)
        assertTrue(fake.requests.any { "kept open" in it.messages.last().text })
        assertEquals(listOf("Docs", "News"), run("close two tabs").first)
        assertEquals(listOf("News"), run("close all tabs").first)
    }

    @Test fun `where your words do not say, you are asked`() {
        val (left, asked) = run("tidy up my browser")
        assertEquals(listOf("Mail", "Docs", "News"), left)
        assertEquals(listOf("Close another tab? Jester has closed one already."), asked)
        assertEquals(listOf("News"), run("tidy up my browser", ok = true).first)
    }
}
