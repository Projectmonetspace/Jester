package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Before another company gets your task, you are asked: spec/fixtures/other_company.json, the same cases as core/tests/test_other_company.py. */
class OtherCompanyTest {
    private fun model(id: String) = mapOf("id" to id, "vision" to true)

    @TestFactory
    fun sharedCases(): List<DynamicTest> = Spec.loadJson("fixtures/other_company.json").list("cases").flatMap { c0 ->
        val c = c0.asMap()!!
        listOf("complete", "stream").map { how -> DynamicTest.dynamicTest("${c.str("name")} ($how)") { check(c, how) } }
    }

    private fun check(c: Map<String, Any?>, how: String) {
        val companies = listOf("one", "two", "ollama")
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to c.list("chain")), "safety" to mapOf("other_company" to c.str("rule")),
            "providers" to companies.associateWith { mapOf("kind" to "fake", "models" to listOf(model("a"), model("b"))) }))
        val sent = mutableListOf<String>()
        val fails = c.strings("fails")
        val r = Router(cfg, providers = companies.associateWith { p -> FakeProvider(p, responder = { req ->
            val ref = "$p:${req.model}"
            synchronized(sent) { sent += ref }
            if (ref in fails) throw ProviderError("$p: server error (500)", p, 500)
            "fine"
        }) })
        val questions = mutableListOf<List<String>>()
        (c["answer"] as? Boolean)?.let { yes -> r.mayLeave = { a, b -> questions += listOf(a, b); yes } }
        val ok = try {
            if (how == "complete") r.complete("planner", listOf(Message("user", "hi")))
            else r.stream("planner", listOf(Message("user", "hi"))).also { it.toList() }
            true
        } catch (e: AllProvidersFailed) { assertTrue("another company" in e.message!!); false }
        assertEquals(c.strings("sent"), sent)
        assertEquals(c.list("questions").map { q -> q.asList()!!.map { it.toString() } }, questions)
        assertEquals(c["ok"], ok)
    }
}
