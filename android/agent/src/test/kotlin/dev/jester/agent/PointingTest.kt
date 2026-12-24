package dev.jester.agent

import org.junit.jupiter.api.Test
import kotlin.math.roundToInt
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Any model that sees can be the pixel finder once a small test has shown how it writes a position (port of test_pointing.py). */
class PointingTest {
    private val deep = "deepseek/deepseek-v4.1-flash-1214"         // in the catalogue without a known way
    private val spots = Spec.loadJson("pointing.json").list("pictures").map { it.asMap()!! }

    private inner class Points(val way: (Int, Int, Double, Double) -> String) : Provider("openrouter") {
        val asked = mutableListOf<String>()
        override fun doComplete(req: ModelRequest): ModelResponse {
            val p = spots[asked.size % 3]
            asked += req.messages[0].text
            assertEquals(p.str("png"), req.messages[0].images[0].base64)
            return ModelResponse(way(p.num("w")!!.toInt(), p.num("h")!!.toInt(), p.num("x")!!, p.num("y")!!), id, req.model, TokenUsage(1000, 20, 0.0001))
        }
    }

    private fun run(way: (Int, Int, Double, Double) -> String): Pair<Pointing.Result, Points> {
        val cfg = AgentConfig.load(keys = { "k" })
        val p = Points(way)
        return Pointing.run(Router(cfg, providers = mapOf("openrouter" to p)), "openrouter:$deep") to p
    }

    @Test fun `how replies are read`() {
        val cases = Spec.loadJson("fixtures/pointing.json").list("cases").map { it.asMap()!! }
        assertTrue(cases.size >= 10)
        for (c in cases) assertEquals(c.str("coords"), Pointing.learn(c.strings("replies")), c.str("name"))
    }

    @Test fun `it learns the way it is asked in, or the model's own, or that it can't`() {
        val (a, one) = run { _, _, x, y -> """{"x": ${(x * 1000).roundToInt()}, "y": ${(y * 1000).roundToInt()}}""" }
        assertEquals("norm1000" to 3, a.coords to one.asked.size)
        val (b, two) = run { w, h, x, y -> """{"x": ${(x * w).roundToInt()}, "y": ${(y * h).roundToInt()}}""" }
        assertEquals("pixels_sent" to 6, b.coords to two.asked.size)
        assertTrue("pixels of this 540x1200 image" in two.asked[3])
        val (c, _) = run { _, _, _, _ -> """{"x": 500, "y": 500}""" }
        assertTrue(c.coords.isEmpty() && "0 of 3" in c.why)
        val (d, _) = run { _, _, _, _ -> throw ProviderError("no pictures please", "openrouter") }
        assertTrue(d.coords.isEmpty() && d.why.startsWith("It didn't answer"))
    }

    @Test fun `what was learnt lets it be chosen, and the catalogue is not overruled`() {
        val m = CatModel("openrouter", deep, "DeepSeek", "DeepSeek", "chat", vision = true)
        assertEquals(Slots.POINT_FIRST, Slots.accepts(AgentConfig.load(), "grounder", m))
        val taught = AgentConfig.load(modelCache = mapOf("openrouter:$deep" to mapOf("points" to "pixels_sent"), "openrouter:qwen/qwen4-35b-a3b" to mapOf("points" to "norm1")))
        assertEquals("", Slots.accepts(taught, "grounder", m))
        assertEquals("pixels_sent", taught.modelInfo("openrouter", deep).coords)
        assertEquals("norm1000", taught.modelInfo("openrouter", "qwen/qwen4-35b-a3b").coords)
    }
}
