package dev.jester.agent

import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The same cases as core/tests/test_ollama.py. */
class OllamaTest {
    private val web = MockWebServer()
    private val asked = mutableListOf<Pair<String, Map<String, Any?>>>()
    private var limit = OllamaProvider.MOST.toLong()
    private var thinks = true
    private var here = true
    private var says: String? = null

    init {
        web.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val body = Json.parseOrNull(request.body.readUtf8()).asMap()!!
                synchronized(asked) { asked += request.path!! to body }
                if (request.path == "/v1/chat/completions")
                    return MockResponse().setBody("""{"model":"m","choices":[{"message":{"content":"old way"}}],"usage":{}}""")
                says?.let { return MockResponse().setBody(it) }
                if (!here) return MockResponse().setResponseCode(404).setBody("404 page not found")
                if (body["model"] == "missing") return MockResponse().setResponseCode(404).setBody("""{"error":"model 'missing' not found"}""")
                if (body["think"] == true && !thinks) return MockResponse().setResponseCode(400).setBody("""{"error":"\"m\" does not support thinking"}""")
                val n = body.list("messages").sumOf { (it.asMap()!!["content"] as String).trim().split(" ").size }
                val room = minOf(ctx(body), limit)
                if (n > room) return MockResponse().setResponseCode(400)
                    .setBody("""{"error":"request ($n tokens) exceeds the available context size ($room tokens), try increasing it"}""")
                val end = """"done":true,"prompt_eval_count":$n,"eval_count":2}"""
                return MockResponse().setBody(if (body["stream"] == true) "{\"message\":{\"content\":\"All \"},\"done\":false}\n{\"message\":{\"content\":\"read\"},\"done\":false}\n{$end\n"
                    else "{\"message\":{\"content\":\"All read\"},$end")
            }
        }
        web.start()
    }

    @AfterEach fun down() = web.shutdown()

    private fun ctx(b: Map<String, Any?>) = (b.map("options")["num_ctx"] as Number).toLong()
    private fun make() = OllamaProvider("ollama", web.url("/v1").toString())
    private fun ask(words: Int = 5, model: String = "m", extra: Map<String, Any?>? = null, json: Boolean = false) =
        ModelRequest(listOf(Message("system", "rules"), Message("user", "w ".repeat(words))), model, 100, jsonMode = json, extraBody = extra)

    @Test fun theLengthIsSaidAndGrowsWhenItMust() {
        val p = make()
        val r = p.complete(ask(json = true, extra = mapOf("think" to false)))
        assertEquals(listOf("All read", 6L, 2L), listOf(r.text, r.usage.tokensIn, r.usage.tokensOut))
        val (path, body) = asked[0]
        assertEquals("/api/chat", path)
        assertEquals(listOf(8192L, false, false, "json"), listOf(ctx(body), body["truncate"], body["think"], body["format"]))
        assertEquals("All read", p.complete(ask(20_000)).text)                       // refused once, then with room for it
        p.complete(ask())                                                             // the model isn't loaded again for a short one
        p.complete(ask(model = "other"))
        assertEquals(listOf(8192L, 8192L, 32768L, 32768L, 8192L), asked.map { ctx(it.second) })
    }

    @Test fun tooLongForTheModelIsSaidAndNeverCut() {
        limit = 4096
        assertTrue("too long for m" in assertFailsWith<BadRequest> { make().complete(ask(9000)) }.message!!)
        assertTrue(asked.size < 8 && asked.all { it.second["truncate"] == false })
    }

    @Test fun inPiecesAndPictures() {
        val p = make()
        val got = mutableListOf<String>()
        val r = p.stream(ask(20_000)) { got += it }
        assertEquals(listOf("All ", "read"), got)
        assertEquals("All read", r.text)
        p.complete(ModelRequest(listOf(Message("user", "look", listOf(ModelImage("eA==", "image/png")))), "m"))
        assertEquals(listOf("eA=="), asked.last().second.list("messages")[0].asMap()!!["images"])
    }

    @Test fun aModelThatCannotThinkIsAskedWithoutIt() {
        thinks = false
        assertEquals("All read", make().complete(ask(extra = mapOf("think" to true))).text)
        assertFalse("think" in asked.last().second)
    }

    @Test fun anotherServerAtThatAddressIsAskedTheUsualWay() {
        here = false
        val p = make()
        assertEquals(listOf("old way", "old way"), listOf(p.complete(ask(extra = mapOf("think" to false))).text, p.complete(ask()).text))
        assertEquals(listOf("/api/chat", "/v1/chat/completions", "/v1/chat/completions"), asked.map { it.first })
        assertEquals("none", asked[1].second["reasoning_effort"])
        here = true
        val q = make()
        assertFailsWith<BadRequest> { q.complete(ask(model = "missing")) }           // a model that isn't there is no other server
        assertTrue(q.native)
    }

    @Test fun aServerThatAnswersEveryAddressIsAskedTheUsualWay() {
        for (it in listOf("""{"choices":[{"message":{"content":"x"}}]}""", "data: {\"choices\": []}", "<html>Hello</html>")) {
            says = it
            val p = make()
            assertEquals("old way", p.complete(ask()).text)
            assertFalse(p.native)
        }
    }

    @Test fun onlyOllamaAndWithPatience() {
        val cfg = AgentConfig.load()
        val p = cfg.buildProvider("ollama")
        assertTrue(p is OllamaProvider && p.timeoutS == 300.0)
        assertEquals(mapOf<String, Any?>("think" to false), Router(cfg).extra(cfg.modelInfo("ollama", "qwen3-vl:8b")))
    }
}
