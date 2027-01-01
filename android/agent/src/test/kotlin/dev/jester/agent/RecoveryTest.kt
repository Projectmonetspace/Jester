package dev.jester.agent

import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A cut-off task is offered back with what was done; "done" is checked on the screen, not taken on trust. */
class RecoveryTest {
    @TempDir lateinit var tmp: File
    private val file get() = File(tmp, "tasks.json")

    @Test fun aCleanFinishLeavesNothingToRecover() {
        TaskStore(file).apply { begin("open notes", "act"); checkpoint(1, "Tap Notes"); end() }
        assertNull(TaskStore(file).recover())
    }

    @Test fun aCrashIsRecoveredWithItsCheckpoints() {
        TaskStore(file).apply {
            begin("email the report to Sam", "act")
            checkpoint(1, "Tap Compose")
            checkpoint(2, "Type sk-or-v1-abcdefghijklmnop1234")
            checkpoint(3, "Tap Send", "send")
        } // … the app dies here: no end() …
        assertFalse("abcdefghijklmnop" in file.readText())
        val again = TaskStore(file)
        val rec = again.recover()!!
        val text = TaskStore.resumeText(rec)!!
        assertTrue(text.startsWith("email the report to Sam") && "Tap Send  [you approved this: send]" in text)
        assertTrue("never send, submit, buy or delete anything a second time" in text)
        assertEquals(rec, TaskStore(file).recover())     // still offered after another restart
        assertEquals(rec, again.takeInterrupted())
        assertNull(TaskStore(file).interrupted())
        file.writeText("{oops"); assertNull(TaskStore(file).recover())
    }

    @Test fun resumeAndForgetWords() {
        assertTrue(listOf("resume", "Continue.", "please carry on", "finish the last task").all(TaskStore::isResume))
        assertFalse(TaskStore.isResume("continue the email to Sam") || TaskStore.isResume("resume the music"))
        assertTrue(TaskStore.isForget("forget it") && !TaskStore.isForget("forget my sister's name"))
    }

    private fun act(vararg p: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*p)
    private val openMail = act("action" to "click", "target" to mapOf("element" to 1L)) // Launcher → Mail inbox
    private fun done(summary: String, evidence: String? = null) =
        act("action" to "done", "summary" to summary, "success" to true) + (evidence?.let { mapOf("evidence" to it) } ?: emptyMap())

    private fun run(vararg script: Map<String, Any?>, task: String = "check my inbox for anything new", store: TaskStore? = null): Pair<TaskResult, FakeProvider> {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val fake = FakeProvider("fake", script.toList())
        val a = Agent(cfg, SimDevice(), NullInteraction(), Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0,
            onCheckpoint = store?.let { it::checkpoint })
        store?.begin(task, "act")
        return a.run(task) to fake
    }

    @Test fun evidenceOnTheScreenVerifies() {
        val (res, fake) = run(openMail, done("Mail is open", "lunch on friday?  — SAM"))
        assertTrue(res.success); assertEquals(true, res.verified); assertEquals(2, fake.requests.size)
    }

    @Test fun evidenceCopiedWithItsRoleAndStateCounts() {
        for ((line, turns) in listOf("button \"Compose\"" to 2, "[3] button \"Compose\" (focused) at 10%,5%" to 2, "button \"Sent\"" to 3, "saved \"Compose\"" to 3)) {
            val (res, fake) = run(openMail, done("Mail is open", line), done("Mail is open", line))
            assertTrue(res.success); assertEquals(turns, fake.requests.size, line)
        }
    }

    @Test fun claimedEvidenceThatIsNotThereGetsOneMoreTurn() {
        val (res, fake) = run(openMail, done("Sent", "Message sent"), done("Mail is open", "Compose"))
        assertEquals(true, res.verified); assertEquals(3, fake.requests.size)
        assertTrue("is not on the screen" in fake.requests[2].messages.last().text)
    }

    @Test fun stillNotThereFinishesUnconfirmedAndSaysSo() {
        val (res, fake) = run(openMail, done("Sent it", "Message sent"), done("Sent it", "Message sent"))
        assertEquals("done", res.status); assertEquals(false, res.verified); assertEquals(3, fake.requests.size)
        assertTrue("couldn't confirm" in res.summary)
    }

    @Test fun noEvidenceOrNoActionCostsNothingExtra() {
        val (a, fakeA) = run(openMail, done("Mail is open"))
        assertNull(a.verified); assertEquals(2, fakeA.requests.size)
        val (b, fakeB) = run(done("It's 4 pm", "nowhere"))
        assertNull(b.verified); assertEquals(1, fakeB.requests.size)
    }

    @Test fun theLoopCheckpointsEveryAction() {
        val store = TaskStore(file)
        run(openMail, done("Mail is open"), store = store)
        assertEquals(1, TaskStore(file).recover()!!.list("done").size)
    }

    @Test fun aResumedTaskKeepsOnlyItsOwnScope() {
        // The recovery note says "never send … delete": those words must not count as you asking for them.
        val note = TaskStore.resumeText(mapOf("text" to "check my inbox", "done" to listOf(mapOf("did" to "Tap Mail"))))!!
        val gate = RiskGate(); gate.setTask(note.substringBefore(TaskStore.RESUME_MARK))
        assertFalse(gate.inScope("delete"))
    }
}
