package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The same /spec/fixtures/picks.json cases as core/tests/test_picks.py, plus the network calls. */
class PicksTest {
    private val fix = Spec.loadJson("fixtures/picks.json")

    @TestFactory
    fun fixture(): List<DynamicTest> = fix.list("cases").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest(c.str("name")) {
            val drop = c.strings("drop").toSet()
            val models = fix.list("models").mapNotNull { it.asMap() }.filter { it.str("id") !in drop }
            val latency = c.map("latency").takeIf { c["latency"] != null }?.mapValues { (it.value as? Number)?.toDouble() }
            val got = Picks.suggest(models, latency = latency, today = fix.str("today"))
            val exp = c.list("expect").map { it.asMap()!! }
            assertEquals(exp.map { Triple(it.str("id"), it.strings("labels"), it.bool("free")) },
                got.map { Triple(it.id, it.labels.toList(), it.free) })
            got.zip(exp).forEach { (g, e) ->
                val ec = e.num("cost_task")
                if (ec == null) assertNull(g.costTask) else assertTrue(Math.abs(g.costTask!! - ec) <= 1e-8, "${g.id} ${g.costTask} vs $ec")
            }
            assertEquals(c.strings("candidates"), Picks.candidates(got, models = models))
            val hasCredits = c.bool("has_credits", true)
            val choice = Picks.defaultChoice(got, hasCredits)
            assertEquals(c.str("choice"), choice)
            val roles = c.map("roles").mapValues { (_, v) -> v.asList()!!.map { it.toString() } }
            assertEquals(roles, Picks.rolesFor(choice!!, hasCredits = hasCredits))
        }
    }

    @Test fun describeMatchesPython() {
        val s = Picks.Suggestion("m", "M", mutableListOf("recommended", "fastest"), 0.0044, false, null, 0.62)
        assertEquals("Recommended · Fastest: M (from $0.0044 per 20-step task, 0.6 s reply)", s.describe())
    }

    @Test fun networkCalls() {
        val server = MockWebServer()
        val seen = mutableListOf<String>()
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.path ?: ""
                return when {
                    path.endsWith("/models") -> MockResponse().setBody("""{"data":[{"id":"a/b"}]}""")
                    path.endsWith("/key") && request.getHeader("Authorization") == "Bearer good" ->
                        MockResponse().setBody("""{"data":{"label":"mine","is_free_tier":true}}""")
                    path.endsWith("/key") -> MockResponse().setResponseCode(401)
                    else -> {
                        val body = Json.parse(request.body.readUtf8()).asMap()!!
                        synchronized(seen) { seen += body.str("model") + "|" + (body.map("provider").strings("order").firstOrNull() ?: "") }
                        if (body.str("model") == "broken/model") MockResponse().setResponseCode(500)
                        else MockResponse().setBody("""{"choices":[{"message":{"content":"OK"}}]}""")
                    }
                }
            }
        }
        server.start()
        try {
            val base = server.url("/api/v1").toString().trimEnd('/')
            val client = OkHttpClient()
            assertEquals("a/b", Picks.fetchModels(client, base).single().str("id"))
            val good = Picks.keyInfo("good", client, base)
            assertTrue(good.ok); assertFalse(good.hasCredits); assertEquals("mine", good.label)
            val bad = Picks.keyInfo("bad", client, base)
            assertFalse(bad.ok); assertTrue("rejected" in bad.error)
            val t = Picks.measure("good", listOf("deepseek/deepseek-v4.1-flash-1214", "broken/model"), client, baseUrl = base)
            assertNull(t.getValue("broken/model").seconds); assertTrue(t.getValue("deepseek/deepseek-v4.1-flash-1214").seconds!! > 0)
            assertEquals(2, seen.size)                        // one request each, and none before measure() was called
            assertFailsWith<IllegalArgumentException> { Picks.measure("good", List(6) { "m/$it" }, client, baseUrl = base) }
            assertEquals(2, seen.size)
            assertTrue("deepseek/deepseek-v4.1-flash-1214|sail-research" in seen)
        } finally { server.shutdown() }
    }
}
