package dev.jester.agent

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File

/** Jester checks for itself: what was typed, whether it is really done, and that nothing you approved happens twice. The same
 *  cases as core/tests/test_reliability.py. */
class ReliabilityTest {
    @TempDir lateinit var tmp: File

    private class Mail(val types: (String) -> String = { it }, val sends: () -> ActionResult = { ActionResult(true) }, val shows: Boolean = true) : Device by SimDevice() {
        var box = ""; var note = "Drafts"; var sent = 0; var entered = 0
        override fun observe() = Observation("android", 1000, 1000, listOf(
            Element(1, "button", listOf(0.0, 0.0, 80.0, 30.0), "Send", clickable = true),
            Element(2, "text_field", listOf(0.0, 50.0, 300.0, 30.0), "Subject", value = box, editable = true, focused = true),
            Element(3, "text", listOf(0.0, 100.0, 300.0, 30.0), note)), app = "Mail", windowTitle = "Mail")
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            if (action["action"] == "type") {
                if (action.str("text").isNotEmpty()) box = types(action.str("text"))
                if (action["submit"] == true) entered++
                return ActionResult(true)
            }
            val r = sends(); sent++
            if (r.ok && shows) note = "Message sent $sent"
            return r
        }
    }

    private class Asked(val yes: Boolean = true) : NullInteraction() {
        val cards = mutableListOf<String>()
        override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean { cards += prompt; return yes }
    }

    private fun act(vararg p: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*p)
    private val send = act("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Sending the mail")
    private fun done(evidence: String? = null) = act("action" to "done", "summary" to "Sent.", "success" to true) + (evidence?.let { mapOf("evidence" to it) } ?: emptyMap())
    private fun typing() = act("action" to "type", "text" to "Invoices for May", "target" to mapOf("element" to 2L), "reason" to "Subject", "submit" to true)

    private fun run(script: List<Any>, dev: Mail, ui: Asked = Asked(), store: TaskStore? = null, earlier: List<Map<String, Any?>> = emptyList(),
                    task: String = "send the mail with the subject invoices for may"): Pair<TaskResult, FakeProvider> {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val fake = FakeProvider("fake", script)
        val a = Agent(cfg, dev, ui, Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, onCheckpoint = store?.let { it::checkpoint },
            onIntent = store?.let { it::intent }, earlier = earlier, modelWaits = listOf(0.0, 0.0, 0.0))
        return a.run(task) to fake
    }
    private fun FakeProvider.said(i: Int) = requests[i].messages.joinToString { it.text }

    @Test fun `lost letters are noticed and Enter is not pressed`() {
        val dev = Mail(types = { it.replace("o", "") })
        val (_, fake) = run(listOf(typing(), done()), dev)
        assertEquals(0, dev.entered)
        assertTrue("the box now shows “Invices fr May”, not your text, so Enter was not pressed" in fake.said(1))
        for (shows in listOf<(String) -> String>({ it }, { it.uppercase() }, { "$it 2026" }, { "" }, { "•••••" })) {
            val ok = Mail(types = shows)
            run(listOf(typing(), done()), ok)
            assertEquals(1, ok.entered)
        }
    }

    @Test fun `words that were there before prove nothing`() {
        val dev = Mail()
        val (res, fake) = run(listOf(send, done("Subject"), done("Message sent")), dev)
        assertTrue("was already on the screen before you began" in fake.said(2))
        assertTrue(res.success && res.verified == true && dev.sent == 1)
        assertEquals(false, run(listOf(send, done()), Mail()).first.verified)       // nobody could confirm it: that is said
    }

    @Test fun `done needs the step you asked for, and proof newer than it`() {
        val typed = typing() - "submit"
        val (none, fake) = run(listOf(typed, done("Subject"), done("Subject")), Mail())
        assertEquals(false, none.verified)
        assertTrue("you were told to send it, and no step has done that" in fake.said(2))
        val (old, f) = run(listOf(typed, send, done("Invoices for May"), done("Invoices for May")), Mail())   // still in the box: not sent
        assertEquals(false, old.verified)
        assertTrue("was already" in f.said(3), f.said(3).takeLast(400))
        assertEquals(true, run(listOf(typed, send, done("Message sent 1")), Mail()).first.verified)
        assertEquals(true, run(listOf(typed, done("Invoices for May")), Mail(), task = "put invoices for may in the subject").first.verified)
    }

    @Test fun `what you told it to do`() {
        for (c in Json.parse(File(System.getProperty("jester.spec") ?: "../../spec", "fixtures/orders.json").readText()).asMap()!!["cases"].asList()!!.map { it.asMap()!! }) {
            val gate = RiskGate().apply { setTask(c.str("task")) }
            assertEquals(c.strings("is").sorted(), gate.toldTo().sorted(), c.str("task"))
        }
    }

    @Test fun `the same approval again says so on the card`() {
        val ui = Asked()
        run(listOf(send, send, done("Message sent 2")), Mail(), ui)
        assertTrue(ui.cards.size == 2 && "already" !in ui.cards[0] && "You already approved this once in this task, and it was done" in ui.cards[1])
    }

    @Test fun `what was approved once is asked again, even if the model calls it harmless`() {
        val ui = Asked()
        val save = send + mapOf("risk" to "submit", "target" to mapOf("element" to 3L))
        val (_, fake) = run(listOf(save, save + ("risk" to "none"), save + mapOf("risk" to "none", "target" to mapOf("element" to 2L)), done(), done()),
            Mail(shows = false), ui, task = "save it")
        assertTrue(ui.cards.size == 2 && "You already approved this once" in ui.cards[1], ui.cards.toString())
        assertTrue("It was approved and done, so it may have worked: don't do it again" in fake.said(1))
    }

    @Test fun `a failed send may have worked`() {
        val (_, fake) = run(listOf(send, done()), Mail(sends = { ActionResult(false, "timed out") }))
        assertTrue("timed out. It may still have gone through: look before you try again" in fake.said(1))
    }

    @Test fun `a crash in the middle of a send is known afterwards`() {
        val file = File(tmp, "tasks.json")
        val store = TaskStore(file).apply { begin("send the mail", "act") }
        var then: Map<String, Any?>? = null
        run(listOf(send, done("Message sent")), Mail(sends = { then = TaskStore(file).recover(); ActionResult(true) }), store = store)
        val rec = then!!                                       // what a phone that died right there would find
        assertTrue("not known whether this worked" in TaskStore.resumeText(rec)!!)
        assertFalse("doing" in store.current()!!)
        val ui = Asked(yes = false)
        run(listOf(send), Mail(), ui, earlier = TaskStore.doneSteps(rec), task = TaskStore.resumeText(rec)!!)
        assertTrue("Before Jester was cut off, you approved “" in ui.cards[0] && "it may have happened" in ui.cards[0])
    }

    @Test fun `a dropped connection is tried again, a bad key is not`() {
        val dev = Mail()
        val (res, fake) = run(listOf(send, ProviderError("connection reset"), ProviderError("503", status = 503), done("Message sent")), dev)
        assertTrue(res.success && dev.sent == 1 && fake.requests.size == 4)
        for ((err, calls) in listOf(AuthError("bad key") to 1, RateLimited("busy", retryAfter = 600.0) to 1, ProviderError("down") to 4)) {
            val (r, f) = run(List(6) { err }, Mail())
            assertTrue(r.status == "error" && f.requests.size == calls, "$err ${f.requests.size}")
        }
    }

    @Test fun `a tap into the field that has the keyboard worked`() {
        val dev = Mail(sends = { ActionResult(true) })
        val tap = act("action" to "tap", "target" to mapOf("element" to 2L), "reason" to "Subject")
        val quiet = object : Device by dev { override fun perform(action: Map<String, Any?>, points: Map<String, Point>) =
            if (action["action"] == "tap") ActionResult(true) else dev.perform(action, points) }
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val fake = FakeProvider("fake", listOf(act("actions" to listOf(tap, typing() - "submit")), done()))
        Agent(cfg, quiet, Asked(), Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0).run("write the subject invoices for may")
        assertEquals("Invoices for May", dev.box); assertEquals(2, fake.requests.size)
    }
}
