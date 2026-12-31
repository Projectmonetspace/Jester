package dev.jester.agent

import java.io.File
import kotlin.io.path.createTempDirectory
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The shared cases (spec/fixtures/history.json), exactly like core/tests/test_history.py. */
class HistoryTest {
    private val dir = createTempDirectory("history").toFile()
    private val start = 1_760_000_000.0
    private val day = 86400.0

    @AfterTest fun clean() { dir.deleteRecursively() }

    @Test fun twoDevices() {
        for (case in Spec.loadJson("fixtures/history.json").list("cases").map { it.asMap()!! }) {
            val here = File(dir, case.str("name")).apply { mkdirs() }
            fun dev(n: String) = History(File(here, "$n.json"), case.map("keep").num(n)!!.toInt())
            fun wire(m: Map<String, Any?>) = Json.parse(Json.write(m)).asMap()!!
            for (s in case.list("steps").map { it.asMap()!! }) {
                val now = start + s.num("t")!! * day
                when (s.str("do")) {
                    "add" -> dev(s.str("on")).add(s["you"] as? String ?: "open my email", s["reply"] as? String ?: "Done.", now = now, id = s.str("id"))
                    "delete" -> dev(s.str("on")).delete(setOf(s.str("id")), now)
                    "clear" -> dev(s.str("on")).clear(now)
                    "sync" -> dev(s.str("to")).merge(wire(dev(s.str("from")).share(s["gone_only"] == true)), now)
                    else -> {
                        dev("a").prune(now); dev("b").prune(now)
                        var more = true
                        repeat(3) { if (more) more = dev("b").merge(wire(dev("a").share()), now) or dev("a").merge(wire(dev("b").share()), now) }
                        assertFalse(more, case.str("name"))                       // they agree and stop talking
                    }
                }
            }
            for (n in listOf("a", "b")) assertEquals(case.map("want").list(n), dev(n).find().map { it.id }, "${case.str("name")}: $n")
        }
    }

    @Test fun offLeavesNoFileAndTurningItOffForgets() {
        val f = File(dir, "h.json")
        assertFalse(History(f, 0).add("open my email", "Done."))
        History(f, 0).prune()
        assertFalse(f.exists())
        assertTrue(History(f, 30).add("find a dentist", "Dr. Rao."))
        History(f, 0).prune()
        assertFalse("dentist" in f.readText())
    }

    @Test fun whatTheComputerSendsIsChecked() {
        val h = History(File(dir, "h.json"), 30)
        val bad = listOf(null, 5, mapOf("id" to "../x", "at" to start, "you" to "a"), mapOf("id" to "b", "at" to "soon", "you" to "a"),
            mapOf("id" to "c", "at" to start, "you" to "my password is x"), mapOf("id" to "d", "at" to start),
            mapOf("id" to "e", "at" to start + 9 * day, "you" to "from the future", "reply" to "sk-ant-REDACTED", "where" to "x".repeat(99)))
        assertTrue(h.merge(mapOf("entries" to bad, "gone" to mapOf("../y" to 1, "z" to "x"), "cleared" to "x"), start))
        val e = h.entries.single()
        assertEquals(listOf<Any>("e", start, 40), listOf(e.id, e.at, e.where.length))
        assertFalse("sk-ant" in e.reply)
        assertFalse(h.merge(mapOf("entries" to "x", "gone" to 1, "cleared" to null), start))
    }

    @Test fun findAndExport() {
        val h = History(File(dir, "h.json"), 30)
        h.add("Find a dentist", "Dr. Rao, 9 am.", where = "Pixel 8")
        h.add("open Spotify", "It didn't start.", ok = false)
        assertEquals(listOf("Find a dentist"), h.find("RAO dentist").map { it.you })
        val t = h.text()
        assertTrue(t.indexOf("dentist") < t.indexOf("Spotify") && "Pixel 8" in t && "didn't finish" in t)
    }
}
