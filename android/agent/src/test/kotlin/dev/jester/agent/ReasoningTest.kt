package dev.jester.agent

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The same cases as core/tests/test_reasoning.py. */
class ReasoningTest {
    private val deepseek = mapOf("mandatory" to false, "default_enabled" to true,
        "supported_efforts" to listOf("max", "high", "low", "none"), "default_effort" to "high")
    private val gemini = mapOf("mandatory" to true, "default_enabled" to true, "supported_efforts" to listOf("high", "medium", "low"))
    private val gemma = mapOf("mandatory" to false, "default_enabled" to false)
    private fun want(effort: String) = mapOf("effort" to effort, "exclude" to true)

    @BeforeEach fun up() = Reasoning.reset()
    @AfterEach fun down() = Reasoning.reset()

    @Test fun param() {
        assertEquals(mapOf("effort" to "none"), Reasoning.param(deepseek, "off"))
        assertEquals(mapOf("enabled" to false), Reasoning.param(deepseek - "supported_efforts", "off"))
        assertEquals(want("low"), Reasoning.param(deepseek, "low"))
        assertEquals(want("high"), Reasoning.param(deepseek, "high"))
        assertNull(Reasoning.param(deepseek, "default"))
        assertEquals(want("low"), Reasoning.param(gemini, "off"))
        assertNull(Reasoning.param(gemma, "off"))
        assertEquals(mapOf("enabled" to false), Reasoning.param(null, "off"))
        assertEquals(want("minimal"), Reasoning.param(mapOf("supported_efforts" to listOf("minimal", "high"), "default_enabled" to true), "low"))
        assertEquals(want("medium"), Reasoning.param(mapOf("mandatory" to true, "supported_efforts" to listOf("medium", "high")), "off"))
    }

    @Test fun routerTurnsReasoningOffForOpenRouterOnly() {
        var loads = 0
        Reasoning.loader = { loads++; listOf(mapOf("id" to "deepseek/x", "reasoning" to deepseek)) }
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("openrouter:deepseek/x", "fake:m"))))
        val r = Router(cfg, providers = mapOf("openrouter" to FakeProvider("openrouter"), "fake" to FakeProvider("fake")))
        assertEquals(mapOf("reasoning" to mapOf("effort" to "none")), r.extra(cfg.modelInfo("openrouter", "deepseek/x")))
        assertNull(r.extra(cfg.modelInfo("fake", "m")))
        r.extra(cfg.modelInfo("openrouter", "deepseek/x"))
        assertEquals(1, loads)
        val asIs = AgentConfig.load(mapOf("planner" to mapOf("reasoning_effort" to "default")))
        assertNull(Router(asIs).extra(asIs.modelInfo("openrouter", "deepseek/x")))
    }

    @Test fun aModelThatMustThinkHasRoomForIt() {
        Reasoning.loader = { listOf(mapOf("id" to "can/stop", "reasoning" to deepseek),
            mapOf("id" to "must/think", "reasoning" to mapOf("mandatory" to true, "supported_efforts" to listOf("high", "low")))) }
        val cfg = AgentConfig.load(emptyMap())
        val r = Router(cfg)
        assertEquals(200, r.room(cfg.modelInfo("openrouter", "can/stop"), 200, "planner"))
        assertEquals(2200, r.room(cfg.modelInfo("openrouter", "must/think"), 200, "planner"))
        assertEquals(16, r.room(cfg.modelInfo("openrouter", "must/think"), 16, "speed test"))
        assertEquals(200, r.room(cfg.modelInfo("fake", "m"), 200, "planner"))
    }

    @Test fun offlineDoesNotRetryEveryStep() {
        var loads = 0
        Reasoning.loader = { loads++; throw java.io.IOException("offline") }
        assertNull(Reasoning.modelMeta("a")); assertNull(Reasoning.modelMeta("a"))
        assertEquals(1, loads)
    }

    @Test fun aRefusedOffRetriesAtLowEffortNotAtFullThinking() {
        val server = MockWebServer(); server.start()
        try {
            val url = server.url("/v1").toString().trimEnd('/')
            val refused = MockResponse().setResponseCode(400).setBody("""{"error":"reasoning effort none is not supported"}""")
            server.enqueue(refused)
            server.enqueue(MockResponse().setBody("""{"choices":[{"message":{"content":"ok"}}]}"""))
            server.enqueue(refused)
            server.enqueue(MockResponse().setBody("data: {\"choices\":[{\"delta\":{\"content\":\"ok\"}}]}\n\ndata: [DONE]\n\n"))
            val p = OpenAICompatProvider("openrouter", url, "k")
            val req = ModelRequest(listOf(Message("user", "hi")), "deepseek/x", extraBody = mapOf("reasoning" to mapOf("effort" to "none")))
            assertEquals("ok", p.complete(req).text)
            val first = server.takeRequest().body.readUtf8()
            assertTrue("\"effort\":\"none\"" in first && "reasoning_effort" !in first)
            assertTrue("\"effort\":\"low\"" in server.takeRequest().body.readUtf8())
            val deltas = mutableListOf<String>()
            assertEquals("ok", p.stream(req) { deltas += it }.text)
            assertEquals(listOf("ok"), deltas)
            server.takeRequest()
            assertTrue("\"effort\":\"low\"" in server.takeRequest().body.readUtf8())
        } finally { server.shutdown() }
    }
}
