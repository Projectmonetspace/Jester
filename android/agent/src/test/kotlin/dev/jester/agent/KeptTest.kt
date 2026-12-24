package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Exact values kept for a whole task (spec/fixtures/kept.json), like core/tests/test_kept.py. */
class KeptTest {
    @TempDir lateinit var tmp: File
    private val fix = Spec.loadJson("fixtures/kept.json")
    private val no = "AC-7731-QX9"
    private val done = mapOf("actions" to listOf(mapOf("action" to "done", "summary" to "ok", "success" to true)))

    private fun strings(v: Any?) = v.asMap()!!.map { it.key to it.value.toString() }

    @TestFactory fun sharedCases(): List<DynamicTest> = fix.list("cases").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest(c.str("name")) { assertEquals(strings(c["kept"]), Kept.add(strings(c["have"]).toMap(), c["facts"], c.strings("said")).toList()) }
    }

    @Test fun howItIsShown() {
        val b = fix["block"].asMap()!!
        assertEquals(b.str("text"), Kept.block(strings(b["kept"]).toMap()))
        assertEquals("", Kept.block(emptyMap()))
    }

    @Test fun aReplyWithFacts() {
        val reply = Json.write(mapOf("thought" to "t", "facts" to mapOf("order" to no), "actions" to listOf(mapOf("action" to "back"))))
        assertEquals(mapOf("order" to no), Batches.parse(reply).facts)
        val p = BatchStreamParser()
        reply.forEach { p.feed(it.toString()) }
        assertEquals(mapOf("order" to no), p.head!!.facts)
        val one = Batches.parse(Json.write(mapOf("action" to "back", "facts" to mapOf("order" to no))))
        assertEquals(mapOf("order" to no), one.facts); assertEquals(listOf<Map<String, Any?>>(mapOf("action" to "back")), one.actions)
        assertNull(Batches.parse("""{"actions": [{"action": "back"}]}""").facts)
    }

    private fun el(id: Int, role: String, name: String, y: Double) = Element(id, role, listOf(100.0, y, 400.0, 90.0), name, clickable = role == "button")

    /** An order, then pages with only a Next button. */
    private fun long(n: Int = 14): SimDevice {
        val pages = (1..n).associate { "p$it" to SimScreen("p$it", "Shop", mutableListOf(el(1, "button", "Next", 100.0), el(2, "text", "Step $it of $n", 300.0)), onClick = mapOf(1 to "p${it + 1}")) }
        return SimDevice("android", pages + mapOf("p${n + 1}" to SimScreen("end", "Shop", mutableListOf(el(1, "text", "Finished", 100.0))),
            "home" to SimScreen("home", "Shop", mutableListOf(el(1, "button", "Return it", 100.0), el(2, "text", "Order $no", 300.0)), onClick = mapOf(1 to "p1"))))
    }

    private fun next(reason: String, vararg more: Pair<String, Any?>) = mapOf("thought" to reason) + more +
        mapOf("actions" to listOf(mapOf("action" to "tap", "target" to mapOf("element" to 1L), "reason" to reason)))

    private fun run(script: List<Map<String, Any?>>, kept: Map<String, String> = emptyMap(), onKept: ((Map<String, String>) -> Unit)? = null): FakeProvider {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val fake = FakeProvider("fake", script)
        Agent(cfg, long(), NullInteraction(), Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, kept = kept, onKept = onKept).run("return my last order")
        return fake
    }

    @Test fun stillThereWhenEverythingElseDroppedOut() {
        val got = mutableListOf<Map<String, String>>()
        val fake = run(listOf(next("The order is $no", "facts" to mapOf("order number" to no))) + (1..12).map { next("page $it") } + done) { got += it }
        val last = fake.requests.last().messages.last().text
        assertTrue("- order number: $no\n" in last)
        assertEquals(1, last.split(no).size - 1)
        assertEquals(listOf(mapOf("order number" to no)), got)
    }

    /** The step ends the batch while the reply is still being written. */
    @Test fun whatComesAfterTheActionsIsNotLost() {
        val whole = mapOf("thought" to "Tea costs 4.20", "plan" to "type it in the editor", "facts" to mapOf("order number" to no),
            "actions" to listOf(mapOf("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Next"), mapOf("action" to "look")))
        for (order in listOf(listOf("actions", "thought", "plan", "facts"), listOf("thought", "actions", "plan", "facts"))) {
            val fake = run(listOf(order.associateWith { whole[it] }, next("then"), done))
            for (later in 1..2) {
                val text = fake.requests[later].messages.last().text
                assertEquals(1, text.split("- Tea costs 4.20").size - 1, "$order")
                assertTrue("Plan:\ntype it in the editor" in text && "- order number: $no\n" in text, "$order")
            }
        }
    }

    @Test fun nothingKeptNothingSaid() {
        assertFalse("Exact values" in run(listOf(next("a"), done)) { error("nothing was kept") }.requests.last().messages.last().text)
    }

    @Test fun itSurvivesACrashAndASecondOne() {
        fun store(n: String) = TaskStore(File(tmp, n))
        store("t.json").apply { begin("return it", "act"); keep(mapOf("order number" to no)); checkpoint(1, "Tap Next") }
        val rec = store("t.json").recover()!!
        assertEquals(mapOf("order number" to no), Kept.restore(rec["kept"]))
        store("u.json").begin("return it", "act", rec.list("done").map { it.asMap()!! }, Kept.restore(rec["kept"]))
        assertEquals(mapOf("order number" to no), Kept.restore(store("u.json").recover()!!["kept"]))
        val text = run(listOf(done), Kept.restore(rec["kept"]) + mapOf("password" to "hunter2", "sum" to "5" + Kept.UNSURE)).requests[0].messages.last().text
        assertTrue("- order number: $no\n- sum: 5${Kept.UNSURE}\n" in text && "hunter2" !in text)
    }

    @Test fun theModelIsToldHow() {
        for (own in listOf(emptyMap(), mapOf("planner" to "Be quick."))) {
            val text = Prompts.systemPrompt(PromptContext("x", "android", Observation("android", 9, 9, emptyList()), ownPrompts = own))
            assertTrue("\"facts\": {" in text && "stay with you" in text)
        }
    }
}
