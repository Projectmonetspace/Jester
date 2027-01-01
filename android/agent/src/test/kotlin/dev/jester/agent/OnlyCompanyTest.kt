package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull

/** One provider for everything: spec/fixtures/only_company.json, the same cases as core/tests/test_one.py. */
class OnlyCompanyTest {
    private val addresses = mapOf("one" to "https://one.example/v1", "two" to "https://two.example/v1", "near" to "http://127.0.0.1:9/v1", "lan" to "http://192.168.1.9:9/v1")

    @TestFactory
    fun sharedCases(): List<DynamicTest> = Spec.loadJson("fixtures/only_company.json").list("cases").map { c0 ->
        val c = c0.asMap()!!
        DynamicTest.dynamicTest(c.str("name")) {
            val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to c.list("planner"), "stt" to c.list("stt")), "safety" to mapOf("only_company" to c.str("only")),
                "providers" to addresses.mapValues { mapOf("base_url" to it.value, "models" to listOf(mapOf("id" to "a", "vision" to false), mapOf("id" to "b", "vision" to true))) }))
            assertEquals(c.strings("left"), cfg.roles["planner"])
            assertEquals(c.strings("left_stt"), cfg.roles["stt"].orEmpty())
            assertEquals(c.strings("allowed").toSet(), addresses.keys.filter { cfg.allows(it) }.toSet())
            addresses.keys.filter { it !in c.strings("allowed") }.forEach { assertFailsWith<AuthError> { cfg.buildProvider(it) } }
        }
    }

    @Test
    fun speechNeedsThatProvidersKey() {
        val cfg = AgentConfig.load(mapOf("safety" to mapOf("only_company" to "anthropic")), keys = { "k" })
        assertNull(CloudSpeech(cfg).engine)
        assertEquals("gemini", CloudSpeech(AgentConfig.load(mapOf("safety" to mapOf("only_company" to "gemini")), keys = { "k" })).engine)
    }
}
