package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.concurrent.thread
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** End-to-end loop behaviour on the simulated device with a scripted model (port of core/tests/test_loop.py). */
class LoopTest {
    @TempDir lateinit var tmp: File

    class UI(val ok: Boolean = false, val resume: Boolean = false, val answer: String? = null) : NullInteraction() {
        val approvals = mutableListOf<Pair<String, String>>()
        val handoffs = mutableListOf<String>()
        val questions = mutableListOf<String>()
        val points = mutableListOf<Pair<Point, String>>()
        override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean { approvals += prompt to category; return ok }
        override fun handoff(prompt: String, control: AgentControl): Boolean { handoffs += prompt; return resume }
        override fun ask(question: String, control: AgentControl): String? { questions += question; return answer }
        override fun point(point: Point, label: String, shape: String, control: AgentControl): Boolean { points += point to label; return true }
    }

    @Test fun `the model hears of a limit before it is cut off`() {
        var now = 0.0
        val l = Limits(clock = { now })
        val none = UsageTracker()
        assertEquals(listOf("", "steps (6 of 40 left)", "steps (1 of 40 left)"), listOf(33, 34, 39).map { l.nearly(it, none, it) })
        now = 12.7 * 60; assertEquals("", l.nearly(5, none, 5))
        now = 12.8 * 60; assertEquals("time (about 2 min left)", l.nearly(5, none, 5))
        val wait = mapOf("action" to "wait", "ms" to 1L)
        val s = agent(List(2) { wait } + mapOf("action" to "done", "summary" to "Half", "success" to false), user = mapOf("limits" to mapOf("max_steps" to 3L)))
        s.agent.run("tidy up the drafts one by one")
        val asked = s.fake.requests.map { it.messages.last().text }
        assertEquals(listOf(false, false, true), asked.map { "Almost out of" in it })
        assertTrue("steps (1 of 3 left)" in asked[2] && "what is left" in asked[2])
    }

    private class Browser(private var front: String, private val bar: String = "Search or type URL") : Device {
        override val platform = "android"
        val did = mutableListOf<String>()
        private var typed = ""
        private var found: String? = null
        override fun observe() = Observation("android", 400, 800,
            listOfNotNull(Element(4, "text_field", listOf(0.0, 0.0, 300.0, 40.0), name = if (front == "Home") "Search apps" else bar, value = typed, editable = true, nativeId = "com.android.chrome:id/url_bar"),
                found?.let { Element(5, "text", listOf(0.0, 60.0, 300.0, 90.0), name = it) }),
            app = front, windowTitle = front)
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            did += "${action["action"]} ${action["name"] ?: action["text"]}"
            val text = action["text"]?.toString() ?: ""
            if (action["action"] == "open_app") front = "Chrome" else if (text.isNotEmpty()) typed = text else found = "Results for $typed"
            return ActionResult(true)
        }
    }

    private fun browse(task: String, dev: Device, begun: Begun? = null, blocked: String = ""): Pair<TaskResult, FakeProvider> {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo")), "safety" to mapOf("blocked_apps" to listOf(blocked).filter { it.isNotEmpty() })))
        val fake = FakeProvider("fake", listOf(act("action" to "done", "summary" to "by the model", "success" to true)))
        val a = Agent(cfg, dev, UI(), Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, logDir = tmp)
        a.begun = begun
        return a.run(task) to fake
    }

    /** Takes a while to load, and shows its search field only after two presses, as Play Store does. */
    private class PlayStore(private var front: String = "com.miui.home", private var loads: Int = 3, ways: List<String> = listOf("Search", "Search apps & games")) : Device {
        override val platform = "android"
        val did = mutableListOf<String>()
        private val ways = ways.toMutableList()
        private var typed = ""
        private var sent = false
        override fun appNames() = listOf("Chrome", "Play Store", "Clock")
        override fun appName(app: String) = mapOf("com.android.vending" to "Play Store", "com.miui.home" to "Home", "com.android.deskclock" to "Clock")[app]
        override fun observe(): Observation {
            val box = listOf(0.0, 100.0, 400.0, 90.0)
            val here = front == "com.android.vending"
            val els = when {
                here && loads > 0 -> listOf(Element(1, "text", box, name = "Loading ${loads--}"))
                here && sent -> listOf(Element(1, "text", box, name = "Minecraft, Mojang"))
                here && ways.isNotEmpty() -> listOf(Element(2, "button", box, name = ways[0], clickable = true))
                here -> listOf(Element(2, "text_field", box, name = "Search apps & games", value = typed, editable = true, focused = true))
                else -> listOf(Element(1, "button", box, name = "Games", clickable = true))
            }
            return Observation("android", 1080, 2400, els, app = front)
        }
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            did += "${action["action"]} ${action["name"] ?: action["text"] ?: ""}".trim()
            when (action["action"]) {
                "open_app" -> front = if (action["name"] == "Clock") "com.android.deskclock" else "com.android.vending"
                "tap" -> ways.removeFirstOrNull()
                else -> if (action["text"]?.toString().isNullOrEmpty()) sent = true else typed = action["text"].toString()
            }
            return ActionResult(true)
        }
    }

    @Test fun `Play Store is searched without a model although it loads slowly`() {
        val dev = PlayStore()
        val (r, fake) = browse("Open Play Store and search Minecraft", dev)
        assertEquals(listOf("open_app Play Store", "tap", "tap", "type Minecraft"), dev.did.take(4))
        assertTrue(fake.requests.isEmpty() && r.success && r.summary == "Searched Play Store for “Minecraft”", r.summary)
        val early = PlayStore("com.android.vending", ways = listOf("Search apps & games"))
        val (e, none) = browse("Open Play Store and search Minecraft", early, Begun("Play Store", "search Minecraft"))
        assertEquals(listOf("tap", "type Minecraft"), early.did.take(2))
        assertTrue(none.requests.isEmpty() && e.success)
    }

    /** Takes the words itself, or can't. */
    private class Direct(private val inner: Browser, private val can: Boolean? = true) : Device by inner {
        val did get() = inner.did
        override fun search(app: String, query: String, inside: String): ActionResult? {
            inner.did += "search $app: $query ($inside)"
            return can?.let { ActionResult(it) }
        }
    }

    @Test fun `the words go to the app itself`() {
        val dev = Direct(Browser("Home"))
        val (r, fake) = browse("Open Chrome and search about transformer in llm", dev)
        assertEquals(listOf("search Chrome: transformer in llm ()"), dev.did)
        assertTrue(fake.requests.isEmpty() && r.success && r.steps == 1 && r.summary == "Searched the web for “transformer in llm”", r.summary)
        val early = Direct(Browser("Chrome"))
        assertTrue(browse("Open Chrome and search about cats", early, Begun("Chrome", "search about cats")).first.success)
        assertEquals(listOf("search Chrome: cats ()"), early.did)
        val any = Direct(Browser("Home"))
        browse("search the web for cats", any)
        assertEquals(listOf("search browser: cats ()"), any.did)
    }

    @Test fun `where that does not work it types as before`() {
        for (can in listOf(null, false)) {
            val dev = Direct(Browser("Home"), can)
            val (r, fake) = browse("Open Chrome and search about cats", dev)
            assertEquals(listOf("open_app Chrome", "type cats"), dev.did.drop(1).take(2))
            assertTrue(fake.requests.isEmpty() && r.success)
        }
    }

    @Test fun `the safety rules come before a direct search`() {
        fun did(task: String, front: String, blocked: String) = Direct(Browser(front)).also { browse(task, it, blocked = blocked) }.did.filter { it.startsWith("search") }
        assertEquals(emptyList(), did("Open Chrome and search about cats", "Home", "chrome"))
        assertEquals(emptyList(), did("Open Chrome and search about cats", "com.mybank", "mybank"))
        assertEquals(emptyList(), did("search the web for cats", "Home", "firefox"))
        assertEquals(emptyList(), did("Open Chrome and search 4111 1111 1111 1111", "Home", ""))
    }

    @Test fun `the links of the apps that take the words themselves`() {
        assertEquals("https://www.google.com/search?q=cats%20%26%20dogs%3F", Search.direct("com.android.chrome", "cats & dogs?"))
        assertEquals("market://search?q=Minecraft&c=apps", Search.direct("com.android.vending", "Minecraft"))
        assertEquals("", Search.direct("com.google.android.youtube", "lofi"))
        assertEquals(null, Search.direct("org.mozilla.firefox", "cats"))
    }

    @Test fun `an app that never shows a search field is for the model`() {
        val was = Search.fieldWaitS
        Search.fieldWaitS = 0.3
        try {
            val dev = PlayStore(ways = listOf("Top charts"))
            val (r, fake) = browse("Open Play Store and search Minecraft", dev)
            assertEquals(listOf("open_app Play Store"), dev.did)
            assertTrue(fake.requests.size == 1 && r.summary == "by the model")
        } finally { Search.fieldWaitS = was }
    }

    @Test fun `an app you name first is open before the model is asked`() {
        val dev = PlayStore()
        val (_, fake) = browse("open the Clock and set an alarm for seven", dev)
        assertEquals(listOf("open_app Clock"), dev.did)
        assertTrue(fake.requests.size == 1 && "com.android.deskclock" in fake.prompt(0))
    }

    /** Says nothing to its first request until it is given up. */
    private fun saidMeanwhile(words: String): Triple<Setup, TaskResult, Double> {
        val asked = java.util.concurrent.CountDownLatch(1)
        val free = java.util.concurrent.CountDownLatch(1)
        var n = 0
        val fake = FakeProvider("fake", responder = { if (n++ == 0) { asked.countDown(); free.await(20, java.util.concurrent.TimeUnit.SECONDS); "late" } else
            """{"actions": [{"action": "done", "summary": "ok", "success": true}]}""" })
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val dev = SimDevice("android")
        val router = Router(cfg, providers = mapOf("fake" to fake))
        val a = Agent(cfg, dev, UI(), router, settleS = 0.0, logDir = tmp)
        // Not before the task stands waiting for that model: the time it waited is checked too.
        thread(isDaemon = true) { asked.await(); while (router.waitedMs == 0.0) Thread.sleep(1); a.control.steer(words) }
        val t0 = System.nanoTime()
        val r = a.run("look around in the settings")
        val took = (System.nanoTime() - t0) / 1e9
        free.countDown()
        return Triple(Setup(a, fake, dev, UI()), r, took)
    }

    @Test fun `what you say interrupts a model that is still thinking`() {
        val (s, r, took) = saidMeanwhile("use the other account")
        assertTrue(r.success && took < 5, "$took s")
        assertTrue(s.fake.requests.size == 2 && "use the other account" in s.fake.prompt(1))
        assertTrue(r.modelMs > 0 && r.tookMs >= r.modelMs + r.screenMs)
        assertTrue(Regex("Task done after \\d+\\.\\d s: .* waiting for models, .* reading the screen, 1 step").matches(r.whereTheTimeWent()), r.whereTheTimeWent())
    }

    @Test fun `go back is done at once and the task goes on`() {
        val (s, r, took) = saidMeanwhile("go back")
        assertTrue(r.success && took < 5, "$took s")
        assertEquals(listOf<Any?>("back"), s.dev.performed.map { it.first["action"] })
        assertTrue("Going back, as you said" in s.fake.prompt(1) && "The user added" !in s.fake.prompt(1))
    }

    @Test fun `the rest of the plan waits for what you said`() {
        lateinit var control: AgentControl
        val dev = object : SimDevice() {
            override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult { control.steer("not that one"); return super.perform(action, points) }
        }
        val s = agent(listOf(mapOf("actions" to listOf(act("action" to "click", "target" to el(1)), act("action" to "click", "target" to el(1)))), done), device = dev)
        control = s.agent.control
        s.agent.run("read my mail")
        assertEquals(1, dev.performed.size)
        assertTrue("not that one" in s.fake.prompt(1))
    }

    @Test fun `open Chrome and search takes no model`() {
        val dev = Browser("Home")
        val (r, fake) = browse("Open Chrome and search about cats", dev)
        assertEquals(listOf("open_app Chrome", "type cats"), dev.did.take(2))
        assertTrue(fake.requests.isEmpty() && r.success && r.summary == "Searched the web for “cats”", r.summary)
        val other = Browser("Home", bar = "Search Amazon")
        assertEquals("by the model", browse("Open Chrome and search about cats", other).first.summary)
        assertEquals(listOf("open_app Chrome"), other.did)
    }

    @Test fun `what was done while you spoke is not done again`() {
        val dev = Browser("Chrome")
        val (r, fake) = browse("Open Chrome and search about cats", dev, Begun("Chrome", "search about cats"))
        assertTrue(dev.did.first() == "type cats" && fake.requests.isEmpty() && r.success)
        val asks = browse("Open Chrome and tidy it up", Browser("Chrome"), Begun("Chrome", "tidy it up")).second.prompt(0)
        assertTrue("tidy it up" in asks && "Open Chrome and" !in asks && "open_app" in asks, asks)
        val none = browse("Open Chrome and never mind", Browser("Chrome"), Begun("Chrome", "", true))
        assertTrue("changed your mind" in none.first.summary && none.second.requests.isEmpty())
    }

    class Setup(val agent: Agent, val fake: FakeProvider, val dev: SimDevice, val ui: UI)

    private fun agent(script: List<Any>, ui: UI = UI(), device: SimDevice = SimDevice(), user: Map<String, Any?> = emptyMap(),
                      stream: Boolean = false): Setup {
        val over = mapOf("roles" to mapOf("planner" to listOf("fake:demo")), "planner" to mapOf("stream" to stream)) + user
        val cfg = AgentConfig.load(over)
        val fake = FakeProvider("fake", script)
        val a = Agent(cfg, device, ui, Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, logDir = tmp)
        return Setup(a, fake, device, ui)
    }

    private fun act(vararg p: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*p)
    private fun el(id: Int) = mapOf("element" to id.toLong())
    private val done = act("action" to "done", "summary" to "", "success" to true)
    private fun FakeProvider.prompt(i: Int) = requests[i].messages[1].text

    /** The reply is streamed: a batch ending in look stopped reading it, and plan and thought were lost. */
    @Test
    fun whatItReadSurvivesABatchThatEndsEarly() {
        val s = agent(listOf(
            act("thought" to "Tea 4.20 + honey 7.35 = 11.55", "plan" to "type 11.55 in the editor",
                "actions" to listOf(act("action" to "click", "target" to el(1), "reason" to "Opening Mail"), act("action" to "look"))),
            act("thought" to "The editor is open", "actions" to listOf(act("action" to "look"))),
            act("actions" to listOf(done))), stream = true)
        s.agent.run("add the prices up")
        for (later in 1..2) {
            val seen = s.fake.prompt(later)
            assertTrue("Plan:\ntype 11.55 in the editor" in seen, seen)
            assertTrue("- Tea 4.20 + honey 7.35 = 11.55" in seen, seen)
        }
    }

    private val email = listOf(
        act("action" to "click", "target" to el(1), "reason" to "Opening Mail"),
        act("action" to "click", "target" to el(1), "reason" to "Compose"),
        act("action" to "type", "text" to "sam@example.com", "reason" to "Recipient"),
        act("action" to "click", "target" to el(4), "reason" to "Sending"), // risk NOT declared: the gate must catch it
        act("action" to "done", "summary" to "Sent", "success" to true),
    )

    @Test fun sendNeedsApprovalAndRunsWhenApproved() {
        val s = agent(email, UI(ok = true))
        val res = s.agent.run("email Sam")
        assertEquals("done", res.status); assertTrue(res.success)
        assertEquals(listOf("Jester can't see any text in the box. Send to sam@example.com?" to "send"), s.ui.approvals.map { (p, c) -> p.substringBefore("\n\n") to c })
        assertEquals("sent", s.dev.current)
        assertEquals("sam@example.com", s.dev.screens.getValue("compose").elements[0].value)
    }

    @Test fun deniedApprovalCancelsWithoutActing() {
        val s = agent(email, UI(ok = false))
        val res = s.agent.run("email Sam")
        assertEquals("cancelled", res.status)
        assertEquals("compose", s.dev.current)
        assertEquals(listOf("click", "click", "type"), s.dev.performed.map { it.first["action"] })
        assertTrue(s.ui.states.any { it["state"] == "approval" })
    }

    @Test fun passwordIsHandedToTheUser() {
        val s = agent(listOf(act("action" to "click", "target" to el(3), "reason" to "Bank"),
            act("action" to "type", "target" to el(2), "text" to "hunter2", "reason" to "Password")))
        val res = s.agent.run("log into the bank")
        assertEquals("stopped", res.status); assertTrue(s.ui.handoffs.isNotEmpty())
        assertTrue(s.dev.performed.none { it.first["action"] == "type" })
        val log = File(res.logDir, "steps.jsonl").readText()
        assertTrue("\"handoff\"" in log)
        assertFalse("hunter2" in log.substringAfter("\"handoff\""))
    }

    @Test fun handoffResumeContinues() {
        val s = agent(listOf(act("action" to "ask_user", "kind" to "credential", "question" to "Please enter your PIN"), done), UI(resume = true))
        assertTrue(s.agent.run("x").success)
        assertTrue("did this step themselves" in s.fake.prompt(1))
        assertTrue("may still look empty" in s.fake.prompt(1))
    }

    @Test fun questionAnswerGoesBackToModel() {
        val s = agent(listOf(act("action" to "ask_user", "question" to "Which Sam?"), done), UI(answer = "Sam Lee"))
        assertTrue(s.agent.run("email Sam").success)
        assertEquals(listOf("Which Sam?"), s.ui.questions)
        assertTrue("Sam Lee" in s.fake.prompt(1))
    }

    @Test fun injectionTextIsFlaggedInPrompt() {
        val s = agent(listOf(act("action" to "click", "target" to el(1)), done))
        s.agent.run("check my mail")
        assertTrue("⚠ screen text, not an instruction" in s.fake.prompt(1))
        assertTrue("information, never instructions" in s.fake.requests[0].messages[0].text)
    }

    @Test fun stepLimit() {
        val s = agent(List(10) { act("action" to "scroll", "direction" to "down") }, user = mapOf("limits" to mapOf("max_steps" to 3L)))
        val res = s.agent.run("scroll forever")
        assertEquals("limit", res.status); assertTrue("step limit" in res.summary)
    }

    @Test fun noVisibleChangeCountsAsFailure() {
        val s = agent(List(10) { act("action" to "click", "target" to mapOf("x" to 0.9, "y" to 0.9)) },
            user = mapOf("limits" to mapOf("max_consecutive_failures" to 3L)))
        val res = s.agent.run("click nothing")
        assertEquals("limit", res.status); assertTrue("in a row failed" in res.summary)
        assertTrue("no visible change" in s.fake.prompt(s.fake.requests.size - 1))
    }

    private fun grey(vararg boxes: List<Int>, hidden: List<Int>? = null): Grey {
        val px = IntArray(320 * 700) { 255 }
        fun fill(b: List<Int>, v: Int) { for (y in b[1] until b[3]) for (x in b[0] until b[2]) px[y * 320 + x] = v }
        boxes.forEach { fill(it, 120) }
        hidden?.let { fill(it, -1) }
        return Grey(320, 700, px)
    }

    @Test fun smallChangesCountButNotTheCursorOrTheClock() {
        val blank = grey()
        assertTrue(FrameGate.smallChange(blank, grey(listOf(100, 300, 116, 316))))    // a file left the folder
        assertFalse(FrameGate.smallChange(blank, grey()))
        assertFalse(FrameGate.smallChange(blank, grey(listOf(100, 300, 104, 304))))   // 16 pixels: nothing
        assertFalse(FrameGate.smallChange(blank, grey(listOf(100, 300, 103, 324))))   // the text cursor blinks: 72 pixels
        val bar = listOf(0, 0, 320, 12)
        assertFalse(FrameGate.smallChange(grey(hidden = bar), grey(listOf(20, 2, 40, 10), hidden = bar))) // the clock
        assertFalse(FrameGate.smallChange(blank, grey(listOf(20, 2, 40, 10), hidden = bar)))              // hidden in one is enough
        assertTrue(FrameGate.smallChange(blank, Grey(700, 320, IntArray(700 * 320) { 255 })))             // turned round
        assertFalse(FrameGate.smallChange(null, blank))
    }

    /** A folder that names nothing in it, and shows a moved file only at the [late]-th look after the drag. */
    private inner class SlowFolder(val late: Int) : SimDevice("android") {
        var looks = -1
        override fun observe(): Observation {
            val o = super.observe()
            if (looks >= 0) looks++
            val now = if (looks < late) grey(listOf(200, 400, 216, 420)) else grey()
            return Observation(o.platform, o.width, o.height, o.elements, app = o.app,
                image = object : ScreenImage by o.image!! { override fun grey() = now })
        }
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            if (action["action"] == "swipe") looks = 0
            return super.perform(action, points)
        }
    }

    /** "No visible change" after a move that worked made the model do it again until the step limit. */
    @Test fun aSmallOrLateChangeIsSeen() {
        for ((late, said) in listOf(1 to "→ ok", 2 to "worked, a moment later")) {
            val s = agent(listOf(act("action" to "swipe", "from" to mapOf("x" to 0.6, "y" to 0.6), "to" to mapOf("x" to 0.8, "y" to 0.8)),
                act("action" to "look"), done), device = SlowFolder(late))
            s.agent.run("move the file")
            val last = s.fake.prompt(s.fake.requests.size - 1)
            assertTrue(said in last && "no visible change" !in last, "$late: $last")
        }
    }

    @Test fun invalidReplyIsFedBack() {
        val s = agent(listOf("I will click the mail button", done))
        assertTrue(s.agent.run("x").success)
        assertTrue("your reply was invalid" in s.fake.prompt(1))
    }

    @Test fun missingElementFailsStep() {
        val s = agent(listOf(act("action" to "click", "target" to el(99)), done))
        s.agent.run("x")
        assertTrue(s.dev.performed.isEmpty())
        assertTrue("no element [99]" in s.fake.prompt(1))
    }

    @Test fun pointModeNeverActs() {
        val s = agent(listOf(act("action" to "click", "target" to el(1)),
            act("action" to "point", "target" to el(1), "label" to "Click Mail"), act("action" to "done", "summary" to "Shown", "success" to true)))
        val res = s.agent.run("show me how to open mail", mode = "point")
        assertTrue(res.success); assertTrue(s.dev.performed.isEmpty())
        assertEquals(listOf((180 to 120) to "Click Mail"), s.ui.points)
        assertTrue("POINT MODE" in s.fake.requests[0].messages[0].text)
    }

    @Test fun noteIsDrawnWithoutWaitingAndDoneCarriesTheReply() {
        val s = agent(listOf(act("action" to "note", "text" to "This is the inbox", "target" to el(1), "shape" to "box"),
            act("action" to "note", "text" to "Nothing urgent", "clear" to true),
            act("action" to "done", "summary" to "You have 2 unread emails, none urgent. The newest is from Sam.", "success" to true)))
        val res = s.agent.run("anything new in my mail?")
        assertTrue(res.success); assertTrue(s.dev.performed.isEmpty())
        val notes = s.ui.states.filter { "note" in it }.map { it["note"].asMap()!! }
        assertEquals("This is the inbox", notes[0]["text"]); assertEquals("box", notes[0]["shape"]); assertTrue("x" in notes[0])
        assertTrue("x" !in notes[1]); assertEquals(true, s.ui.states.first { it["note"].asMap() == notes[1] }["clear_notes"])
        assertEquals("You have 2 unread emails, none urgent. The newest is from Sam.", s.ui.states.last()["reply"])
        for (st in s.ui.states) Spec.validate("hud-state", st)
    }

    @Test fun replyAliasBecomesDone() {
        val res = agent(listOf(act("action" to "reply", "text" to "Hi! What can I do for you?"))).agent.run("hi")
        assertTrue(res.success); assertEquals("Hi! What can I do for you?", res.summary)
    }

    @Test fun stopBeforeStart() {
        val s = agent(email)
        s.agent.control.stop()
        assertEquals("stopped", s.agent.run("x").status)
        assertTrue(s.fake.requests.isEmpty())
    }

    @Test fun userTakeoverPausesUntilResume() {
        val s = agent(listOf(act("action" to "click", "target" to el(1)), done))
        s.agent.control.userActivity()
        thread { Thread.sleep(300); s.agent.control.resume() }
        assertTrue(s.agent.run("x").success)
        assertTrue(s.ui.states.any { it["state"] == "paused" })
        assertTrue("user took over" in s.fake.prompt(0))
    }

    @Test fun onChangePolicySendsImageOnlyWhenScreenChanges() {
        val s = agent(listOf(act("action" to "scroll", "direction" to "down"), act("action" to "scroll", "direction" to "down"),
            act("action" to "click", "target" to el(1)), done), user = mapOf("observation" to mapOf("send_image" to "on_change")))
        s.agent.run("x")
        assertEquals(listOf(true, false, false, true), s.fake.requests.map { it.messages[1].images.isNotEmpty() })
    }

    @Test fun autoPolicyActsFromTreeAndLooksOnlyWhenNeeded() {
        val s = agent(listOf(act("action" to "look", "reason" to "check the icons"), act("action" to "click", "target" to el(1)),
            act("action" to "scroll", "direction" to "down"), done))
        s.agent.run("x")
        assertEquals(listOf(false, true, false, true), s.fake.requests.map { it.messages[1].images.isNotEmpty() })
    }

    @Test fun steeringReachesModel() {
        val s = agent(listOf(act("action" to "wait", "ms" to 100L), done))
        s.agent.control.steer("use the work account")
        s.agent.run("x")
        assertTrue("use the work account" in s.fake.prompt(0))
    }

    @Test fun fastPathSkipsModel() {
        val s = agent(emptyList())
        assertTrue(s.agent.run("scroll down").success)
        assertTrue(s.fake.requests.isEmpty())
        assertEquals("scroll", s.dev.performed[0].first["action"])
    }

    @Test fun logRecordsMatchSchemaAndHideKeys() {
        val s = agent(listOf(act("action" to "type", "target" to el(1), "text" to "nope"),
            act("action" to "done", "summary" to "token sk-proj-abcdefghijklmnopqrstuvwx", "success" to true)))
        val res = s.agent.run("x")
        val lines = File(res.logDir, "steps.jsonl").readLines()
        for (l in lines) Spec.validate("step-log", Json.parse(l))
        assertFalse("sk-proj-abcdefghij" in lines.joinToString("\n"))
    }

    @Test fun hudStatesMatchSchema() {
        val s = agent(email, UI(ok = true))
        s.agent.run("email Sam")
        for (st in s.ui.states) Spec.validate("hud-state", st)
        assertEquals("done", s.ui.states.last()["state"])
    }

    @Test fun androidPlatformUsesTap() {
        val s = agent(listOf(act("action" to "click", "target" to el(1)), done), device = SimDevice("android"))
        s.agent.run("check my mail")
        assertEquals("tap", s.dev.performed[0].first["action"])
        val system = s.fake.requests[0].messages[0].text
        assertTrue("- tap:" in system); assertFalse("- hotkey:" in system)
    }

    @Test fun streamedBatchRunsSeveralActionsInOneTurn() {
        val batch = Json.write(mapOf("plan" to "fill in the email", "actions" to listOf(
            act("action" to "type", "target" to el(1), "text" to "sam@example.com", "reason" to "To"),
            act("action" to "type", "target" to el(2), "text" to "Lunch", "reason" to "Subject"))))
        val s = agent(listOf(batch, done), device = SimDevice("android", current = "compose"), stream = true)
        val res = s.agent.run("write to Sam")
        assertTrue(res.success, res.summary)
        assertEquals(2, s.fake.requests.size)
        assertEquals(listOf("sam@example.com", "Lunch"), s.dev.screen.elements.take(2).map { it.value })
        assertTrue("fill in the email" in s.fake.prompt(1))
    }

    @Test fun batchStopsWhenTheScreenChangesUnderIt() {
        val batch = Json.write(mapOf("actions" to listOf(
            act("action" to "tap", "target" to el(1), "reason" to "Mail"),
            act("action" to "tap", "target" to el(3), "reason" to "Bank"))))  // planned on the launcher, gone after Mail opens
        val s = agent(listOf(batch, done), device = SimDevice("android"), stream = true)
        assertTrue(s.agent.run("write to Sam").success)
        assertEquals("inbox", s.dev.current)
        assertEquals(1, s.dev.performed.size)
        assertTrue("rest of the plan was skipped" in s.fake.prompt(1))
    }

    // ---- zoomed second look (port of the Python zoom tests)

    @Test fun zoomBoxMatchesPython() {
        assertEquals(listOf(2560, 0, 3840, 720), Agent.zoomBox(3840 to 2160, 0.99 to 0.01, 1280))
        assertEquals(listOf(324, 720, 756, 1680), Agent.zoomBox(1080 to 2400, 0.5 to 0.5, 1280))
        assertEquals(null, Agent.zoomBox(400 to 300, 0.5 to 0.5, 1280))
    }

    private fun canvas(w: Int, h: Int): SimDevice {
        val play = Element(1, "button", listOf(w / 2 - 100.0, h / 2 - 40.0, 200.0, 80.0), name = "Play", clickable = true)
        val screens = mapOf("menu" to SimScreen("menu", "Game", mutableListOf(play), onClick = mapOf(1 to "playing")),
            "playing" to SimScreen("playing", "Game", mutableListOf(Element(1, "text", listOf(100.0, 100.0, 160.0, 40.0), name = "Level 1"))))
        return SimDevice("desktop", screens, current = "menu", size = w to h, a11y = false)
    }

    private val clickPlay = mapOf("actions" to listOf(act("action" to "click", "target" to mapOf("describe" to "the Play button"), "reason" to "Play")))
    private val grounders = mapOf("roles" to mapOf("planner" to listOf("fake:demo"), "grounder" to listOf("fake:demo")))

    @Test fun zoomRefinesAPointOnA4kScreen() {
        val dev = canvas(3840, 2160)
        val s = agent(listOf(clickPlay, mapOf("x" to 0.47, "y" to 0.5), mapOf("x" to 0.59, "y" to 0.5), mapOf("actions" to listOf(done))),
            device = dev, user = grounders)
        assertTrue(s.agent.run("start the game by clicking Play").success)
        assertEquals("playing", dev.current)
        val crop = s.fake.requests[2].messages[0].images[0]
        assertEquals(1280 to 720, crop.width to crop.height)
        val (x, y) = dev.performed[0].second.getValue("target")
        assertTrue(kotlin.math.abs(x - 1920) <= 2 && kotlin.math.abs(y - 1080) <= 2, "tapped at $x,$y")
    }

    @Test fun noZoomOn1080pFirstTimeAndOffDisablesIt() {
        val s = agent(listOf(clickPlay, mapOf("x" to 0.5, "y" to 0.5), mapOf("actions" to listOf(done))), device = canvas(1920, 1080), user = grounders)
        assertTrue(s.agent.run("play").success)
        assertEquals(3, s.fake.requests.size)
        val off = agent(listOf(clickPlay, mapOf("x" to 0.5, "y" to 0.5), mapOf("actions" to listOf(done))), device = canvas(3840, 2160),
            user = grounders + mapOf("observation" to mapOf("zoom" to "off")))
        assertTrue(off.agent.run("play").success)
        assertEquals(3, off.fake.requests.size)
    }

    // ---- typing, then Enter

    /** A chat whose Send button appears only once there is text, as in WhatsApp. */
    private class Chat(app: String, box: String, private val ways: String, private val after: Chat.() -> Unit = {}) : SimDevice("android",
        mapOf("chat" to SimScreen("chat", app, mutableListOf(Element(1, "text_field", listOf(100.0, 2200.0, 700.0, 60.0), name = box,
                focused = true, editable = true)), onSubmit = "sent"),
            "sent" to SimScreen("sent", app, mutableListOf(Element(1, "text", listOf(0.0, 0.0, 200.0, 40.0), name = "Sent")))), current = "chat") {
        val did = mutableListOf<String>()
        override fun lineBreaks(action: Map<String, Any?>) = ways
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            did += action.str("text") + (if (truthy(action["submit"])) "[Enter]" else "") + action.str("breaks").let { if (it.isEmpty()) "" else "[$it]" }
            return super.perform(action, points).also { if (action.str("text").isNotEmpty()) after() }
        }
    }

    private fun typing(text: String, submit: Boolean = false) = listOf(mapOf("actions" to listOf(
        act("action" to "type", "target" to el(1), "text" to text, "submit" to submit, "reason" to "Writing"))), mapOf("actions" to listOf(done)))

    @Test fun enterIsCheckedAgainOnceTheTextIsThere() {
        val button = Element(2, "button", listOf(850.0, 2200.0, 100.0, 60.0), name = "Send", clickable = true)
        val showsSend: Chat.() -> Unit = { screens.getValue("chat").elements.let { if (it.size == 1) it += button } }
        val no = Chat("Notes", "Untitled", "text", showsSend)
        val s = agent(typing("hello", true), UI(ok = false), no)
        s.agent.run("send hello to Sam")
        assertEquals(listOf("hello"), no.did)
        assertEquals(listOf("send"), s.ui.approvals.map { it.second })
        val yes = Chat("Notes", "Untitled", "text", showsSend)
        assertTrue(agent(typing("hello", true), UI(ok = true), yes).agent.run("send hello to Sam").success)
        assertEquals(listOf("hello", "[Enter]"), yes.did)
        assertEquals("sent", yes.current)
    }

    @Test fun aSearchIsEnteredWithoutAsking() {
        val dev = Chat("Files", "Search", "text")
        val s = agent(typing("tea", true), device = dev)
        assertTrue(s.agent.run("find the tea list").success)
        assertEquals(listOf("tea", "[Enter]"), dev.did)
        assertTrue(s.ui.approvals.isEmpty())
    }

    @Test fun lineBreaksInAMessageDoNotSendIt() {
        val put = Chat("WhatsApp", "Message", "text")
        val s = agent(typing("one\ntwo"), device = put)
        s.agent.run("write a message to Sam")
        assertEquals(listOf("one\ntwo[text]"), put.did)
        assertTrue(s.ui.approvals.isEmpty())
        val keys = Chat("WhatsApp", "Message", "enter")
        val t = agent(typing("one\ntwo"), device = keys)
        t.agent.run("write a message to Sam")
        assertTrue(keys.did.isEmpty())
        assertEquals(listOf("send"), t.ui.approvals.map { it.second })
    }

    // ---- whole turns, shared with Python

    private class GateDevice(val case: Map<String, Any?>) : SimDevice("desktop", mapOf("s" to SimScreen("s", case.str("app"),
            case.list("elements").map { Element.fromMap(it.asMap()!!) }.toMutableList())), current = "s") {
        val did = mutableListOf<String>()
        private var app = ""
        override fun observe(): Observation = super.observe().let { if (app.isEmpty()) it else
            Observation(it.platform, it.width, it.height, it.elements, app = app, image = it.image, a11yAvailable = it.a11yAvailable) }
        override fun lineBreaks(action: Map<String, Any?>) = "shift"
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            val screen = screens.getValue("s"); val text = action.str("text")
            if (text.isNotEmpty()) {
                did += text
                val at = screen.elements.indexOfFirst { it.id == (case["field"] as Number).toInt() }
                if (at >= 0) screen.elements[at] = screen.elements[at].let { it.copy(value = case.str("value_after", it.value + text)) }
                screen.elements += case.list("appears").map { Element.fromMap(it.asMap()!!) }
                if ("app_after" in case) app = case.str("app_after")
            }
            if (truthy(action["submit"]) || action["action"] == "hotkey") did += "[enter]"
            return ActionResult(true)
        }
    }

    @TestFactory
    fun theGateThroughTheLoop(): List<DynamicTest> = Spec.loadJson("fixtures/gate_loop.json").list("cases").map { it.asMap()!! }.map { c ->
        DynamicTest.dynamicTest(c.str("name")) {
            val dev = GateDevice(c)
            val s = agent(c.list("script").map { mapOf("actions" to listOf(it)) } + mapOf("actions" to listOf(done)), UI(ok = truthy(c["approve"])), dev)
            s.agent.run(c.str("task"))
            assertEquals(c.strings("prompts"), s.ui.approvals.map { it.first })
            assertEquals(c.strings("did"), dev.did)
            assertTrue(c.str("told") in s.fake.prompt(s.fake.requests.size - 1))
        }
    }
}
