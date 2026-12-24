package dev.jester.agent

import org.junit.jupiter.api.Test
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.abs
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** The clicker and the planner asked at the same moment (port of core/tests/test_beside.py). */
class BesideTest {
    private fun pick(key: String, conf: Double = 0.9, worked: Double = 0.95): Map<String, Any?> = mapOf(
        "next_click" to mapOf("type" to "choice", "choice" to key, "confidence" to conf),
        "is_task_done" to mapOf("type" to "noul", "noul" to 0.05, "confidence" to 0.95),
        "did_last_action_work" to mapOf("type" to "noul", "noul" to worked, "confidence" to maxOf(worked, 1 - worked)))
    private val open = mapOf("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Open Mail")
    private val compose = mapOf("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Compose")
    private val done = mapOf("action" to "done", "summary" to "ok", "success" to true)

    /** Models with a time of their own: milliseconds to answer. */
    private class Line(script: List<Pair<Long, Any>>, picks: List<Pair<Long, Any>>) : Provider("openrouter") {
        val script = ArrayDeque(script); val picks = ArrayDeque(picks)
        val asked = mutableListOf<Pair<String, Double>>()
        val prompts = mutableListOf<String>()
        val finished = AtomicInteger()
        private val t0 = System.nanoTime()
        private fun note(what: String) = synchronized(asked) { asked += what to (System.nanoTime() - t0) / 1e9 }
        fun at(what: String) = synchronized(asked) { asked.filter { it.first == what }.map { it.second } }
        override val streams get() = true
        override fun doComplete(req: ModelRequest) = error("streams only")
        override fun stream(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse {
            note("planner")
            prompts += req.messages.joinToString("\n") { it.text }
            val (wait, say) = script.removeFirst()
            Thread.sleep(wait)
            val text = Json.write(say)
            onDelta(text)
            finished.incrementAndGet()
            return ModelResponse(text, id, req.model, TokenUsage(100, 10, 0.001))
        }
        override fun decide(model: String, state: Any, questions: Map<String, Any?>, timeoutS: Double): Decision {
            note("clicker")
            val (wait, say) = picks.removeFirst()
            Thread.sleep(wait)
            if (say is Exception) throw say
            return Decision(say.asMap()!!, id, model, TokenUsage(100, 0, 0.0001))
        }
    }

    private class Setup(val agent: Agent, val line: Line, val dev: SimDevice, val router: Router)

    private fun setup(script: List<Pair<Long, Any>>, picks: List<Pair<Long, Any>>, planner: Map<String, Any?> = emptyMap(),
                      model: String = "openrouter:deepseek/deepseek-v4.1-flash-1214"): Setup {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf(model), "chooser" to listOf("openrouter:liquid/d1.3"),
            "chooser_vision" to emptyList<String>()), "planner" to planner))
        val line = Line(script, picks)
        val dev = SimDevice("android", current = "home")
        val router = Router(cfg, providers = mapOf("openrouter" to line))
        return Setup(Agent(cfg, dev, ChooserTest.UI(), router, settleS = 0.0), line, dev, router)
    }

    @Test fun `both are asked at once and a sure tap wins`() {
        val s = setup(listOf(0L to open, 600L to compose, 0L to done), listOf(100L to pick("e1"), 100L to pick("other")))
        val r = s.agent.run("write a mail")
        assertTrue(r.success); assertEquals(1, r.chooserSteps); assertEquals("compose", s.dev.current)
        val p = s.line.at("planner")
        assertTrue(abs(s.line.at("clicker")[0] - p[1]) < 0.1, "${s.line.asked}")
        assertTrue(p[2] - p[1] < 0.45, "${s.line.asked}")          // nobody waited for the planner's own answer
        Thread.sleep(700)
        assertEquals(3, s.line.finished.get())                        // it was let finish, so what it cost is known
        assertEquals(0.0032, s.router.usage.costUsd, 1e-9)
    }

    @Test fun `where the clicker passes nothing was lost`() {
        val s = setup(listOf(0L to open, 400L to compose, 0L to done), listOf(300L to pick("other"), 300L to pick("other")))
        val r = s.agent.run("write a mail")
        assertTrue(r.success); assertEquals(0, r.chooserSteps); assertEquals("compose", s.dev.current)
        val p = s.line.at("planner")
        assertTrue(p[2] - p[1] < 0.6, "${s.line.asked}")             // one after the other: 0.3 + 0.4 + 0.3
    }

    @Test fun `a planner that begins first goes on`() {
        val s = setup(listOf(0L to open, 50L to compose, 0L to done), listOf(400L to pick("e2"), 400L to pick("other")))
        val r = s.agent.run("write a mail")
        assertTrue(r.success); assertEquals(0, r.chooserSteps); assertEquals("compose", s.dev.current)
    }

    @Test fun `a clicker that fails costs nothing`() {
        val s = setup(listOf(0L to open, 200L to compose, 0L to done), listOf(0L to ProviderError("down", "openrouter"), 0L to pick("other")))
        assertTrue(s.agent.run("write a mail").success); assertEquals("compose", s.dev.current)
    }

    @Test fun `when the screen says the last step failed the planner is asked again and told`() {
        val s = setup(listOf(0L to open, 600L to compose, 0L to done), listOf(100L to pick("e1", worked = 0.1), 0L to pick("other")))
        assertTrue(s.agent.run("write a mail").success)
        assertTrue("did not work" !in s.line.prompts[1] && "the screen suggests this did not work" in s.line.prompts[2])
    }

    @Test fun `one after the other when you say so or the planner is free`() {
        for ((planner, model) in listOf(mapOf<String, Any?>("side_by_side" to false) to "openrouter:deepseek/deepseek-v4.1-flash-1214",
            emptyMap<String, Any?>() to "openrouter:some/model:free")) {
            val s = setup(listOf(0L to open, 0L to done), listOf(200L to pick("e1"), 0L to pick("other")), planner, model)
            s.agent.run("write a mail")
            assertEquals(listOf("planner", "clicker", "clicker", "planner"), s.line.asked.map { it.first }.take(4))
        }
    }
}
