package dev.jester.agent

import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** The same cases as core/tests/test_conductor.py (spec/fixtures/conductor.json). */
class ConductorTest {
    @Test fun `the same on the computer and the phone`() {
        val cases = Spec.loadJson("fixtures/conductor.json").list("cases").map { it.asMap()!! }
        assert(cases.size > 60)
        for (c in cases) {
            val m = c.str("message")
            val r = Conductor.quick(m, c.strings("queued"), c.str("current", "Write the report"), "desktop")
            assertEquals(c["intent"], r?.intent, m)
            c["text"]?.let { assertEquals(it, r!!.text, m) }
            c["fallback"]?.let { assertEquals(it, Conductor.fallback(m).intent, m) }
        }
    }

    private fun router(reply: () -> String) = Router(AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:x")))),
        providers = mapOf("fake" to FakeProvider("fake", responder = { reply() })))

    @Test fun `only an unclear message costs a model call`() {
        var calls = 0
        val r = router { calls++; """{"intent": "steer", "text": "the total includes the tax"}""" }
        assertEquals("queue", Conductor.route("open YouTube", "write the report", emptyList(), r).intent)
        assertEquals("replace", Conductor.route("go to home screen", "write the report", emptyList(), r).intent)
        assertEquals(0, calls)
        assertEquals(Conductor.Route("steer", "the total includes the tax", null, "model"),
            Conductor.route("the total must include the tax", "write the report", emptyList(), r))
        assertEquals(1, calls)
    }

    @Test fun `nobody answers in time or the answer is nonsense`() {
        assertEquals("steer", Conductor.route("the blue one", "t", emptyList(), router { Thread.sleep(2000); "" }, 0.2).intent)
        assertEquals("queue", Conductor.route("the total must include the tax", "t", emptyList(), router { "no idea" }).intent)
        assertEquals("steer", Conductor.route("the blue one", "t", emptyList(), null).intent)
    }

    @Test fun `reading the reply`() {
        assertEquals("play music", Conductor.parse("""ok {"intent":"queue"} done""", "play music", 0).text)
        assertEquals(1, Conductor.parse("""{"intent": "cancel", "index": 2}""", "skip it", 3).index)
        assertEquals(1, Conductor.parse("""{"intent": "cancel_queued", "index": 9}""", "skip it", 2).index)
        assertEquals("steer", Conductor.parse("""{"intent": "cancel"}""", "skip it", 0).intent)
        assertFailsWith<IllegalArgumentException> { Conductor.parse("""{"intent": "dance"}""", "x", 0) }
    }

    // ------------------------------------------------------------ what waits for the running task to end

    private fun NextTasks.say(m: String, running: Boolean = true) = take(Conductor.route(m, "write the report", texts, null), "act", running)

    @Test fun `what you say meanwhile is done next and not lost`() {
        val n = NextTasks()
        assertEquals(NextTasks.What(NextTasks.Do.NOTHING, "Next up: open YouTube"), n.say("open YouTube"))
        assertEquals("Queued (2): play some jazz", n.say("play some jazz").note)
        assertEquals("Already on the list: open YouTube", n.say("open YouTube").note)
        assertEquals(NextTasks.Do.STEER, n.say("use the blue one").todo)
        assertEquals("open YouTube" to "act", n.ended("done"))
        assertEquals("play some jazz" to "act", n.ended("failed"))          // one that failed doesn't hold up the rest
        assertEquals(null, n.ended("done"))
    }

    @Test fun `another task instead comes first and stop goes on with the list`() {
        val n = NextTasks()
        n.say("open YouTube")
        assertEquals(NextTasks.Do.STOP, n.say("no, open Spotify instead").todo)
        assertEquals("open Spotify" to "act", n.ended("stopped"))
        assertEquals("Stopped that; 1 still waiting", n.say("stop").note)
        assertEquals("open YouTube" to "act", n.ended("stopped"))
    }

    @Test fun `the stop button and stop everything end it all`() {
        val n = NextTasks()
        n.say("open YouTube"); n.drop()
        assertEquals(null, n.ended("stopped"))
        n.say("open YouTube")
        assertEquals(NextTasks.Do.STOP, n.say("stop everything").todo)
        assertEquals(null, n.ended("stopped"))
    }

    @Test fun `the task ended while a model was still deciding`() {
        val n = NextTasks()
        assertEquals(NextTasks.Do.START, n.take(Conductor.Route("steer", "use the blue one"), "act", false).todo)
        assertEquals("use the blue one" to "act", n.next())
        repeat(20) { assertEquals(NextTasks.Do.NOTHING, n.take(Conductor.Route("queue", "task $it"), "act", true).todo) }
        assertEquals(true, n.take(Conductor.Route("queue", "one more"), "act", true).note.startsWith("The list is full"))
    }
}
