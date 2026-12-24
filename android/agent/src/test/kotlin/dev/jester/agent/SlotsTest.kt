package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The model shown is the model sent, and each provider keeps its own key. */
class SlotsTest {
    @AfterEach fun down() = Reasoning.reset()

    private fun cfg(user: Map<String, Any?> = emptyMap(), vararg keys: String) =
        AgentConfig.load(user, keys = { if (it in keys) "k" else null })

    @Test fun theModelShownIsTheModelSent() {
        val server = MockWebServer(); server.start()
        try {
            repeat(2) { server.enqueue(MockResponse().setBody("""{"model":"made/up-1","choices":[{"message":{"content":"ok"}}],
                "usage":{"prompt_tokens":1200,"completion_tokens":30,"cost":0.0004,"completion_tokens_details":{"reasoning_tokens":7}}}""")) }
            val c = cfg(mapOf("roles" to mapOf("planner" to listOf("gemini:@free-flash", "openrouter:made/up-1")),
                "providers" to mapOf("openrouter" to mapOf("base_url" to server.url("/v1").toString().trimEnd('/')))), "OPENROUTER_API_KEY")
            assertEquals("openrouter:made/up-1", Slots.now(c, "planner"))
            assertTrue("Planner: made/up-1" in Slots.line(c, "x"), Slots.line(c, "x"))
            val r = Router(c)
            r.complete("planner", listOf(Message("user", "hi")))
            assertEquals("made/up-1", Json.parse(server.takeRequest().body.readUtf8()).asMap()!!.str("model"))
            val line = Slots.ranLines(r.usage).single()
            assertTrue(line.startsWith("Planner: made/up-1 · 1 call · 1.2k tokens · $0.0004 · 7 thinking tokens · fallback, because "), line)
            assertTrue(line.endsWith(": no key"), line)
            r.stream("planner", listOf(Message("user", "hi")))
            assertTrue("2 calls" in Slots.ranLines(r.usage).single())
        } finally { server.shutdown() }
    }

    @Test fun namesComeFromTheList() {
        Reasoning.remember(listOf(mapOf("id" to "made/up-1", "name" to "Made: Up One")))
        val c = cfg(mapOf("roles" to mapOf("planner" to listOf("openrouter:made/up-1"))), "OPENROUTER_API_KEY")
        assertTrue("Planner: Up One · Voice: V" in Slots.line(c, "V"))
        assertEquals("Clicker: no key · Planner: no key · Voice: V", Slots.line(cfg(), "V"))
    }

    @Test fun removingAKeySaysWhatTakesOver() {
        val c = cfg(mapOf("profile" to "jester-0.5"), "OPENROUTER_API_KEY", "GEMINI_API_KEY")
        val lines = Slots.affected(c, "openrouter")
        assertEquals(3, lines.size)
        assertTrue(lines[0].startsWith("Clicker uses it") && lines[0].endsWith("The planner would pick instead."), lines[0])
        assertTrue(lines[1].startsWith("Planner uses it") && "Next in line: gemini" in lines[1], lines[1])
        assertEquals(emptyList(), Slots.affected(c, "groq"))
    }

    @Test fun nobodyAnswered() {
        val u = UsageTracker(); u.failed["chooser"] = mapOf("openrouter:a/b" to "openrouter: rate limited (429)")
        assertEquals(listOf("Clicker: didn't answer (a/b: busy (rate limit)), so the planner picked"), Slots.ranLines(u))
    }

    @Test fun keys() {
        assertEquals("openrouter", KeyCheck.guess("sk-or-v1-x")); assertEquals("anthropic", KeyCheck.guess("sk-ant-x"))
        assertNull(KeyCheck.guess("sk-x"))    // OpenAI, DeepSeek and others share this start
        val server = MockWebServer(); server.start()
        try {
            val base = server.url("/v2").toString().trimEnd('/')
            fun p(pid: String, kind: String) = mapOf(pid to mapOf("base_url" to base, "kind" to kind))
            val http = OkHttpClient()
            server.enqueue(MockResponse().setResponseCode(400)); server.enqueue(MockResponse().setResponseCode(403))
            assertTrue(KeyCheck.test("sarvam", "good", http, p("sarvam", "openai")).ok)
            server.takeRequest().let { assertEquals("/speech-to-text", it.path); assertEquals("good", it.getHeader("api-subscription-key")); assertEquals(0, it.bodySize) }
            assertFalse(KeyCheck.test("sarvam", "bad", http, p("sarvam", "openai")).ok); server.takeRequest()
            server.enqueue(MockResponse().setBody("{}"))
            assertTrue(KeyCheck.test("groq", "k1", http, p("groq", "openai")).ok)
            server.takeRequest().let { assertEquals("GET", it.method); assertEquals("Bearer k1", it.getHeader("Authorization")) }
        } finally { server.shutdown() }
    }
}
