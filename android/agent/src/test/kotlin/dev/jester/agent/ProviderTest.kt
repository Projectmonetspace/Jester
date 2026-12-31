package dev.jester.agent

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import kotlin.concurrent.thread
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Wire formats, error mapping, fallback and cancellation against a local mock server. */
class ProviderTest {
    private lateinit var server: MockWebServer

    @BeforeEach fun up() { server = MockWebServer(); server.start() }
    @AfterEach fun down() { server.shutdown() }

    private val url get() = server.url("/v1").toString().trimEnd('/')
    private fun req(images: Boolean = false, json: Boolean = true) = ModelRequest(
        listOf(Message("system", "rules", cache = true), Message("user", "screen", if (images) listOf(ModelImage("AAAA")) else emptyList())),
        "m", jsonMode = json)
    private fun ok(body: String) = MockResponse().setResponseCode(200).setBody(body)

    @Test fun openAiBodyHeadersAndUsage() {
        server.enqueue(ok("""{"model":"m","provider":"Sail Research","choices":[{"message":{"content":"{\"action\":\"done\"}"}}],
            "usage":{"prompt_tokens":120,"completion_tokens":8,"cost":0.0001}}"""))
        val p = OpenAICompatProvider("openrouter", url, "sk-or-v1-abcdefghijklmnopqrstuvwxyz")
        val r = p.complete(req(images = true).let { ModelRequest(it.messages, it.model, jsonMode = true, routing = mapOf("order" to listOf("sail-research"))) })
        assertEquals("{\"action\":\"done\"}", r.text)
        assertEquals(120L, r.usage.tokensIn); assertEquals(0.0001, r.usage.costUsd); assertEquals("Sail Research", r.servedBy)
        val rec = server.takeRequest()
        assertEquals("/v1/chat/completions", rec.path)
        assertEquals("Bearer sk-or-v1-abcdefghijklmnopqrstuvwxyz", rec.getHeader("Authorization"))
        val body = Json.parse(rec.body.readUtf8()).asMap()!!
        assertEquals(mapOf("type" to "json_object"), body["response_format"])
        assertEquals(mapOf("include" to true), body["usage"])
        assertEquals(mapOf("order" to listOf("sail-research")), body["provider"])
        val user = body.list("messages")[1].asMap()!!.list("content")
        assertEquals("data:image/jpeg;base64,AAAA", user[1].asMap()!!.map("image_url")["url"])
    }

    @Test fun geminiPutsTheKeyInAHeaderAndSkipsThoughts() {
        server.enqueue(ok("""{"candidates":[{"content":{"parts":[{"text":"hmm","thought":true},{"text":"{}"}]}}],
            "usageMetadata":{"promptTokenCount":50,"candidatesTokenCount":3,"thoughtsTokenCount":7}}"""))
        val p = GeminiProvider("gemini", url, "AIzaSyTESTKEY0123456789012345678901234")
        val r = p.complete(req())
        assertEquals("{}", r.text); assertEquals(10L, r.usage.tokensOut)
        val rec = server.takeRequest()
        assertEquals("/v1/models/m:generateContent", rec.path)
        assertFalse("key=" in (rec.path ?: ""))
        assertEquals("AIzaSyTESTKEY0123456789012345678901234", rec.getHeader("x-goog-api-key"))
        val body = Json.parse(rec.body.readUtf8()).asMap()!!
        assertEquals("rules", body.map("systemInstruction").list("parts")[0].asMap()!!["text"])
        assertEquals("application/json", body.map("generationConfig")["responseMimeType"])
    }

    @Test fun statusCodesMapToErrorTypes() {
        val p = OpenAICompatProvider("groq", url, "k")
        server.enqueue(MockResponse().setResponseCode(429).setHeader("retry-after", "12").setBody("slow down"))
        assertEquals(12.0, assertFailsWith<RateLimited> { p.complete(req()) }.retryAfter)
        server.enqueue(MockResponse().setResponseCode(401))
        assertFailsWith<AuthError> { p.complete(req()) }
        server.enqueue(MockResponse().setResponseCode(422).setBody("no images"))
        assertFailsWith<BadRequest> { p.complete(req()) }
        server.enqueue(MockResponse().setResponseCode(503))
        assertFailsWith<ProviderError> { p.complete(req()) }
        server.enqueue(ok("not json"))
        assertTrue("unexpected response shape" in assertFailsWith<ProviderError> { p.complete(req()) }.message!!)
    }

    @Test fun streamingDeliversDeltasAndUsage() {
        val sse = listOf(
            """{"model":"m","choices":[{"delta":{"content":"{\"act"}}]}""",
            """{"choices":[{"delta":{"content":"ion\":\"done\"}"}}]}""",
            """{"choices":[],"usage":{"prompt_tokens":9,"completion_tokens":4}}""",
        ).joinToString("") { "data: $it\n\n" } + "data: [DONE]\n\n"
        server.enqueue(ok(sse).setHeader("content-type", "text/event-stream"))
        val deltas = mutableListOf<String>()
        val r = OpenAICompatProvider("openrouter", url, "k").stream(req()) { deltas += it }
        assertEquals(listOf("{\"act", "ion\":\"done\"}"), deltas)
        assertEquals("{\"action\":\"done\"}", r.text); assertEquals(4L, r.usage.tokensOut)
        assertTrue(r.ttftMs != null)
        assertEquals(true, Json.parse(server.takeRequest().body.readUtf8()).asMap()!!["stream"])
    }

    private fun cfg(planner: List<String>, keys: Map<String, String> = mapOf("OPENROUTER_API_KEY" to "k1", "GROQ_API_KEY" to "k2")) =
        AgentConfig.load(mapOf("roles" to mapOf("planner" to planner),
            "providers" to mapOf("openrouter" to mapOf("base_url" to url), "groq" to mapOf("base_url" to url))), keys = { keys[it] })

    @Test fun rateLimitFallsBackAndCoolsDown() {
        var now = 1000.0
        val c = cfg(listOf("openrouter:a", "groq:b"))
        val router = Router(c, clock = { now }).also { it.mayLeave = { _, _ -> true } }
        server.enqueue(MockResponse().setResponseCode(429).setHeader("retry-after", "20"))
        server.enqueue(ok("""{"choices":[{"message":{"content":"hi"}}]}"""))
        val r = router.complete("planner", listOf(Message("user", "x")))
        assertEquals("groq", r.response.provider)
        assertEquals(listOf("openrouter:a", "groq:b"), r.attempts.map { it.ref })
        assertEquals("groq:b", router.firstAvailable("planner")!!.ref)
        now += 21
        assertEquals("openrouter:a", router.firstAvailable("planner")!!.ref)
    }

    @Test fun missingKeyIsSkippedAndAllFailedNamesEveryAttempt() {
        val router = Router(cfg(listOf("openrouter:a", "groq:b"), keys = mapOf("GROQ_API_KEY" to "k2")))
        server.enqueue(MockResponse().setResponseCode(500).setBody("boom"))
        val e = assertFailsWith<AllProvidersFailed> { router.complete("planner", listOf(Message("user", "x"))) }
        assertTrue("openrouter:a: skipped: no key" in e.message!!, e.message)
        assertTrue("groq:b: groq: server error (500)" in e.message!!, e.message)
        assertEquals(1, server.requestCount)
    }

    @Test fun imagesAreStrippedForTextOnlyModels() {
        val router = Router(cfg(listOf("groq:llama-text-only")))
        server.enqueue(ok("""{"choices":[{"message":{"content":"ok"}}]}"""))
        val r = router.complete("planner", listOf(Message("user", "look", listOf(ModelImage("AAAA")))))
        assertFalse(r.sentImages)
        val content = Json.parse(server.takeRequest().body.readUtf8()).asMap()!!.list("messages")[0].asMap()!!["content"]
        assertTrue(content is String && "cannot see images" in content)
    }

    @Test fun stopCancelsAnInFlightCall() {
        val router = Router(cfg(listOf("openrouter:a")))
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
        var stop = false
        thread { Thread.sleep(200); stop = true }
        val t0 = System.nanoTime()
        assertFailsWith<Cancelled> { router.complete("planner", listOf(Message("user", "x")), cancel = { stop }) }
        assertTrue((System.nanoTime() - t0) / 1e9 < 3)
    }

    @Test fun keysNeverReachLogsOrErrors() {
        val key = "sk-or-v1-0123456789abcdefghijklmnop"
        Redact.remember(key)
        assertEquals("auth *** failed", Redact.apply("auth $key failed"))
        assertEquals("Authorization: Bearer ***", Redact.apply("Authorization: Bearer abcdefghijkl"))
        assertNull(AgentConfig.load(keys = { null }).keys("OPENROUTER_API_KEY"))
    }

    @Test fun freeFlashAliasResolvesToNewestFreeTierFlash() {
        val c = AgentConfig.load()
        val m = c.resolveModel("gemini", AgentConfig.FREE_FLASH)
        assertTrue(m.startsWith("gemini-") && m.endsWith("-flash") || m == "gemini-flash-latest", m)
        assertEquals(AgentConfig.FREE_FLASH, c.modelInfo("gemini", AgentConfig.FREE_FLASH).alias)
    }
}
