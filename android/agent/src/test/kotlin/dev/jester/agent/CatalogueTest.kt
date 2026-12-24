package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The phone's model picker: spec/fixtures/catalogue.json, the same cases as core/tests/test_catalogue_shared.py, and choosing. */
class CatalogueTest {
    @AfterEach fun down() = Reasoning.reset()

    private val fix = Spec.loadJson("fixtures/catalogue.json")
    private val lists = fix.map("lists").mapValues { (_, v) -> v.asList()!!.map { it.asMap()!! } }
    private val orders = fix.map("orders").mapValues { (_, v) -> v.asList()!!.map { it.toString() } }
    private val models = Catalogue.build(lists, orders)

    @Test fun rows() = fix.list("models").map { it.asMap()!! }.let { want ->
        assertEquals(want.map { it.str("ref") }, models.map { it.ref })
        models.zip(want).forEach { (m, w) ->
            assertEquals(listOf(w["name"], w["maker"], w["kind"], w["free"], w["varies"], w["thinks"], w["quiet"], w["expires"], w["cost"], w["intelligence"], w["speed"]),
                listOf<Any?>(m.name, m.maker, m.kind, m.free, m.varies, m.thinks, m.canBeQuiet, m.expires, Catalogue.costText(m), Catalogue.intelligenceText(m), Catalogue.speedText(m)), m.ref)
            assertEquals(w.map("ranks").mapValues { (it.value as Number).toInt() }, m.ranks, m.ref)
            assertEquals(w.strings("badges"), Catalogue.badges(m), m.ref)
        }
    }

    @TestFactory fun views(): List<DynamicTest> = fix.list("views").map { it.asMap()!! }.map { c ->
        val v = c.map("view")
        dynamicTest(Json.write(v) + c["kinds"]) {
            val s = Catalogue.show(models, CatView(v.str("tab"), v.strings("chips").toSet(), v.str("query"), v.str("sort"), v.bool("reverse")),
                c.strings("kinds"), fix.strings("favourites").toSet(), fix.strings("recommended").toSet(), fix.num("now")!!.toLong())
            assertEquals(c.strings("ids"), s.models.map { it.id })
            assertEquals(c.map("counts").mapValues { (it.value as Number).toInt() }, s.counts)
            assertEquals(listOf(c.num("hidden")!!.toInt(), c.str("drop"), c.num("drop_gives")!!.toInt(), c.bool("note")), listOf(s.hidden, s.drop, s.dropGives, s.note.isNotEmpty()))
        }
    }

    @Test fun aChoiceGoesFirstAndKeepsYourFallbacks() = fix.list("chains").map { it.asMap()!! }.forEach {
        assertEquals(it.strings("want"), Slots.with(it.str("pick"), it.strings("old"), it.strings("preset"))) }

    @Test fun aChatModelGetsADecisionAsAPrompt() {
        val d = fix.map("decision")
        val m = Decisions.prompt(listOf("words", mapOf("type" to "image_url", "image_url" to mapOf("url" to "data:image/jpeg;base64,QUJD")), "more"), d.map("questions"))
        assertEquals(listOf(d.str("system"), d.str("user"), "QUJD", "image/jpeg"), listOf(m[0].text, m[1].text, m[1].images[0].base64, m[1].images[0].mime))
        d.list("replies").map { it.asMap()!! }.forEach { r ->
            val got = Decisions.read(r.str("text"), d.map("questions"))
            assertEquals(r.map("want").mapValues { (_, a) -> a.asMap()!!.mapValues { (_, x) -> if (x is Number) x.toDouble() else x } }, got, r.str("text"))
        }
    }

    private class Net(val lists: Map<String, List<Map<String, Any?>>>, val orders: Map<String, List<String>>) : Dispatcher() {
        val seen = CopyOnWriteArrayList<RecordedRequest>()
        @Volatile var down = false
        override fun dispatch(request: RecordedRequest): MockResponse {
            seen += request
            val u = request.requestUrl!!
            fun rows(x: List<Any?>) = MockResponse().setBody(Json.write(mapOf("data" to x)))
            if (request.method == "POST") {
                val body = Json.parse(request.body.readUtf8()).asMap()!!
                return if (u.encodedPath.endsWith("/decisions")) MockResponse().setBody("""{"model":"${body["model"]}","answers":{},"usage":{"cost":0.00001}}""")
                else MockResponse().setBody("""{"model":"${body["model"]}","choices":[{"message":{"content":"{\"pick\": {\"choice\": \"e2\", \"confidence\": 0.9}}"}}],"usage":{"prompt_tokens":50,"completion_tokens":20,"cost":0.00001}}""")
            }
            if (u.encodedPath == "/groq/models") return if (request.getHeader("Authorization") == "Bearer gsk") rows(listOf(mapOf("id" to "whisper-large-v9"), mapOf("id" to "fast-chat"), mapOf("id" to "guard-1")))
                else MockResponse().setResponseCode(401)
            if (u.encodedPath == "/api/tags") return MockResponse().setBody("""{"models":[{"model":"llama9:8b","details":{"parameter_size":"8B"},"capabilities":["vision"]}]}""")
            if (down) return MockResponse().setResponseCode(503)
            val kind = mapOf("decisions" to "decision", "transcription" to "stt")[u.queryParameter("output_modalities")]
            if (kind != null) return rows(lists.getValue(kind))
            val by = mapOf("throughput-high-to-low" to "speed", "latency-low-to-high" to "latency", "intelligence-high-to-low" to "intelligence", "most-popular" to "popularity")[u.queryParameter("sort")]
            return rows(if (by != null) orders.getValue(by).map { mapOf("id" to it) } else lists.getValue("chat"))
        }
    }

    private fun net(block: (Net, (Array<out String>) -> AgentConfig) -> Unit) {
        val server = MockWebServer()
        val net = Net(lists, orders)
        server.dispatcher = net
        server.start()
        try {
            fun url(p: String) = server.url(p).toString().trimEnd('/')
            block(net) { keys -> AgentConfig.load(mapOf("providers" to mapOf("openrouter" to mapOf("base_url" to url("/v1")), "groq" to mapOf("base_url" to url("/groq")), "ollama" to mapOf("base_url" to url("/v1")))),
                keys = { k -> if (k in keys) (if (k == "GROQ_API_KEY") "gsk" else "sk-or") else null }) }
        } finally { server.shutdown() }
    }

    @Test fun loadingOnlyEverGetsLists(@TempDir dir: File) = net { net, cfg ->
        val got = Catalogue.load(cfg(arrayOf("OPENROUTER_API_KEY", "GROQ_API_KEY")), OkHttpClient(), localServer = true, now = 5)
        assertEquals(models, got.models.filter { it.provider == "openrouter" })
        assertEquals(listOf("whisper-large-v9" to "stt", "fast-chat" to "chat"), got.models.filter { it.provider == "groq" }.map { it.id to it.kind })
        val mine = got["ollama:llama9:8b"]!!
        assertTrue(mine.local && mine.free && mine.vision && Catalogue.costText(mine) == "free, on your own server")
        assertEquals(setOf("GET"), net.seen.map { it.method }.toSet())
        assertTrue(net.seen.filter { it.path!!.startsWith("/v1") }.all { it.getHeader("Authorization") == null })      // public lists: the key isn't sent
        assertTrue(got.problems.isEmpty() && got.fetchedAt == 5L)

        val file = File(dir, "list.json")
        Catalogue.save(got, file)
        val back = Catalogue.read(file)
        assertEquals(got.models, back.models)
        assertEquals(5L, back.fetchedAt)
        net.down = true                                    // offline: what was there stays, and it is tried again next time
        val again = Catalogue.load(cfg(arrayOf("OPENROUTER_API_KEY")), OkHttpClient(), back, now = 9)
        assertEquals(models, again.models)
        assertEquals("error 503", again.problems["openrouter"])
        assertEquals(5L, again.fetchedAt)
        file.writeText("half a fi")
        assertTrue(Catalogue.read(file).models.isEmpty() && Catalogue.read(File(dir, "none")).stale())
    }

    @Test fun otherProvidersAreListedOnlyWithAKeyAndARefusedOneSaysSo() = net { net, cfg ->
        assertFalse(Catalogue.load(cfg(emptyArray()), OkHttpClient()).models.any { it.provider == "groq" })
        assertTrue(net.seen.none { "/groq" in it.path!! || "/api/tags" in it.path!! })
        val c = cfg(arrayOf("GROQ_API_KEY"))
        assertTrue(CatList(models).lacks(c) && CatList(models).lacks(cfg(emptyArray()), localServer = true))    // a key added since the list came
        assertFalse(CatList(models).lacks(cfg(arrayOf("OPENROUTER_API_KEY"))) || Catalogue.load(c, OkHttpClient()).lacks(c))
        val bad = AgentConfig(c.providers, c.roles, keys = { if (it == "GROQ_API_KEY") "wrong" else null })
        assertEquals("the key was refused", Catalogue.load(bad, OkHttpClient()).problems["groq"])
    }

    // ------------------------------------------------------------------ choosing

    private fun of(ref: String) = models.first { it.ref == "openrouter:$ref" }
    private fun withRoles(chains: Map<String, List<String>>, vararg refs: String): AgentConfig {
        val facts = refs.associate { "openrouter:$it" to Slots.facts(of(it)) }
        return AgentConfig.load(mapOf("roles" to Slots.roles(chains) { facts[it]?.get("vision") == true }), modelCache = facts, keys = { "k" })
    }

    @Test fun whatAJobTakes() {
        val cfg = AgentConfig.load(emptyMap())
        assertEquals("", Slots.accepts(cfg, "planner", of("qwen/q4")))
        assertEquals("", Slots.accepts(cfg, "clicker", of("qwen/q4")))
        assertEquals("", Slots.accepts(cfg, "clicker", of("liquid/d9")))
        assertTrue("not the planner" in Slots.accepts(cfg, "planner", of("liquid/d9")))
        assertTrue("another kind" in Slots.accepts(cfg, "planner", of("a/stt")))
        assertEquals("It can't see screenshots.", Slots.accepts(cfg, "grounder", of("deep/flash")))
        assertTrue("wrong place" in Slots.accepts(cfg, "grounder", of("mid/one")))
        val list = CatList(models)
        assertEquals(setOf("chat"), Slots.offers("planner", list).map { it.kind }.toSet())
        assertEquals(listOf("a/stt", "b/stt"), Slots.offers("stt", list).map { it.id })
    }

    @Test fun yourChoicesReachTheAgent() {
        val c = withRoles(mapOf("planner" to listOf("openrouter:mid/one"), "clicker" to listOf("openrouter:liquid/d9", "openrouter:liquid/d9-ultra"), "grounder" to emptyList()),
            "mid/one", "liquid/d9", "liquid/d9-ultra")
        assertEquals("openrouter:mid/one", Slots.now(c, "planner"))
        assertEquals(listOf("openrouter:liquid/d9", "openrouter:liquid/d9-ultra"), Slots.chain(c, "clicker"))
        assertEquals(listOf("openrouter" to "liquid/d9-ultra"), c.chain("chooser_vision"))      // only the one that can see gets screenshots
        assertEquals(AgentConfig.load(emptyMap()).roles["grounder"], c.roles["grounder"])
        val info = c.modelInfo("openrouter", "mid/one")
        assertTrue(info.vision && info.jsonMode && !info.decisions)
        assertEquals(0.4, info.priceIn!!, 1e-9)
        assertTrue(c.modelInfo("openrouter", "liquid/d9").decisions)
        assertTrue(AgentConfig.load(emptyMap()).modelInfo("openrouter", "liquid/d1.3").decisions)          // also without the lists
    }

    @Test fun theClickerCanBeOff() {
        val c = withRoles(mapOf("clicker" to listOf(Slots.OFF)))
        assertEquals(emptyList(), c.chain("chooser"))
        assertNull(Slots.now(c, "clicker"))
        assertTrue(Slots.line(c, "V").startsWith("Clicker: the planner · "))
        assertNull(Router(c).firstAvailable("chooser"))
    }

    @Test fun aChatModelCanBeTheClicker() = net { net, cfg0 ->
        val base = cfg0(arrayOf("OPENROUTER_API_KEY"))
        val c = AgentConfig(base.providers, base.roles + ("chooser" to listOf("openrouter:qwen/q4")), modelCache = mapOf("openrouter:qwen/q4" to Slots.facts(of("qwen/q4"))), keys = base.keys)
        val r = Router(c)
        val d = r.decide("chooser", "Task: send", fix.map("decision").map("questions")).decision
        assertEquals("e2" to 0.9, d.choice("pick"))
        assertTrue(net.seen.single().path!!.endsWith("/chat/completions"))
        assertEquals("openrouter:qwen/q4", r.usage.ran.values.single().let { "${it.provider}:${it.model}" })
    }

    @Test fun aTestIsOneTinyRequestAndCountsAsSpending() = net { net, cfg0 ->
        val base = cfg0(arrayOf("OPENROUTER_API_KEY"))
        val r = Router(base)
        assertNotNull(Slots.test(r, "openrouter:qwen/q4"))
        assertNotNull(Slots.test(r, "openrouter:liquid/d1.3"))
        assertEquals(listOf("/v1/chat/completions", "/v1/decisions"), net.seen.map { it.path })
        assertEquals(0.00002, r.usage.costUsd, 1e-9)
        assertNull(Slots.test(Router(cfg0(emptyArray())), "openrouter:qwen/q4"))                   // no key, no request
        assertEquals(2, net.seen.size)
        assertEquals(0.0, Slots.testCost(of("qwen/q4:free")))
        assertNull(Slots.testCost(of("openrouter/auto")))
        assertEquals(60 * 6e-8 + 16 * 2e-7, Slots.testCost(of("qwen/q4"))!!, 1e-12)
    }

    @Test fun setupKeepsAModelYouChose() {
        val live = models.map { it.id }.toSet()
        assertTrue(Slots.keep(listOf("openrouter:mid/one"), live, true))             // not one of the suggestions, but yours
        assertTrue(Slots.keep(listOf("groq:fast-chat"), live, true))
        assertFalse(Slots.keep(listOf("openrouter:gone/away"), live, true))
        assertFalse(Slots.keep(listOf("openrouter:mid/one"), live, false))           // it can't run without credits
        assertTrue(Slots.keep(listOf("openrouter:qwen/q4:free"), live, false))
        assertFalse(Slots.keep(emptyList(), live, true) || Slots.keep(listOf("gemini:@free-flash"), live, true))
    }

    @Test fun yourSpeechModelIsAskedFirstAndOnlyItsProviderHearsYou() {
        val server = MockWebServer()
        val seen = CopyOnWriteArrayList<Pair<String, String>>()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val m = Json.parse(request.body.readUtf8()).asMap()!!.str("model")
                seen += request.path!! to m
                return if (m == "b/stt") MockResponse().setResponseCode(503) else if ("transcriptions" in request.path!!) MockResponse().setBody("""{"text":"open notes","usage":{"cost":0.00001}}""")
                else MockResponse().setBody("""{"model":"$m","choices":[{"message":{"content":"open maps"}}]}""")
            }
        }
        server.start()
        try {
            fun speech(vararg refs: String) = CloudSpeech(AgentConfig.load(mapOf("roles" to mapOf("stt" to refs.toList()), "providers" to mapOf("openrouter" to mapOf("base_url" to server.url("/v1").toString().trimEnd('/')))),
                modelCache = listOf("a/stt", "b/stt").associate { "openrouter:$it" to Slots.facts(of(it)) }, keys = { if (it == "OPENROUTER_API_KEY" || it == "GEMINI_API_KEY") "k" else null }))
            val s = speech("openrouter:b/stt", "openrouter:a/stt", "gemini:@free-flash")
            assertEquals("openrouter:b/stt", s.model)
            assertEquals("open notes", s.transcribe(ByteArray(32000)))
            assertEquals(listOf("/v1/audio/transcriptions" to "b/stt", "/v1/audio/transcriptions" to "a/stt"), seen)
            assertEquals("open maps", speech("openrouter:" + CloudSpeech.OPENROUTER[1]).transcribe(ByteArray(32000)))
            assertEquals("gemini", speech("gemini:@free-flash", "openrouter:a/stt").engine)
            assertEquals("openrouter:" + CloudSpeech.OPENROUTER[0], speech().model)
        } finally { server.shutdown() }
    }
}
