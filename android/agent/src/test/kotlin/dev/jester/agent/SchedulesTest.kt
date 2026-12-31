package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import java.io.File
import java.nio.file.Files
import java.time.Duration
import java.time.LocalDateTime
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The shared schedule cases (spec/fixtures/schedule.json), exactly like core/tests/test_schedule.py. */
class SchedulesTest {
    private val cases = Spec.loadJson("fixtures/schedule.json")
    private val start = LocalDateTime.parse(cases.str("now"))
    private var now = start
    private val file: File = Files.createTempDirectory("schedules").toFile().resolve("schedules.json")
    private fun store() = Schedules(file) { now }
    private fun texts(due: List<Schedules.Due>) = due.map { it.item.str("text") }

    @TestFactory
    fun parse(): List<DynamicTest> = cases.list("parse").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("parse ${c.str("say")}") {
            val got = Schedules.parse(c.str("say"), start)
            val intent = if ("intent" in c) c["intent"] else "add"
            if (intent == null) { assertNull(got); return@dynamicTest }
            assertNotNull(got)
            assertEquals(intent, got.intent)
            if (intent == "cancel") assertEquals(c.str("text"), got.text)
            if (intent != "add") return@dynamicTest
            assertEquals(c.str("kind", "task") to c.str("text"), got.kind to got.text)
            if ("when" in c) {
                assertEquals(c.map("when"), got.whenAt)
                assertEquals(c.str("describe"), Schedules.describe(got.whenAt, start))
            } else if ("next" in c) {
                assertEquals(c.str("next"), Schedules.iso(Schedules.nextRun(got.whenAt, start)!!))
                assertEquals(c.str("describe"), Schedules.describe(got.whenAt, start))
            } else assertEquals(c.str("type") to c.str("folder"), got.whenAt.str("type") to got.whenAt.str("folder"))
        }
    }

    @Test
    fun runsOnceAndSurvivesARestart() {
        val s = store()
        assertTrue("today at 6:00 pm" in s.handle("remind me at 6 pm to call Mum")!!)
        s.handle("every day at 9 check my email")
        assertEquals(LocalDateTime.parse("2026-12-22T18:00:00"), s.nextAlarm())
        assertEquals(emptyList(), s.due())
        now = now.plusHours(4)
        assertEquals(listOf("call Mum"), texts(s.due()))
        assertEquals(emptyList(), s.due())
        assertEquals(listOf("check my email"), store().items.map { it.str("text") })
    }

    @Test
    fun whatThePhoneNotices() {
        val s = store()
        assertEquals("I can't notice that here.", s.handle("when I get home, turn on the wifi"))
        assertEquals("No such place", s.handle("when I get home, turn on the wifi") { "No such place" })
        assertTrue("the next time you get home" in s.handle("remind me to call Mum when I get home") { it }!!)
        s.handle("every time I get home, turn on the wifi") { it }
        s.handle("when I get a notification from Swiggy, open Swiggy") { it + ("package" to "in.swiggy") }
        assertNull(s.nextAlarm())
        assertEquals(emptyList(), s.happened("place") { it.str("on") == "leave" })
        val due = s.happened("place") { it.str("place") == "home" }
        assertEquals(listOf("call Mum", "turn on the wifi"), texts(due))
        assertEquals(listOf("turn on the wifi", "open Swiggy"), store().items.map { it.str("text") })     // the reminder was for once
        s.finished(due[1].item.str("id"), true)
        assertEquals(emptyList(), s.happened("place") { true })                                           // the edge of the place
        now = now.plusMinutes(3)
        assertEquals(listOf("turn on the wifi"), texts(s.happened("place") { true }))
        val once = s.happened("notice") { it.str("package") == "in.swiggy" }.single().item.str("id")
        assertTrue("try again" in s.finished(once, false, "no connection"))
        now = now.plusMinutes(6)
        assertEquals(listOf("open Swiggy"), texts(s.due()))
        s.finished(once, true)
        assertEquals(listOf("turn on the wifi"), s.items.map { it.str("text") })
        s.setPaused(true)
        now = now.plusHours(1)
        assertEquals(emptyList(), s.happened("place") { true })
    }

    @Test
    fun placesKeepOnlyWhatYouSaved() {
        val f = file.resolveSibling("places.json")
        val p = Places(f)
        assertNull(p.save("The Office", 28.6139, 77.2090))
        assertNull(p.save("gym", 28.7, 77.1))
        assertEquals(listOf("work", "gym"), Places(f).all.map { it.name })
        assertFalse(p.now("work", true))                       // you saved it there
        assertTrue(p.now("work", false)); assertFalse(p.now("work", false)); assertTrue(p.now("office", true))
        assertNotNull(p.save("  ", 0.0, 0.0))
        p.remove("Gym")
        assertEquals(listOf("work"), Places(f).all.map { it.name })
        assertEquals(1112.0, Places.metres(28.61, 77.20, 28.62, 77.20), 1.0)
    }

    @Test
    fun missedRunsAreCaughtUpOnceOrTold() {
        val s = store()
        s.handle("every day at 9 check my email")
        now = now.plusDays(3).minusHours(2)
        val d = s.due().single()
        assertEquals(Duration.ofHours(3) to false, d.late to d.missed)
        assertEquals(emptyList(), s.due())
        now = now.plusDays(2).plusHours(8)
        assertTrue(s.due().single().missed)
        assertEquals("missed", s.items[0].map("last").str("note"))
        assertFalse(texts(s.due()).isNotEmpty())
    }

    @Test
    fun retriesThenGivesUp() {
        val s = store()
        s.handle("every day at 9 check my email")
        val id = s.items[0].str("id")
        repeat(5) { day ->
            now = LocalDateTime.parse("2026-12-23T09:00:00").plusDays(day.toLong())
            for (wait in listOf(5L, 15L)) {
                assertEquals(1, s.due().size)
                assertTrue("$wait minutes" in s.finished(id, false, "no network"))
                assertEquals(now.plusMinutes(wait), s.nextAlarm())
                now = now.plusMinutes(wait)
            }
            assertEquals(1, s.due().size)
            val said = s.finished(id, false, "no network")
            assertEquals(day == 4, "turned this schedule off" in said)
        }
        assertNull(s.nextAlarm())
        s.switch(id, true)
        assertNotNull(s.nextAlarm())
    }

    @Test
    fun oneTimeTasksGoWhenTheyAreOver() {
        val s = store()
        s.handle("at 3 pm open the news")
        now = now.plusHours(1)
        val id = s.due().single().item.str("id")
        assertEquals(1, s.items.size)
        assertEquals("", s.finished(id, null, "skipped"))
        assertEquals(emptyList(), s.items)
        s.handle("at 4 pm open the news")
        now = now.plusHours(1)
        s.due()
        assertEquals(listOf("open the news"), store().cutOff())          // the app died: told, not repeated
        assertEquals(emptyList(), store().cutOff())
        assertEquals(emptyList(), store().items)
    }

    @Test
    fun commandsAndRefusals() {
        val s = store()
        assertTrue("don't keep passwords" in s.handle("every day at 9 log in with my password hunter2")!!)
        assertTrue("only go by the time" in s.handle("whenever a new file appears in Downloads, sort it")!!)
        s.handle("every day at 9 check my email")
        s.handle("every monday at 10 open the report")
        assertTrue("every Monday at 10:00 am: open the report" in s.handle("what's scheduled")!!)
        assertTrue("paused" in s.handle("pause my schedules")!!)
        now = now.plusDays(1)
        assertEquals(emptyList(), s.due())
        s.handle("resume my schedules")
        assertEquals(emptyList(), s.due())
        assertTrue("Cancelled: check my email" in s.handle("cancel the email schedule")!!)
        assertNull(s.handle("open youtube"))
        file.writeText("""{"schedules": [{"id": "x"}, 7, {"id": "y", "kind": "task", "text": "hi", "on": true, "when": {"type": "weekly", "days": [1], "time": "9"}}]}""")
        assertEquals(emptyList(), store().items)
    }
}
