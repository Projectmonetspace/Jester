package dev.jester.app

import android.app.KeyguardManager
import android.app.NotificationManager
import android.content.Intent
import android.net.Uri
import android.os.Looper
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.jester.agent.Json
import dev.jester.agent.Kept
import dev.jester.agent.asMap
import dev.jester.agent.list
import dev.jester.agent.map
import dev.jester.agent.num
import dev.jester.agent.str
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ServiceController
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowChoreographer
import org.robolectric.shadows.ShadowSystemClock
import java.io.File
import java.nio.file.Files
import java.time.Duration
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** The real app on a pretend phone, paired with the real computer side of the link (desktop/tests/peer_server.py). */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class TogetherTest {
    private val app get() = RuntimeEnvironment.getApplication() as JesterApp
    private val notes get() = shadowOf(app.getSystemService(NotificationManager::class.java))
    private val titles get() = notes.allNotifications.map { it.extras.getCharSequence("android.title").toString() }
    private val folder = Files.createTempDirectory("peer").toFile()
    private val said = LinkedBlockingQueue<Map<String, Any?>>()
    private lateinit var pc: Process
    private var service: ServiceController<JesterService>? = null
    private var model: FakeModel? = null

    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    /** Time passes a little, in both worlds. */
    private fun pass(ms: Long = 100) { ShadowSystemClock.advanceBy(Duration.ofMillis(ms)); shadowOf(Looper.getMainLooper()).idle() }
    private fun until(what: String, s: Int = 20, ok: () -> Boolean) {
        val end = System.currentTimeMillis() + s * 1000
        while (!ok()) { check(System.currentTimeMillis() < end) { "never: $what; ${titles}; ${Together.view.value}; ${TaskRunner.hud.value}; ${TaskRunner.pending.value}; ${TaskRunner.lastResult.value}" }; Thread.sleep(20); pass() }
    }
    private fun tell(line: String) { pc.outputStream.write((line + "\n").toByteArray()); pc.outputStream.flush() }
    private fun tell(vararg msg: Pair<String, Any?>) = tell("send " + Json.write(mapOf(*msg)))

    /** The next thing the computer hears of this kind. */
    private fun hears(kind: String, where: (Map<String, Any?>) -> Boolean = { true }): Map<String, Any?> {
        var got: Map<String, Any?>? = null
        until("the computer hears $kind") {
            while (got == null) { val e = said.poll() ?: break; e["msg"].asMap()?.takeIf { it.str("t") == kind && where(it) }?.let { got = it } }
            got != null
        }
        return got!!
    }

    /** With whole = true the computer is the whole desktop app, but for its screen and its model (whole_computer.py). */
    private fun pairWith(whole: Boolean) {
        assumeTrue("needs JESTER_PEER_SERVER", System.getenv("JESTER_PEER_SERVER") != null)
        ShadowChoreographer.setPaused(true)
        ShadowChoreographer.setFrameDelay(Duration.ofMillis(16))
        Scheduled.restart(); Together.restart()
        app.prefs.onboarded = true; app.prefs.handsFree = false; app.prefs.shareMemory = true; app.prefs.approveElsewhere = true
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(false)
        pc = ProcessBuilder(System.getenv("JESTER_PEER_SERVER").replace("peer_server", if (whole) "whole_computer" else "peer_server").split(" ") + listOf(folder.path, "0")).redirectError(ProcessBuilder.Redirect.INHERIT).start()
        Thread { pc.inputStream.bufferedReader().forEachLine { l -> Json.parseOrNull(l).asMap()?.let(said::add) } }.apply { isDaemon = true; start() }
        fun event(name: String): Map<String, Any?> { while (true) { val m = said.poll(20, TimeUnit.SECONDS) ?: error("no $name"); if (m.str("event") == name) return m } }
        val port = event("ready").num("port")!!.toInt()
        tell("pair")
        Together.pair("127.0.0.1", port, event("code").str("code"))
        until("connected") { Together.view.value.connected }
    }

    @Before fun paired() = pairWith(whole = false)

    /** The next thing that happens on the whole computer. */
    private fun sees(event: String, where: (Map<String, Any?>) -> Boolean = { true }): Map<String, Any?> {
        var got: Map<String, Any?>? = null
        val passed = mutableListOf<Any?>()
        until("$event on the computer, after $passed") {
            while (got == null) { val e = said.poll() ?: break; passed += e; if (e.str("event") == event && where(e)) got = e }
            got != null
        }
        return got!!
    }

    @Test fun reviewedConversationBothWaysWithRealDesktop() {
        stop(); said.clear(); Files.createDirectories(folder.toPath())
        pairWith(whole = true)
        tell("review_open")
        assertEquals(true, sees("opened")["ok"])
        val session = Together.openConversation()!!
        until("both review screens open") { session.ready }
        assertTrue(Together.reviewing)
        assertEquals("Close Shared conversation before starting a task", TaskRunner.start(app, "Open Firefox", "act"))
        assertFalse(session.share("a\tb"))
        assertTrue(SharedConversation.valid("Request\nReply"))
        assertTrue(!session.share("🔥".repeat(1001)))
        assertTrue(!session.share("hidden\u0000command"))
        assertTrue(session.share("Reviewed note 🔎"))
        until("only the selected note arrived") {
            tell("review_rows")
            sees("review_rows").list("rows").toString() == "[[Phone, Reviewed note 🔎]]"
        }
        tell("review_send Open Firefox")
        assertEquals(true, sees("review_sent")["ok"])
        until("review, never automatic execution") { session.entries.size == 2 }
        assertEquals("Computer\nOpen Firefox", session.entries.last())
        assertTrue(!TaskRunner.isRunning)
        tell("review_clear")
        until("deleted on both") { !session.open && session.entries.isEmpty() }
        assertFalse(Together.reviewing)
        assertTrue(!session.share("later"))
    }

    @Test fun theWholeWayBothWays() {
        stop(); said.clear(); Files.createDirectories(folder.toPath()); TaskRunner.memory.clear()
        pairWith(whole = true)
        connectService()
        // From the phone: it runs on the computer, asks here before it sends, and the tap here lets it.
        Together.handle("on my computer, send the draft")
        until("asked") { Together.view.value.ask != null }
        val a = Together.view.value.ask!!
        assertEquals(listOf("approve", "send", "send the draft"), listOf(a.kind, a.category, a.task))
        assertTrue(said.none { it.str("event") == "did" })
        pass(800)
        assertNull(Together.answer(a, "approve"))
        sees("did")
        until("done") { "Done on Test PC" in titles }
        // From the computer: it runs here, and the question is answered there.
        model(mapOf("action" to "ask_user", "question" to "Which Sam?"), mapOf("action" to "done", "summary" to "Wrote to Sam Lee", "success" to true))
        tell("say on my phone, write to Sam")
        sees("pill") { "Which Sam?" in it.str("text") }
        tell("say Sam Lee")
        assertEquals("Wrote to Sam Lee", sees("told") { "Done on" in it.str("title") }.str("text"))
        // What you tell one to remember, or to forget, the other does too.
        TaskRunner.handleMemory("remember that my sister is Priya")
        var facts: List<Any?> = emptyList()
        until("the computer knows") { tell("facts"); facts = sees("facts").list("facts"); facts.isNotEmpty() }
        assertEquals(listOf<Any?>("my sister is Priya"), facts)
        tell("say forget my sister")
        until("forgotten here") { TaskRunner.memory.facts.isEmpty() }
    }

    @After fun stop() {
        if (!::pc.isInitialized) return
        TaskRunner.stop(); Together.restart(); pc.destroy(); model?.close(); folder.deleteRecursively()
        service?.let { org.robolectric.util.ReflectionHelpers.callInstanceMethod<Any?>(it.get(), "onUnbind", org.robolectric.util.ReflectionHelpers.ClassParameter.from(Intent::class.java, null)) }
    }

    private fun connectService() {
        service = Robolectric.buildService(JesterService::class.java).create().also { org.robolectric.util.ReflectionHelpers.callInstanceMethod<Any?>(it.get(), "onServiceConnected") }
        pass()
    }

    private fun model(vararg replies: Map<String, Any?>) { model = FakeModel(*replies) }

    @Test fun residentMcpClientToPhoneAndBack() {
        stop(); said.clear(); Files.createDirectories(folder.toPath())
        pairWith(whole = true)
        app.prefs.showMode = false
        connectService()
        model(mapOf("action" to "done", "summary" to "Ready", "success" to true))
        tell("mobile_client")
        until("phone consent") { Together.view.value.external != null }
        val request = Together.view.value.external!!
        assertEquals("Check the screen", request.text)
        assertFalse(TaskRunner.isRunning)
        pass(900)
        Together.decideExternal(request, true)
        // The same program then looks at this phone itself: a question of its own.
        until("asks to see it") { Together.view.value.external?.who?.isNotEmpty() == true }
        pass(900)
        Together.decideHands(Together.view.value.external!!, 15)
        val result = sees("mobile_result")
        assertTrue(result.toString(), result["looked"].asMap()!!.str("state") in listOf("done", "unavailable"))
        assertEquals("android", result.str("device"))
        assertEquals("done", result.str("status"))
        assertEquals("Ready", result.str("summary"))
        assertEquals(0, result.num("desktop_calls")!!.toInt())
        assertEquals(1, result.num("calls")!!.toInt())
    }

    @Test fun externalNeedsPhoneTapAndLiveConfirmation() {
        app.prefs.showMode = false
        connectService()
        model(mapOf("action" to "done", "summary" to "Ready", "success" to true))
        val id = "0123456789abcdef"
        tell("t" to "external_request", "id" to id, "text" to "Check the screen")
        assertEquals("pending", hears("external_state").str("state"))
        val req = Together.view.value.external!!
        Together.message(mapOf("t" to "external_start", "id" to id))
        assertFalse(TaskRunner.isRunning)
        pass(900)
        Together.decideExternal(req, true)
        assertEquals("approved", hears("external_state").str("state"))
        assertFalse(TaskRunner.isRunning)
        tell("t" to "external_start", "id" to id)
        assertEquals("running", hears("external_state").str("state"))
        val result = hears("external_state")
        assertEquals("done", result.str("state"))
        assertEquals("Ready", result.str("text"))
        assertNull(Together.view.value.external)
        assertNull(TaskRunner.lastTask)
        assertNull(app.tasks.current())
        Together.message(mapOf("t" to "external_start", "id" to id))
        assertFalse(TaskRunner.isRunning)
    }

    /** A program on the computer sees and uses this phone itself: only after your tap, without a model, until you stop it. */
    @Test fun aProgramUsesThePhoneOnlyAfterYourTap() {
        app.prefs.showMode = false
        connectService()
        val id = "2000000000000001"
        tell("t" to "hands_request", "id" to id, "who" to "Codex")
        assertEquals("pending", hears("hands_state").str("state"))
        val req = Together.view.value.external!!
        assertEquals("Codex", req.who)
        tell("t" to "hands_do", "id" to id, "n" to 1, "detail" to "auto")           // not allowed yet: nothing happens
        repeat(20) { Thread.sleep(20); pass(1) }
        Together.decideExternal(req, true)                                         // the other question's yes isn't this one's
        Together.decideHands(req, 15)                                              // too quick to have been read
        pass(200)
        assertFalse(TaskRunner.isRunning)
        pass(900)
        Together.decideHands(req, 15)
        val on = hears("hands_state")
        assertEquals(listOf<Any?>("on", 900), listOf(on.str("state"), on.num("left_s")!!.toInt()))
        until("the pill says so") { TaskRunner.hud.value.str("text") == "Codex can see and use this phone" }
        tell("t" to "hands_do", "id" to id, "n" to 2, "detail" to "auto")
        val look = hears("hands_did")
        assertEquals(2, look.num("n")!!.toInt())
        assertTrue(look.toString(), look["screen"] != null || look.str("why").isNotEmpty())
        tell("t" to "hands_do", "id" to id, "n" to 3, "detail" to "none", "steps" to listOf(mapOf("action" to "ask_user", "question" to "Password?")))
        assertEquals(0, hears("hands_did").num("done")!!.toInt())
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(true)
        tell("t" to "hands_do", "id" to id, "n" to 4, "detail" to "auto")
        assertTrue("locked" in hears("hands_did").str("why"))
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(false)
        TaskRunner.stop()
        assertEquals("off", hears("hands_state").str("state"))
        assertNull(TaskRunner.lastTask)
        tell("t" to "hands_do", "id" to id, "n" to 5, "detail" to "auto")
        pass(300)
        assertFalse(TaskRunner.isRunning)
    }

    @Test fun aProgramsTimeOnThePhoneEnds() {
        app.prefs.showMode = false
        connectService()
        val id = "2000000000000002"
        tell("t" to "hands_request", "id" to id, "who" to "Codex")
        assertEquals("pending", hears("hands_state").str("state"))
        pass(900)
        Together.decideHands(Together.view.value.external!!, 15)
        assertEquals("on", hears("hands_state").str("state"))
        pass(15 * 60_000L + 100)
        assertEquals("off", hears("hands_state").str("state"))
        until("it is over") { !TaskRunner.isRunning }
        // No answer within a minute, and no.
        tell("t" to "hands_request", "id" to "2000000000000003", "who" to "Codex")
        assertEquals("pending", hears("hands_state").str("state"))
        pass(61_000)
        assertEquals("expired", hears("hands_state").str("state"))
        tell("t" to "hands_request", "id" to "2000000000000004", "who" to "Codex")
        assertEquals("pending", hears("hands_state").str("state"))
        Together.decideHands(Together.view.value.external!!, 0)
        assertEquals("denied", hears("hands_state").str("state"))
        assertFalse(TaskRunner.isRunning)
    }

    @Test fun phoneGrantExpiresBeforeStart() {
        app.prefs.showMode = false
        connectService()
        val id = "1000000000000005"
        tell("t" to "external_request", "id" to id, "text" to "Check the screen")
        assertEquals("pending", hears("external_state").str("state"))
        pass(900)
        Together.decideExternal(Together.view.value.external!!, true)
        assertEquals("approved", hears("external_state").str("state"))
        pass(61000)
        assertEquals("expired", hears("external_state").str("state"))
        Together.message(mapOf("t" to "external_start", "id" to id))
        assertNull(Together.view.value.external)
        assertFalse(TaskRunner.isRunning)
    }

    @Test fun disconnectStopsExternalQuestion() {
        app.prefs.showMode = false
        connectService()
        model(mapOf("action" to "ask_user", "question" to "Which one?"))
        val id = "1000000000000006"
        tell("t" to "external_request", "id" to id, "text" to "Check the screen")
        assertEquals("pending", hears("external_state").str("state"))
        pass(900)
        Together.decideExternal(Together.view.value.external!!, true)
        assertEquals("approved", hears("external_state").str("state"))
        tell("t" to "external_start", "id" to id)
        assertEquals("running", hears("external_state").str("state"))
        until("asks locally") { TaskRunner.pending.value != null }
        Together.message(mapOf("t" to "external_stop", "id" to "1000000000000007"))
        assertTrue(TaskRunner.isRunning)
        pc.destroy()
        until("disconnected and stopped") { !Together.view.value.connected && !TaskRunner.isRunning }
        assertNull(TaskRunner.pending.value)
        assertEquals("stopped", TaskRunner.lastResult.value?.status)
        assertNull(app.tasks.current())
    }

    @Test fun externalRequestsFailClosed() {
        app.prefs.showMode = false
        connectService()
        fun request(id: String) = tell("t" to "external_request", "id" to id, "text" to "Check the screen")
        val id = "1000000000000001"
        request(id)
        assertEquals("pending", hears("external_state").str("state"))
        val req = Together.view.value.external!!
        Together.decideExternal(req, false)
        assertEquals("denied", hears("external_state").str("state"))
        pass(900)
        Together.decideExternal(req, true)
        assertNull(Together.view.value.external)
        request("1000000000000002")
        assertEquals("pending", hears("external_state").str("state"))
        Together.message(mapOf("t" to "external_stop", "id" to "1000000000000002"))
        assertNull(Together.view.value.external)
        app.prefs.showMode = true
        request("1000000000000003")
        assertEquals("unavailable", hears("external_state").str("state"))
        app.prefs.showMode = false
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(true)
        request("1000000000000004")
        assertEquals("unavailable", hears("external_state").str("state"))
        assertFalse(TaskRunner.isRunning)
    }

    @Test fun spokenBrowserTasks() {
        app.prefs.showMode = false
        tell("t" to "web_status", "single" to "", "pair" to "")
        until("ready") { Together.view.value.web?.pair == "" }
        fun heard(text: String) = TaskRunner.handleMemory(text)!!
        assertTrue("two web tasks" in heard("Swarm"))
        heard("First task, check the ferry schedule.")
        TaskRunner.onHeard("stop", "")
        assertNull(Together.handle("Second task, check the fares."))
        assertTrue(Together.view.value.there.isEmpty())
        assertTrue("two web tasks" in heard("Swarm the fuck out of it."))
        assertTrue("cancelled" in heard("Stop swarm."))
        assertTrue("two web tasks" in heard("Swarm"))
        assertTrue("second task" in heard("First task, find the closing time on museum.example."))
        assertTrue(Together.view.value.there.isEmpty())
        heard("Second task. Check metro.example for the price of a day pass.")
        val jobs = hears("web_start").list("jobs").map { it.asMap()!! }
        assertEquals(2, jobs.size)
        assertTrue("museum.example" in jobs[0].str("text") && "metro.example" in jobs[1].str("text"))
        assertTrue("metro.example" in heard("Swarm status."))
        heard("Stop task two.")
        assertEquals(jobs[1].str("id"), hears("stop").str("id"))
        heard("Stop swarm.")
        assertEquals(jobs[0].str("id"), hears("stop").str("id"))
        heard("In the background, check harbor.example for the next ferry to Bay Island.")
        assertEquals(1, hears("web_start").list("jobs").size)
        heard("Stop background task.")
        hears("stop")
        assertTrue(Together.view.value.there.isEmpty())
        assertTrue("Act mode" in Together.handle("swarm", false)!!)
    }

    @Test fun orchestratorRequiresUpdatedComputerAndIsStoppedAsOneTask() {
        app.prefs.showMode = false
        tell("t" to "web_status", "single" to "", "pair" to "")
        until("old version") { Together.view.value.web?.pair == "" }
        assertTrue("Update" in Together.handle("orchestrate compare destinations")!!)
        tell("t" to "web_status", "single" to "", "pair" to "", "research" to "")
        until("ready to research") { Together.view.value.web?.research == "" }
        assertTrue("Act mode" in Together.handle("orchestrate compare destinations", false)!!)
        assertTrue("Sent" in Together.handle("orchestrate compare destinations")!!)
        val job = hears("research_start").list("jobs").single().asMap()!!
        assertEquals("compare destinations", job.str("text"))
        assertTrue("Research" in Together.handle("swarm status")!!)
        Together.handle("stop task three")
        assertEquals(job.str("id"), hears("research_stop").str("id"))
        Together.handle("stop orchestrator")
        assertEquals(job.str("id"), hears("stop").str("id"))
    }

    @Test fun automaticResearchOnlyForComparisons() {
        app.prefs.showMode = false
        tell("t" to "web_status", "single" to "", "pair" to "", "research" to "")
        until("ready for automatic research") { Together.view.value.web?.research == "" }
        assertEquals(null, Together.handle("Check admission at the Louvre"))
        assertEquals(null, Together.handle("Compare my files and prices"))
        val goal = "Compare admission prices at the Louvre and the Prado"
        assertTrue("Sent" in Together.handle(goal)!!)
        assertEquals(goal, hears("research_start").list("jobs").single().asMap()!!.str("text"))
    }

    @Test fun automaticResearchKeepsCorrectionsLocalAndLabelsTheRequest() {
        app.prefs.showMode = false
        tell("t" to "web_status", "single" to "", "pair" to "", "research" to "")
        until("ready for paired comparison") { Together.view.value.web?.research == "" }
        assertNull(Together.handle("Compare prices in Pune and Delhi and message Sam"))
        assertNull(Together.handle("Compare Chrome and Firefox, no wait"))
        assertNull(Together.handle("Compare Chrome and Firefox", false))
        assertTrue("Sent" in Together.handle("Compare Chrome and Firefox")!!)
        val request = hears("research_start")
        assertEquals(true, request["automatic"])
        assertEquals("Compare Chrome and Firefox", request.list("jobs").single().asMap()!!.str("text"))
        assertNull(Together.handle("Compare Jester and OpenUltron"))
    }

    @Test fun pairedBrowserJobs() {
        val tasks = listOf("read the news", "find bike shops")
        assertTrue(Together.startWeb(tasks).isNotEmpty())
        Together.checkWeb()
        hears("web_check")
        tell("t" to "web_status", "single" to "", "pair" to "Pentium")
        until("hardware check") { Together.view.value.web?.pair == "Pentium" }
        assertEquals("Pentium", Together.startWeb(tasks))
        assertTrue(Together.view.value.there.isEmpty())
        Together.checkWeb()
        hears("web_check")
        tell("t" to "web_status", "single" to "", "pair" to "")
        until("Swarm ready") { Together.view.value.web?.pair == "" }
        app.prefs.showMode = true
        assertTrue("Act mode" in Together.startWeb(tasks))
        assertTrue(Together.view.value.there.isEmpty())
        app.prefs.showMode = false
        assertEquals("", Together.startWeb(tasks))
        val jobs = hears("web_start").list("jobs").map { it.asMap()!! }
        assertEquals(tasks, jobs.map { it.str("text") })
        val ids = jobs.map { it.str("id") }
        assertEquals(2, ids.toSet().size)
        assertEquals(ids, Together.view.value.there.map { it.id })
        assertTrue(Together.stopThere(ids.last()))
        assertEquals(ids.last(), hears("stop").str("id"))
        assertEquals(ids.first(), Together.view.value.there.single().id)
        tell("t" to "state", "id" to ids.first(), "state" to "ended", "ok" to true, "text" to "Done")
        until("both tasks gone") { Together.view.value.there.isEmpty() }
    }

    @Test fun stopAfterDeliveryBeforeAcknowledgement() {
        tell("hold_task_ack")
        sees("holding")
        Together.give("Open the calculator")
        val task = hears("task")
        assertTrue(Together.stopThere(task.str("id")))
        assertEquals(task.str("id"), hears("stop").str("id"))
        assertTrue(Together.view.value.there.isEmpty())
    }

    @Test fun onMyComputer() {
        assertTrue("Test PC" in TaskRunner.handleMemory("on my computer, find the invoice")!!)
        val t = hears("task")
        assertEquals("find the invoice", t.str("text"))
        tell("t" to "state", "id" to t.str("id"), "state" to "running", "text" to "Opening Files")
        until("doing") { Together.view.value.there.singleOrNull()?.doing == "Opening Files" }
        tell("t" to "ask", "id" to t.str("id"), "q" to "q1", "kind" to "approve", "prompt" to "Send it to Sam?", "details" to "Here is the invoice", "left_s" to 60)
        until("asked") { Together.view.value.ask != null }
        val a = Together.view.value.ask!!
        assertEquals("", Together.answer(a, "approve"))               // it appeared under your finger
        pass(800)
        assertNotNull(Together.answer(a.copy(q = "other"), "approve"))
        assertTrue("Test PC needs you" in titles)
        assertNull(notes.allNotifications.first { it.extras.getCharSequence("android.title") == "Test PC needs you" }.actions)  // read first
        assertNull(Together.answer(a, "approve"))
        val got = hears("answer")
        assertEquals(listOf("q1", "approve"), listOf(got.str("q"), got.str("kind")))
        assertFalse("Test PC needs you" in titles)
        tell("t" to "state", "id" to t.str("id"), "state" to "ended", "ok" to true, "status" to "done", "text" to "Sent the invoice")
        until("done") { "Done on Test PC" in titles }
        assertEquals(emptyList<Any>(), Together.view.value.there)
    }

    @Test fun anAnswerThereOrAStopClosesTheQuestion() {
        Together.handle("on my computer, write to Sam")
        val id = hears("task").str("id")
        tell("t" to "ask", "id" to id, "q" to "q1", "kind" to "ask", "prompt" to "Which Sam?", "left_s" to 60)
        until("asked") { Together.view.value.ask != null }
        tell("t" to "asked", "id" to id, "q" to "q1")
        until("answered there") { Together.view.value.ask == null }
        assertTrue("Stopping" in Together.handle("stop it on my computer")!!)
        assertEquals(id, hears("stop").str("id"))
        assertTrue("Nothing of yours" in Together.handle("stop it on my computer")!!)
        assertNull(Together.handle("open my computer science notes"))
    }

    @Test fun aTaskFromTheComputerRunsHereAndAsksThereToo() {
        connectService()
        model(mapOf("action" to "ask_user", "question" to "Which Sam?"),
            mapOf("action" to "ask_user", "kind" to "takeover", "question" to "Type your PIN"),
            mapOf("action" to "done", "summary" to "Wrote to Sam Lee", "success" to true))
        tell("t" to "task", "id" to "t1", "text" to "write to Sam", "done" to listOf(mapOf("did" to "Opened the chat")),
            "kept" to mapOf("ticket" to "T-88", "password" to "hunter2"))
        var ask = hears("ask")
        assertEquals(listOf("t1", "ask", "Which Sam?"), listOf(ask.str("id"), ask.str("kind"), ask.str("prompt")))
        assertEquals("write to Sam", TaskRunner.lastTask!!.first)
        assertEquals(mapOf("ticket" to "T-88"), Kept.restore(JesterApp.instance.tasks.current()!!["kept"]))
        tell("t" to "answer", "id" to "t1", "q" to "wrong", "kind" to "answer", "text" to "nobody")
        tell("t" to "answer", "id" to "t1", "q" to ask.str("q"), "kind" to "answer", "text" to "Sam Lee")
        ask = hears("ask")
        assertEquals("handoff", ask.str("kind"))
        TaskRunner.resume()                                             // this one you answer on the phone
        assertEquals(ask.str("q"), hears("asked") { it.str("q") == ask.str("q") }.str("q"))
        val end = hears("state") { it.str("state") == "ended" }
        assertEquals(listOf<Any?>(true, "Wrote to Sam Lee"), listOf(end["ok"], end.str("text")))
    }

    @Test fun lockedItWaitsForYourTap() {
        connectService()
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(true)
        tell("t" to "task", "id" to "t1", "text" to "open the news")
        assertTrue("locked" in hears("state").str("text"))
        assertTrue("From Test PC: open the news" in titles)
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(false)
        pass(5000)
        assertFalse(TaskRunner.isRunning)
        assertNotNull(Together.startTapped("other"))
        model()
        assertNull(Together.startTapped("t1"))
        assertTrue(hears("state") { it.str("state") == "ended" }.str("text").startsWith("All done"))    // nothing opened here, so it adds that it couldn't confirm it
        tell("t" to "task", "id" to "t2", "text" to "remind me in 20 minutes to stretch")
        assertTrue("remind" in hears("state") { it.str("id") == "t2" }.str("text"))
        assertEquals(1, Scheduled.schedules.items.size)
    }

    @Test fun theComputerStopsIt() {
        connectService()
        model(mapOf("action" to "ask_user", "question" to "Which one?"))
        tell("t" to "task", "id" to "t1", "text" to "play something")
        hears("ask")
        tell("t" to "stop", "id" to "t1")
        assertEquals("stopped", hears("state") { it.str("state") == "ended" }.str("status"))
        until("over") { !TaskRunner.isRunning }
    }

    @Test fun goesOnOnTheComputer() {
        connectService()
        assertTrue("no task" in Together.handle("continue this on my computer")!!)
        model(mapOf("action" to "home", "reason" to "Going to the home screen", "facts" to mapOf("table" to "T-88")), mapOf("action" to "ask_user", "question" to "Which one?"))
        assertNull(TaskRunner.start(app, "book a table", "act"))
        until("asks") { TaskRunner.pending.value != null }
        TaskRunner.handleMemory("continue this on my computer")
        val t = hears("task")
        assertEquals("book a table", t.str("text"))
        assertEquals(1, t.list("done").size)
        assertEquals(setOf("table"), t["kept"].asMap()!!.keys)
        until("stopped here") { !TaskRunner.isRunning }
    }

    @Test fun memoryIsShared() {
        TaskRunner.memory.clear()
        TaskRunner.handleMemory("remember that my sister is Priya")
        val m = hears("memory") { it.list("facts").isNotEmpty() }
        assertEquals("my sister is Priya", m.list("facts").single().asMap()!!.str("text"))
        tell("t" to "memory", "facts" to listOf(mapOf("text" to "call me Sam", "added" to System.currentTimeMillis() / 1000.0)), "gone" to emptyMap<String, Any?>())
        assertEquals(2, hears("memory").list("facts").size)
        assertEquals(2, TaskRunner.memory.facts.size)
        app.prefs.shareMemory = false
        tell("t" to "memory", "facts" to listOf(mapOf("text" to "I live in Pune", "added" to System.currentTimeMillis() / 1000.0)), "gone" to emptyMap<String, Any?>())
        repeat(20) { Thread.sleep(20); pass() }
        assertEquals(2, TaskRunner.memory.facts.size)
    }

    @Test fun historyIsSharedOnlyIfYouSayAndDeletionsAlways() {
        File(app.filesDir, "history.json").delete()
        app.prefs.put("log.conversation_days", 30); app.prefs.put("devices.share_history", false)
        val now = System.currentTimeMillis() / 1000.0
        fun one(id: String, you: String) = mapOf("id" to id, "at" to now, "you" to you, "reply" to "Done.", "ok" to true, "where" to "Test PC")
        fun from(vararg e: Map<String, Any?>, gone: Map<String, Any?> = emptyMap(), takes: Boolean = true) = tell("t" to "history", "takes" to takes, "entries" to e.toList(), "gone" to gone, "cleared" to 0)
        from(one("a1", "find a dentist"))
        repeat(20) { Thread.sleep(20); pass() }
        assertEquals(0, Asked.history().entries.size)
        app.prefs.put("devices.share_history", true)
        from(one("a1", "find a dentist"), one("a2", "my password is hunter2"))
        until("it came") { Asked.history().entries.size == 1 }
        Asked.history().add("open Spotify", "It is open.", id = "p1"); Together.historyChanged()
        assertEquals(2, hears("history") { it.list("entries").size == 2 }.list("entries").size)
        app.prefs.put("devices.share_history", false)
        Asked.delete("a1")
        val m = hears("history") { it["gone"].asMap().orEmpty().isNotEmpty() }
        assertEquals(false, m["takes"])
        assertEquals(setOf("a1"), m["gone"].asMap()!!.keys); assertEquals(0, m.list("entries").size)
        from(gone = mapOf("p1" to now))
        until("deleted there, gone here") { Asked.history().entries.isEmpty() }
        app.prefs.put("log.conversation_days", 0)
    }

    /** Nobody's words go before both said yes, in this connection (H4 of the 0.12.1 audit). Looked at where they arrive. */
    @Test fun yourWordsWaitForTheComputersYes() {
        File(app.filesDir, "history.json").delete()
        app.prefs.put("log.conversation_days", 30); app.prefs.put("devices.share_history", true)
        Asked.history().add("open Spotify", "It is open.", id = "p1"); Together.historyChanged()
        fun says(vararg more: Pair<String, Any?>) = tell("t" to "history", "entries" to emptyList<Any>(), "gone" to emptyMap<String, Any?>(), "cleared" to 0, *more)
        fun words() = generateSequence { said.poll() }.mapNotNull { it["msg"].asMap() }.filter { it.str("t") == "history" }.toList().also { l -> assertTrue("$l", l.all { it.list("entries").isEmpty() }) }
        fun wait() = repeat(25) { Thread.sleep(20); pass() }
        assertEquals(true, hears("history")["takes"])
        wait(); words()
        says(); wait(); words()                                                   // an older computer doesn't know the question
        says("takes" to false); wait(); words()
        says("takes" to true)
        assertEquals(1, hears("history") { it.list("entries").isNotEmpty() }.list("entries").size)
        says("takes" to false)                                                    // it changed its mind
        assertEquals(0, hears("history").list("entries").size)
        Asked.history().add("find a dentist", "Dr. Rao.", id = "p2"); Together.historyChanged()
        wait(); words()
        says("takes" to true)
        assertEquals(2, hears("history") { it.list("entries").isNotEmpty() }.list("entries").size)
        Together.restart(); said.clear(); Together.start()                        // a new connection: it is asked again
        hears("history") { it["takes"] == true }.let { assertEquals(0, it.list("entries").size) }
        wait(); words()
        app.prefs.put("devices.share_history", false); app.prefs.put("log.conversation_days", 0)
    }

    @Test fun files() {
        org.robolectric.shadows.ShadowStatFs.registerStats(android.os.Environment.getDataDirectory(), 1_000_000, 900_000, 900_000)
        val u = Uri.parse("content://photos/1/holiday.jpg")
        shadowOf(app.contentResolver).registerInputStream(u, ByteArray(200_000) { 1 }.inputStream())
        assertEquals(0, Together.files(listOf(Uri.parse("file:///data/data/dev.jester.app/files/tasks.json")), null))
        assertEquals(1, Together.files(listOf(u), null))
        val got = hears("file")
        assertEquals(listOf<Any?>("holiday.jpg", 200_000.0), listOf(got.str("name"), got.num("size")))
        tell("t" to "file_got", "id" to got.str("id"), "ok" to true)
        until("sent") { "Sent to Test PC" in titles }
        assertEquals(0, File(app.filesDir, "outbox").listFiles().orEmpty().size)
        val f = folder.resolve("report.txt").apply { writeText("hello") }
        tell("file ${f.path}")
        until("arrived") { "From Test PC: report.txt" in titles }
        assertEquals(true, hears("file_got")["ok"])
    }

    @Test fun forgetting() {
        Together.forget()
        until("gone") { Together.view.value.computer == null }
        assertNull(app.keys.get("JESTER_COMPUTER"))
        assertTrue("No computer" in Together.handle("on my computer, open the news")!!)
    }

    @Test fun pictures() {
        fun shot(name: String, content: @androidx.compose.runtime.Composable () -> Unit) {
            val c = Robolectric.buildActivity(MainActivity::class.java).create()
            c.get().setContent { JesterTheme { Surface { content() } } }
            c.start().resume().visible()
            repeat(5) { pass(300) }
            val dir = System.getenv("JESTER_PICTURES") ?: return
            val v = c.get().window.decorView
            val b = android.graphics.Bitmap.createBitmap(v.width, v.height, android.graphics.Bitmap.Config.ARGB_8888)
            v.draw(android.graphics.Canvas(b))
            File(dir, "$name.png").outputStream().use { b.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it) }
        }
        Together.give("find last month's invoice")
        val id = hears("task").str("id")
        tell("t" to "ask", "id" to id, "q" to "q1", "kind" to "approve", "prompt" to "Send the email to Sam?", "details" to "Hi Sam, here is the invoice.", "task" to "find last month's invoice", "left_s" to 60)
        until("asked") { Together.view.value.ask != null }
        shot("computer") { ComputerScreen {} }
        shot("card-dark") { Column(Modifier.padding(16.dp)) { ComputerCard {} } }
        Together.forget(); pass()
        shot("connect") { ComputerScreen {} }
    }
}
