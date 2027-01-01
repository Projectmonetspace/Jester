package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Runs the shared /spec/fixtures cases, exactly like core/tests/test_conformance.py does for Python. */
class ConformanceTest {
    private fun cases(name: String): List<Map<String, Any?>> = Spec.loadJson("fixtures/$name.json").list("cases").map { it.asMap()!! }

    private fun approx(a: Any?, b: Any?): Boolean = when {
        a is Map<*, *> && b is Map<*, *> -> a.keys == b.keys && a.keys.all { approx(a[it], b[it]) }
        a is List<*> && b is List<*> -> a.size == b.size && a.indices.all { approx(a[it], b[it]) }
        a is Double || b is Double -> a is Number && b is Number && Math.abs(a.toDouble() - b.toDouble()) <= 1e-4
        a is Number && b is Number -> a.toLong() == b.toLong()
        else -> a == b
    }

    private fun size(v: Any?): Pair<Int, Int>? = v.asList()?.let { (it[0] as Number).toInt() to (it[1] as Number).toInt() }

    @TestFactory
    fun smartResize(): List<DynamicTest> = Spec.loadJson("fixtures/coords.json").list("smart_resize").map { c0 ->
        val c = c0.asMap()!!
        val inp = c.list("in").map { (it as Number).toInt() }
        dynamicTest("smart_resize $inp") {
            val (h, w) = Coords.smartResize(inp[0], inp[1])
            assertEquals(c.list("out").map { (it as Number).toInt() }, listOf(h, w))
        }
    }

    @TestFactory
    fun toFraction(): List<DynamicTest> = Spec.loadJson("fixtures/coords.json").list("to_fraction").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("to_fraction ${c["convention"]} ${c["values"]}") {
            val got = Coords.toFraction(c.list("values").map { (it as Number).toDouble() }, c.str("convention"), size(c["image_size"]))
            val exp = c.list("out").map { (it as Number).toDouble() }
            assertTrue(Math.abs(got.first - exp[0]) <= 1e-4 && Math.abs(got.second - exp[1]) <= 1e-4, "$got != $exp")
        }
    }

    @TestFactory
    fun pointReplies(): List<DynamicTest> = Spec.loadJson("fixtures/coords.json").list("point_replies").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest(c.str("text")) {
            val call = { Grounder.parsePoint(c.str("text"), c.str("convention"), size(c["image_size"]) ?: (1280 to 800)) }
            if ("error" in c) assertTrue(c.str("error") in assertFailsWith<ParseError> { call() }.message!!)
            else {
                val exp = c.list("out").map { (it as Number).toDouble() }; val got = call()!!
                assertTrue(Math.abs(got.first - exp[0]) <= 1e-4 && Math.abs(got.second - exp[1]) <= 1e-4, "$got != $exp")
            }
        }
    }

    @TestFactory
    fun parse(): List<DynamicTest> = cases("parse").map { c ->
        dynamicTest(c.str("name")) {
            val i = c.map("in")
            val call = { Parse.parseAction(i["text"] as String?, i.str("platform"), i.str("prompt_style"), i.str("convention"), size(i["image_size"])) }
            if ("error" in c) {
                val e = assertFailsWith<ParseError> { call() }
                assertTrue(c.str("error").lowercase() in (e.message ?: "").lowercase(), "'${c["error"]}' not in '${e.message}'")
            } else {
                val got = call()
                assertTrue(approx(got, c["out"]), "got $got\nwant ${c["out"]}")
                Spec.validate("action", got)
            }
        }
    }

    @TestFactory
    fun risk(): List<DynamicTest> = cases("risk").map { c ->
        dynamicTest(c.str("name")) {
            val o = c.map("obs")
            Spec.validate("observation", mapOf("platform" to o["platform"], "timestamp" to 0L,
                "screen" to mapOf("width" to o["width"], "height" to o["height"]), "elements" to o["elements"]))
            val obs = Observation(o.str("platform"), (o["width"] as Number).toInt(), (o["height"] as Number).toInt(),
                o.list("elements").map { Element.fromMap(it.asMap()!!) }, app = o.str("app"), windowTitle = o.str("window_title"))
            val d = RiskGate().apply { setTask(c["task"] as String?) }.evaluate(c.map("action"), obs, c["last"].asMap(),
                typedIn = c["typed_in"]?.let { obs.element((it as Number).toInt()) }, breaks = c.str("breaks", "enter"))
            assertEquals(c["decision"], d.decision, d.reason)
            if ("category" in c) assertEquals(c["category"], d.category)
            if (d.decision == "approve") assertTrue(d.prompt.endsWith("?"), d.prompt)
            if ("prompt" in c) assertEquals(c["prompt"], d.prompt)
        }
    }

    @TestFactory
    fun whatYourWordsAskFor(): List<DynamicTest> = cases("scope").map { c ->
        dynamicTest(c.str("task")) {
            val gate = RiskGate().apply { setTask(c.str("task")) }
            assertEquals(emptyList(), c.strings("not_in").filter { gate.inScope(it) })
            assertEquals(emptyList(), c.strings("in").filter { !gate.inScope(it) })
        }
    }

    @TestFactory
    fun fastpath(): List<DynamicTest> = cases("fastpath").map { c ->
        dynamicTest("${c["platform"]}:${c["command"]}") {
            val got = Fastpath.match(c.str("command"), c.str("platform"))
            if (c["first"] == null) { assertNull(got); return@dynamicTest }
            assertTrue(got != null)
            assertTrue(approx(got[0].filterKeys { it != "reason" }, c["first"]), "${got[0]} vs ${c["first"]}")
            assertEquals("done", got.last()["action"])
        }
    }

    /** The sums of direct.json. What else is done directly there (addresses, files) is for computers. */
    @TestFactory
    fun sums(): List<DynamicTest> = cases("direct").map { c ->
        dynamicTest(c.str("command")) {
            val got = Direct.sum(c.str("command"), c.str("opened"))
            if (c["kind"] !in listOf("sum", "calculator")) { assertNull(got); return@dynamicTest }
            assertEquals(listOf<Any?>(c["sum"], c["answer"], c["kind"] == "calculator"), got?.let { listOf<Any?>(it.sum, it.answer(), it.inApp) })
        }
    }

    @TestFactory
    fun pageKeys(): List<DynamicTest> = Spec.loadJson("fixtures/fastpath.json").list("page").map { it.asMap()!! }.map { c ->
        dynamicTest("${c["platform"]}:${c["command"]}") {
            val got = Fastpath.pageKeys(c.str("command"), c.str("platform"))
            assertEquals(c["keys"], got?.first()?.get("keys"))
            if (got != null) assertEquals("done", got.last()["action"])
        }
    }

    @TestFactory
    fun whileATaskRuns(): List<DynamicTest> = Spec.loadJson("fixtures/fastpath.json").list("busy").map { it.asMap()!! }.map { c ->
        dynamicTest("${c["platform"]}:${c["command"]}") { assertEquals(c["means"], Fastpath.whileBusy(c.str("command"), c.str("platform"))) }
    }

    @TestFactory
    fun webSearch(): List<DynamicTest> = cases("search").map { c ->
        dynamicTest(c.str("command")) {
            val got = Search.match(c.str("command"), c.str("opened"), Spec.loadJson("fixtures/search.json").strings("have"))
            assertEquals(c["query"]?.let { Search.Wanted(c.str("app"), it as String, c.str("inside")) }, got)
        }
    } + Spec.loadJson("fixtures/search.json").list("bars").map { b0 ->
        val b = b0.asMap()!!
        dynamicTest("${b["app"]}: ${b["bar"]}") {
            val bar = Element(4, "text_field", listOf(0.0, 0.0, 500.0, 20.0), name = b.str("bar"), editable = true)
            val w = Search.Wanted(b.str("requested"), "cats")
            val obs = Observation("desktop", 800, 600, listOf(bar), app = b.str("app"))
            assertEquals(b["ok"], Search.inFront(w, obs) && Search.look(w, obs) != null)
        }
    } + Spec.loadJson("fixtures/search.json").list("steps").map { it.asMap()!! }.map { c ->
        dynamicTest(c.str("why")) {
            val els = c.list("screen").map { it.asMap()!! }.mapIndexed { i, e ->
                fun yes(k: String) = e[k] == true
                Element((e["id"] as Number).toInt(), if (yes("editable")) "text_field" else "button", listOf(0.0, 50.0 * i, 300.0, 40.0), name = e.str("name"),
                    description = e.str("description"), value = e.str("value"), enabled = e["enabled"] != false, focused = yes("focused"),
                    editable = yes("editable"), clickable = yes("clickable"), password = yes("password"), nativeId = e.str("native_id"))
            }
            val got = Search.look(Search.Wanted("", "cats", c.str("inside")), Observation(c.str("platform").ifEmpty { "android" }, 800, 600, els, app = c.str("app")),
                c.strings("tapped"))
            val first = got?.first()?.let { it["action"] to (it["target"].asMap()!!["element"] as Number).toInt() }
            assertEquals(when { "type" in c -> "type" to (c["type"] as Number).toInt(); c["press"] != null -> "tap" to (c["press"] as Number).toInt(); else -> null }, first)
        }
    }

    private val clauses by lazy { Spec.loadJson("fixtures/clauses.json") }

    @TestFactory
    fun anAppMayOpenEarly(): List<DynamicTest> = clauses.list("early").map { it.asMap()!! }.map { c ->
        val have = clauses.strings("have")
        val dictated = c.strings("dictated")
        val suggested = if ("suggested" in c) c.strings("suggested") else dictated
        dynamicTest(dictated.last()) {
            val e = Clauses.Early(have)
            val got = dictated.indices.mapNotNull { e.feed(suggested[it], dictated[it], it * clauses.num("every_s")!!) }
            assertEquals(listOfNotNull(c["opens"]), got.map { have[it] })
            if (c["over"] != false && c["opens"] == null) {      // it gives the words a moment to be corrected, then stops listening
                for (more in listOf(0.3, 0.6)) assertEquals(null, e.feed(suggested.last(), dictated.last(), dictated.size * clauses.num("every_s")!! + more))
            }
            assertEquals(c["over"] ?: true, e.over)
            if ("ends" in c) assertEquals(c["ends"], e.end()?.let { have[it] })
        }
    }

    @Test
    fun namesThatSoundAlike() {
        for (c in clauses.list("alike")) {
            val (a, b, same) = c as List<*>
            assertEquals(same, Clauses.alike(a.toString().split(" "), b.toString().split(" ")), "$a $b")
        }
    }

    @TestFactory
    fun whatIsLeftOfTheSentence(): List<DynamicTest> = clauses.list("rest").map { it.asMap()!! }.map { c ->
        dynamicTest("${c["opened"]}: ${c["text"]}") {
            assertEquals(c["rest"]?.let { Clauses.Rest(it as String, c["changed"] == true) }, Clauses.rest(c.str("text"), c.str("opened"), clauses.strings("have")))
        }
    }
}
