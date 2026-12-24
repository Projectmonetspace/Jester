package dev.jester.agent

import org.junit.jupiter.api.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A model or a connection that says nothing: Jester must not wait for it for a minute (port of core/tests/test_silence.py). */
class SilenceTest {
    private class Line(val silent: Set<String> = emptySet(), val stops: Set<String> = emptySet(), val waitMs: Long = 0, id: String = "openrouter", val waits: Map<String, Long> = emptyMap()) : Provider(id) {
        val asked = mutableListOf<String>()
        val free = CountDownLatch(1)
        @Volatile var fresh = 0
        override val streams get() = true
        override fun newConnection() { fresh++ }
        override fun doComplete(req: ModelRequest) = error("streams only")
        override fun stream(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse {
            synchronized(asked) { asked += req.model }
            Thread.sleep(waits[req.model] ?: waitMs)
            if (req.model in silent) free.await(20, TimeUnit.SECONDS)
            onDelta("one ")
            if (req.model in stops) free.await(20, TimeUnit.SECONDS)
            onDelta("two")
            return ModelResponse("one two", id, req.model)
        }
    }

    private fun router(line: Line, vararg models: String, silence: Double = 0.3): Router {
        val over = mapOf("roles" to mapOf("planner" to models.map { "${line.id}:$it" }))
        return Router(AgentConfig.load(over), providers = mapOf(line.id to line)).also { it.silenceS = silence }
    }

    private fun ask(r: Router): Pair<String, String> {
        val s = r.stream("planner", listOf(Message("user", "hi")))
        val b = StringBuilder()
        for (d in s) b.append(d)
        return b.toString() to s.info.model
    }

    @Test fun `a silent model is left for the next one and asked last from then on`() {
        val line = Line(silent = setOf("a"))
        val r = router(line, "a", "b")
        val t0 = System.nanoTime()
        assertEquals("one two" to "b", ask(r))
        assertTrue((System.nanoTime() - t0) / 1e9 < 3 && line.fresh >= 1)
        assertEquals("b", ask(r).second)
        assertEquals(listOf("a", "b", "b"), line.asked)
        line.free.countDown()
    }

    @Test fun `where every reply is slow it waits longer`() {
        val line = Line(waitMs = 500)                  // as on a slow connection: no model begins within the limit
        val now = doubleArrayOf(0.0)
        val r = Router(AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("openrouter:a", "openrouter:b")))),
            providers = mapOf("openrouter" to line), clock = { now[0] }).also { it.silenceS = 0.2 }
        assertEquals("b", ask(r).second)
        now[0] = 200.0                                 // "a" may be asked first again
        assertEquals("a", ask(r).second)               // it has seen how long a reply takes here
        assertEquals(listOf("a", "b", "a"), line.asked)
    }

    @Test fun `the only model gets longer`() {
        assertEquals("a", ask(router(Line(waitMs = 500), "a")).second)
        val line = Line(silent = setOf("a"))
        assertTrue("no answer" in assertFailsWith<ProviderError> { ask(router(line, "a", silence = 0.1)) }.message!!)
        line.free.countDown()
    }

    @Test fun `a reply that stops in the middle ends`() {
        val line = Line(stops = setOf("a"))
        assertTrue("no answer" in assertFailsWith<ProviderError> { ask(router(line, "a", "b")) }.message!!)
        line.free.countDown()
    }

    @Test fun `your own computer may take its time`() {
        assertEquals("a", ask(router(Line(waitMs = 600, id = "ollama"), "a", "b", silence = 0.1)).second)
    }

    @Test fun `a model that is slow to begin gets company and the quicker one answers`() {
        val line = Line(silent = setOf("a"))
        val r = router(line, "a", "b", silence = 8.0).also { it.secondS = 0.2 }
        val t0 = System.nanoTime()
        assertEquals("one two" to "b", ask(r))
        assertTrue((System.nanoTime() - t0) / 1e9 in 0.2..1.5)
        assertEquals("b", ask(r).second)                       // "a" is asked last for a while
        assertEquals(listOf("a", "b", "b"), line.asked)
        line.free.countDown()
    }

    @Test fun `the first one still answers if it is quicker and then the second comes later`() {
        val line = Line(waits = mapOf("a" to 400, "b" to 1500))
        val r = router(line, "a", "b", silence = 8.0).also { it.secondS = 0.2 }
        assertEquals("a", ask(r).second)
        r.secondS = 0.25
        assertEquals("a", ask(r).second)                       // it didn't help the last time: 0.5 s now
        assertEquals(listOf("a", "b", "a"), line.asked)
    }

    @Test fun `no company for a model on your own computer and none when the setting is off`() {
        val line = Line(waitMs = 500, id = "ollama")
        assertEquals("a", ask(router(line, "a", "b", silence = 8.0).also { it.secondS = 0.1 }).second)
        assertEquals(listOf("a"), line.asked)
        assertNull(Router(AgentConfig.load(mapOf("planner" to mapOf("second_model" to false)))).secondS)
    }

    @Test fun `stop ends both`() {
        val line = Line(silent = setOf("a", "b"))
        val r = router(line, "a", "b", silence = 8.0).also { it.secondS = 0.1 }
        val t0 = System.nanoTime()
        assertFailsWith<Cancelled> { r.stream("planner", listOf(Message("user", "hi")), cancel = { System.nanoTime() - t0 > 400_000_000 }) }
        assertTrue((System.nanoTime() - t0) / 1e9 < 1.5)
        assertEquals(listOf("a", "b"), line.asked)
        line.free.countDown()
    }

    /** Two calls to one server: the one that lost is cut off, the other one goes on. */
    @Test fun `ending the slow call leaves the quick one of the same provider alone`() {
        val server = okhttp3.mockwebserver.MockWebServer()
        val hold = CountDownLatch(1)
        server.dispatcher = object : okhttp3.mockwebserver.Dispatcher() {
            override fun dispatch(request: okhttp3.mockwebserver.RecordedRequest): okhttp3.mockwebserver.MockResponse {
                if ("\"slow\"" in request.body.readUtf8()) hold.await(10, TimeUnit.SECONDS)
                val words = (1..20).joinToString("") { "data: {\"choices\":[{\"delta\":{\"content\":\"w$it \"}}]}\n\n" } + "data: [DONE]\n\n"
                return okhttp3.mockwebserver.MockResponse().setHeader("content-type", "text/event-stream").setBody(words).throttleBody(200, 30, TimeUnit.MILLISECONDS)
            }
        }
        server.start()
        try {
            val p = OpenAICompatProvider("openrouter", server.url("/").toString(), "k")
            val r = Router(AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("openrouter:slow", "openrouter:quick")))), providers = mapOf("openrouter" to p))
            r.secondS = 0.2
            val (text, model) = ask(r)
            assertEquals("quick", model)
            assertEquals((1..20).joinToString("") { "w$it " }, text)
        } finally { hold.countDown(); server.shutdown() }
    }

    @Test fun `the model list is read in the background and nobody waits for it`() {
        val go = CountDownLatch(1)
        Reasoning.reset()
        try {
            Reasoning.loader = { go.await(5, TimeUnit.SECONDS); listOf(mapOf("id" to "x/y", "reasoning" to mapOf("mandatory" to true))) }
            Reasoning.background = true
            val t0 = System.nanoTime()
            assertNull(Reasoning.modelMeta("x/y"))
            assertTrue((System.nanoTime() - t0) / 1e6 < 1000)
            go.countDown()
            val until = System.nanoTime() + 5_000_000_000
            while (Reasoning.modelMeta("x/y") == null && System.nanoTime() < until) Thread.sleep(10)
            assertEquals(true, Reasoning.modelMeta("x/y")!!["mandatory"])
        } finally { Reasoning.reset() }
    }
}
