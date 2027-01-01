package dev.jester.agent

import java.io.File
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/*
 * The agent loop: observe → plan a batch → (ground) → gate → act → check, until done, stopped or out of budget.
 * Port of jester_core/loop.py; the same speed rules apply:
 *  - act straight from the accessibility tree; a screenshot goes to the planner only when the tree is not enough;
 *  - the planner may return several actions per turn, each run as soon as it is parsed from the stream, with a
 *    local re-read of the screen between them;
 *  - a vision grounder is called only for {"describe": ...} targets the tree has no element for.
 * The platform supplies a Device (screen + input) and an Interaction (HUD, approvals, questions).
 */

typealias Point = Pair<Int, Int>

interface Device {
    val platform: String

    /** Current screen: size, accessibility elements (ids assigned by the device) and a screenshot if available. */
    fun observe(): Observation

    /**
     * Run one normalised action. [points] holds screen pixels for "target", "from" and "to" when present.
     * type with an empty text and submit: press Enter where the keyboard is.
     */
    fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult

    /** Foreground identity only. No screenshot or full accessibility tree. */
    fun front(): Observation? = null

    /** The installed apps, and what the app in front ([Observation.app]) is called (null: can't tell). With them, "open Play Store and
     *  search X" needs no model. */
    fun appNames(): List<String> = emptyList()
    fun appName(app: String): String? = null

    /** Hand the words of a search to this app itself (jester_core: Device.search). Null or not ok: it can't, the screen is used. */
    fun search(app: String, query: String, inside: String): ActionResult? = null

    /** How it can type a line break: "enter", "shift" (Shift+Enter) or "text" (put in without any key). */
    fun lineBreaks(action: Map<String, Any?>): String = "enter"
}

interface Interaction {
    fun hud(state: Map<String, Any?>) {}

    /** Physical confirmation only (a tap on the overlay). Default on timeout: false. */
    fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean = false

    /** The user does a step themselves (credentials, takeover). True = resume, false = stop. */
    fun handoff(prompt: String, control: AgentControl): Boolean = false

    /** Ask the user a question. Null = no answer (stop). */
    fun ask(question: String, control: AgentControl): String? = null

    /** Show the user where to act (point mode). Returns when they continue; false = stop. */
    fun point(point: Point, label: String, shape: String, control: AgentControl): Boolean = true
}

/** Headless default: denies approvals, stops on handoffs and questions. Safe for tests. */
open class NullInteraction : Interaction {
    val states = mutableListOf<Map<String, Any?>>()
    override fun hud(state: Map<String, Any?>) { synchronized(states) { states += state } }
}

/** Thread-safe controls the UI uses while a task runs: stop, pause/resume, steering notes. */
class AgentControl {
    private val stopLatch = CountDownLatch(1)
    @Volatile var paused = false; private set
    @Volatile var pauseReason = ""; private set
    private val steering = ConcurrentLinkedQueue<String>()

    val stopped: Boolean get() = stopLatch.count == 0L

    /** Called after a stop, a pause and a resume: what waits for orders needn't look again and again. */
    @Volatile var onChange: (() -> Unit)? = null

    fun stop() { stopLatch.countDown(); paused = false; onChange?.invoke() }
    fun pause(reason: String = "Paused") { pauseReason = reason; paused = true; onChange?.invoke() }

    /** Called when the user touches the screen: the agent yields at once. */
    fun userActivity() = pause("You took over")
    fun resume() { paused = false; onChange?.invoke() }

    @Volatile private var holdUntil = 0L
    /** You started talking: don't take the next action for up to [seconds] (or until [release]). */
    fun hold(seconds: Double) { holdUntil = maxOf(holdUntil, System.nanoTime() + (seconds * 1e9).toLong()) }
    fun release() { holdUntil = 0L }
    val held: Boolean get() = System.nanoTime() < holdUntil
    /** Block while held; returns at once when not held, on [release] or on [stop]. */
    fun waitHold() { while (held && !stopped) stopLatch.await(50, TimeUnit.MILLISECONDS) }

    fun steer(note: String) { if (note.isNotBlank()) steering += note.trim() }
    /** You pressed Stop or said something: what is being waited for is out of date. */
    val disturbed: Boolean get() = stopped || steering.isNotEmpty()
    fun takeSteering(): List<String> = generateSequence { steering.poll() }.toList()

    /** Interruptible sleep. False if stopped. */
    fun sleep(seconds: Double): Boolean = !stopLatch.await((seconds * 1000).toLong(), TimeUnit.MILLISECONDS)
}

class TaskResult(
    val taskId: String,
    val status: String, // done | failed | stopped | cancelled | limit | error
    val summary: String,
    val success: Boolean,
    val steps: Int,
    val usage: UsageTracker,
    val logDir: String = "",
    val history: List<Step> = emptyList(),
    val timings: List<Map<String, Double>> = emptyList(),
    val chooserSteps: Int = 0, // steps whose tap a decision model picked (the rest were the planner's)
    val verified: Boolean? = null, // Jester's own check of "done" on the screen; null = there was nothing to check
    val evidence: String = "", // what the screen showed for it, when verified is true
    val models: List<String> = emptyList(), // what really ran: a line per model, from the replies
    val moments: Map<String, Double> = emptyMap(), // milliseconds from your last word to the first action
    val tookMs: Double = 0.0,                      // the whole task, and how much of it was waiting: for models, for a look at the screen
    val modelMs: Double = 0.0,
    val screenMs: Double = 0.0,
    val silences: Int = 0,
) {
    /** For the list of what Jester heard: where the time went, and nothing you said. */
    fun whereTheTimeWent(): String {
        fun s(ms: Double) = String.format(java.util.Locale.US, "%.1f s", ms / 1000)
        return "Task $status after ${s(tookMs)}: ${s(modelMs)} waiting for models, ${s(screenMs)} reading the screen, $steps step${if (steps == 1) "" else "s"}" +
            if (silences > 0) ", $silences× no answer from a model" else ""
    }
}

private class Finish(val status: String, val summary: String, val success: Boolean, val verified: Boolean? = null, val evidence: String = "")

/** How the outcome of a step that didn't happen begins. */
private const val NOTHING = "no visible change"
private const val ONCE = ". It was approved and done, so it may have worked: don't do it again unless the screen shows that it failed. " +
    "If you can't tell, finish and say so"
private fun closed(kind: String) = "ok. If that $kind is gone from the list, it is closed, and what is in front now is another one"
private fun keptOpen(kind: String) = "kept open: the user's words ask for no more than what was closed already, and this is another $kind. Leave it. " +
    "If nothing else is left to do, finish with done"
private const val AGAIN = ". Don't repeat a step that was approved and done, unless the screen shows that it failed"
/** A line of the screen's list, as the model gets it (Som.kt). */
private val LISTED = Regex("^(?:\\[\\d+] ?)?([a-z_]+) \"(.+)\"(?: \\([^()\"]*\\))?(?: at \\d+%,\\d+%)?$")
private val DIDNT = listOf("failed", "blocked", "invalid", "not ")

private object End   // stop the batch, plan again
private object Next  // carry on with the batch
private object Plan  // the chooser passes: let the planner take this turn
private object Look  // the same, and with a screenshot: the last step seems to have failed
private const val CHOOSER_S = 2.5        // a decision model answers in half a second; the planner can do its step too

private class LoopState(val log: StepLog, val limits: Limits, val mode: String) {
    val history = mutableListOf<Step>()
    var plan = ""
    /** Of the last turns: what it read on screens that are gone. */
    var thoughts = listOf<String>()
    /** [noted]: what is remembered of this reply already. */
    fun remember(b0: Batch, noted: Batch?) {
        val b = if (noted == null) b0 else Batch(emptyList(), if (noted.plan.isEmpty()) b0.plan else "", if (noted.thought.isEmpty()) b0.thought else "")
        if (b.plan.isNotEmpty()) plan = b.plan.take(600)
        if (b.thought.isNotEmpty()) thoughts = (thoughts + b.thought.trim().split(Rx.u("\\s+")).joinToString(" ").take(240)).takeLast(Prompts.THOUGHTS)
    }
    /** Exact values for the rest of the task. */
    var kept = mapOf<String, String>()
    var steering = mutableListOf<String>()
    var failures = 0
    var step = 0
    var turn = 0
    var prevObs: Observation? = null
    var pendingVerify: Pair<Int, Double>? = null // (step, time acted)
    var noChange: Triple<Int, Step, Observation>? = null // the last action, if nothing was seen to happen yet
    var forceImage = false
    /** The model's last reply was given with a screenshot. */
    var sawImage = false
    /** Buttons without a name it was told to look at first. */
    val looked = mutableSetOf<Any>()
    var look = false
    var lastSentSig: Any? = null
    var lastImageSize: Pair<Int, Int>? = null
    val grounded = mutableSetOf<String>() // descriptions already grounded in this task
    var chooserStreak = 0                  // taps the decision model chose in a row
    var chooserLast: Pair<String, String>? = null // (role, label) of its last pick
    var chooserSteps = 0
    /** Approved and done: (category, card, sure it worked). */
    val doneOk = mutableListOf<Triple<String, String, Boolean>>()
    var okStep = -1                                    // the step the last of them was
    /** Tabs and windows closed so far: ("tab" or "window", step). */
    val closed = mutableListOf<Pair<String, Int>>()
    /** The words that were on the screen before anything was done. */
    var startText: String? = null
    var low = ""                                       // what is almost used up: steps, money or time (Limits.nearly)
    var lowTold = false                                // the planner has been told
    var before: Pair<String, String>? = null           // what the screen said before the last step that does something
    var beforeWeighty: Pair<String, String>? = null    // the same, before the last one you approved
    /** What was typed isn't what the box shows. */
    var misread = false
    var lastAction: Map<String, Any?> = emptyMap()
    var waits = 0                          // times in a row no model answered
    var moved = 0                          // times in a row a step wasn't done because its target had moved or gone
    var verifyRetries = 0                  // times "done" was sent back because the screen didn't show it
}

/** What a program on your computer wants of this phone: [steps] (none: only look), planned on the look [seen]. */
class Wish(val steps: List<Map<String, Any?>>, val seen: Observation?, val cancelled: () -> Boolean = { false }, val tell: (Did) -> Unit) {
    companion object { internal val WAKE = Wish(emptyList(), null) {} }
}

/** What came of it: how many steps were [done], [why] the next one wasn't, and the screen now (null: it isn't shown). */
class Did(val done: Int, val why: String = "", val changed: Boolean = false, val screen: Observation? = null)

private const val PAUSED = "the user is using the phone now. It goes on when they tap Resume there"
private const val NOT_SHARED = "the app in front is one the user doesn't share, so nothing of it is shown"
private val HANDS = setOf("tap", "long_press", "swipe", "type", "back", "home", "recents", "wait", "open_app")
/** They need nothing of what was seen, and lead to another screen. */
private val ELSEWHERE = setOf("back", "home", "recents", "open_app")

/** An app that was opened while you were still speaking, and what is left of the task (Clauses.rest). */
data class Begun(val app: String, val rest: String, val changed: Boolean = false)

class Agent(
    val cfg: AgentConfig,
    val device: Device,
    interaction: Interaction? = null,
    router: Router? = null,
    val control: AgentControl = AgentControl(),
    private val clock: () -> Double = ::monotonicSeconds,
    private val settleS: Double = 0.4,
    private val logDir: File? = null,
    private val logScreenshots: Boolean = false,
    private val logKeepDays: Double = 7.0,
    /** Facts you asked Jester to remember: information for the planner, never approvals or extra scope. */
    private val memory: Memory? = null,
    /** Called after every action that worked (step, description, category you approved or ""), so [TaskStore] can
     *  checkpoint it; a crash then never repeats a finished step. */
    private val onCheckpoint: ((Int, String, String) -> Unit)? = null,
    /** The same, before something you approved is done ([TaskStore.intent]). */
    private val onIntent: ((Int, String, String) -> Unit)? = null,
    /** What this task did before it was cut off ([TaskStore.doneSteps]). */
    private val earlier: List<Map<String, Any?>> = emptyList(),
    /** spec/phone_models.json: the models that run on this phone, and what they are asked. */
    private val phoneSpec: Map<String, Any?> = Spec.loadJson("phone_models.json"),
    /** The exact values it had kept by then ([Kept]). */
    private val kept: Map<String, String> = emptyMap(),
    /** That list changed ([TaskStore.keep]). */
    private val onKept: ((Map<String, String>) -> Unit)? = null,
    /** How long to wait before asking again when no model answers. */
    private val modelWaits: List<Double> = listOf(2.0, 5.0, 10.0),
    /** Tasks you saved under a name: saying the name runs the words it was saved with. */
    private val skills: Skills? = null,
) {
    val ui: Interaction = interaction ?: NullInteraction()
    val router: Router = (router ?: Router(cfg)).also { it.mayLeave = ::mayLeave }
    val usage: UsageTracker get() = router.usage
    private val gate = RiskGate.of(cfg)
    private val frames = FrameGate((cfg.observation.num("change_threshold") ?: 6.0).toInt())
    val platform = device.platform
    private val maxBatch = maxOf(1, (cfg.planner.num("max_batch") ?: 5.0).toInt())
    private val chooserConf = cfg.planner.num("chooser_confidence") ?: 0.6
    private val chooserMaxStreak = maxOf(1, (cfg.planner.num("chooser_max_streak") ?: 4.0).toInt())
    private val wishes = cfg.instructions.str("text").trim()             // the gate never reads these
    private val appRules = cfg.instructions["apps"].asList().orEmpty().map { it.toString() }
    private var hudSteps = mutableListOf<MutableMap<String, String>>()
    private var task = ""
    private var facts: List<String> = emptyList()
    private var skill: Map<String, Any?>? = null
    /** Set by the app: the first part of the task is done already. */
    @Volatile var begun: Begun? = null
    /** Set by the app for what you said; begins here for what you typed. */
    @Volatile var moments: Moments? = null
    private var times = Moments()
    /** Your words for this task (a skill's name is swapped for the words it was saved with). */
    var said = ""; private set
    private var model = ""
    private var warning = ""
    private val timing = sortedMapOf<Int, MutableMap<String, Double>>()
    private val cancel: () -> Boolean = { control.stopped }
    /** For the calls that decide what comes next: what you say meanwhile makes their answer out of date. */
    private val disturbed: () -> Boolean = { control.disturbed }
    /** How long the "done" pill stays; 0 keeps it (and the reply) up until the next task or a tap. */
    var doneHideMs: Long = 3000L

    // ------------------------------------------------------------------ HUD

    private fun hud(state: String, text: String = "", vararg extra: Pair<String, Any?>) {
        val doc = linkedMapOf<String, Any?>("state" to state, "text" to text.take(200), "task" to said,
            "steps" to hudSteps.takeLast(5).map { LinkedHashMap(it) }, "model" to model.take(80),
            "tokens" to usage.tokens, "cost_usd" to pyRound(usage.costUsd, 6))
        if (warning.isNotEmpty()) doc["warning"] = warning.take(80)
        doc.putAll(extra)
        if ("buttons" !in doc) doc["buttons"] = if (state !in setOf("done", "error", "hidden")) listOf("stop") else emptyList()
        try { ui.hud(doc) } catch (e: Exception) { /* a broken HUD must never break the task */ }
    }

    private fun hudStep(text: String, status: String) {
        hudSteps.lastOrNull()?.let { if (it["status"] == "running") it["status"] = if (status != "running") status else "done" }
        if (status == "running") hudSteps.add(mutableMapOf("text" to text.take(60), "status" to "running"))
        hudSteps = hudSteps.takeLast(5).toMutableList()
    }

    private fun checkCost() {
        val warn = cfg.limits.num("cost_warn_usd") ?: 0.0
        if (warn > 0 && warning.isEmpty() && usage.costUsd >= warn) {
            val cap = JesterSettings.limit(cfg.limits, "max_cost_usd") ?: 0.0
            warning = "Cost $" + "%.3f".format(java.util.Locale.ROOT, usage.costUsd) +
                if (cap > 0) " of $" + "%.2f".format(java.util.Locale.ROOT, cap) + " limit" else ""
        }
    }

    private fun time(step: Int, key: String, ms: Double) {
        val t = timing.getOrPut(step) { TIMING_KEYS.associateWith { 0.0 }.toMutableMap() }
        t[key] = pyRound((t[key] ?: 0.0) + ms, 1)
    }

    @Volatile private var screenMs = 0.0
    private fun nowMs() = System.nanoTime() / 1e6

    // ------------------------------------------------------------------ run

    fun run(task0: String, mode: String? = null, taskId: String? = null): TaskResult {
        val words = task0.substringBefore(TaskStore.RESUME_MARK)
        val minimize = if (platform == "android" && (mode ?: cfg.mode) == "act" && begun == null &&
            earlier.isEmpty() && words == task0) Minimize.targets(words) else null
        val found = if (minimize != null) null else try { skills?.resolve(words) } catch (e: Exception) { null }
        said = found?.first ?: words
        skill = found?.second
        val early = begun.also { begun = null }
        times = (moments ?: Moments()).also { moments = null; it.mark("text") }
        // What was done early isn't asked for again.
        val task = (if (early == null || skill != null) said else early.rest) + task0.substring(words.length)
        val m = mode ?: cfg.mode
        val id = taskId ?: StepLog.newTaskId()
        this.task = task
        facts = if (minimize != null) emptyList() else try { memory?.recall(said) ?: emptyList() } catch (e: Exception) { emptyList() }
        warning = ""
        val started = nowMs()
        screenMs = 0.0
        timing.clear()
        hudSteps = mutableListOf()
        val log = StepLog(id, logDir, logScreenshots, logDir != null, logKeepDays)
        val st = LoopState(log, Limits.from(cfg.limits, clock), m)
        st.kept = Kept.restore(kept)
        frames.reset()
        // Your words are the scope. A resumed task: the original words only, not the recovery note, which names
        // send/delete to forbid repeating them.
        gate.setTask(said)
        log.write(0, "task_start", "message" to task, "action" to mapOf("mode" to m, "platform" to platform, "profile" to cfg.profile))
        hud("thinking", "Starting…")

        fun finish(f: Finish): TaskResult {
            hudStep("", if (f.success) "done" else "failed")
            for ((s, t) in timing) log.write(s, "verify", "timing" to t, "message" to "timing")
            val models = Slots.ranLines(usage, CloudSpeech.takeUses()).ifEmpty { listOf("No model was needed for this one.") }
            log.write(st.step, "task_end", "message" to f.summary, "result" to mapOf("ok" to f.success, "verified" to f.verified),
                "action" to mapOf("status" to f.status, "usage" to usage.summary(), "models" to models, "moments" to times.ms()))
            log.close()
            val summary = if (f.success && f.verified == false) (f.summary + " " + UNCONFIRMED).trim() else f.summary
            when {
                f.status == "done" && f.success -> if (summary.isNotEmpty())
                    hud("done", summary, "auto_hide_ms" to doneHideMs, "reply" to summary.take(600))
                    else hud("done", "Done", "auto_hide_ms" to doneHideMs)
                f.status == "stopped" -> hud("hidden", "Stopped")
                summary.length > 40 -> hud("error", summary, "buttons" to listOf("retry"), "reply" to summary.take(600))
                else -> hud("error", summary, "buttons" to listOf("retry"))
            }
            val timings = timing.map { (s, t) -> mapOf("step" to s.toDouble()) + t }
            return TaskResult(id, f.status, summary, f.success, st.step, usage, log.dir?.path ?: "", st.history.toList(), timings,
                st.chooserSteps, f.verified, f.evidence, models, times.ms(), nowMs() - started, router.waitedMs, screenMs, router.silences)
        }

        if (early != null) {
            st.step = 1
            val did = linkedMapOf<String, Any?>("action" to "open_app", "name" to early.app)
            st.history.add(Step(did, "ok, done while the user was still speaking"))
            hudStep("Opening ${early.app}", "running")
            log.write(1, "action", "action" to did, "result" to mapOf("ok" to true), "message" to "begun while you were speaking")
            if (task.isBlank()) return finish(Finish("done", if (early.changed) "You changed your mind, so I stopped there. ${early.app} stays open"
                else "Opened ${early.app}", true))
        }

        if (minimize != null) {
            betweenSteps(st)?.let { return finish(it) }
            return finish(try { minimizeFront(st, minimize) } catch (_: Exception) {
                Finish("failed", "Could not check the foreground app. Nothing else was opened.", false)
            })
        }

        // A sum is worked out here, without a model and without looking at the screen.
        if (skill == null && early == null && words == task0) Direct.sum(task)?.takeIf { !it.inApp }?.let { return finish(Finish("done", it.answer(), true, true)) }

        var queued = if (m == "act") Fastpath.match(task, platform) else null
        val opened = early?.app ?: ""
        var web = if (m == "act" && queued == null) Search.match(task, opened) else null
        val have = if (m == "act" && queued == null && web == null) try { device.appNames() } catch (e: Exception) { emptyList() } else emptyList()
        if (have.isNotEmpty()) web = Search.match(task, opened, have)
        val first = web?.app ?: if (queued == null && early == null && skill == null && words == task0) Clauses.first(task, have) ?: ""
            else ""                                       // "open Clock and …": the model gets the rest, with Clock already there
        if (first.isNotEmpty()) {                        // then it is looked at again
            queued = listOf(linkedMapOf("action" to "open_app", "name" to first, "reason" to "Opening $first".take(60)))
        }
        val tapped = mutableListOf<String>()
        var direct = web != null
        try {
            while (true) {
                betweenSteps(st)?.let { return finish(it) }
                st.turn++
                val notes = control.takeSteering()
                for (n in notes) {
                    gate.widen(n)                 // your remarks are your words: they can ask for more
                    if (m == "act" && Fastpath.whileBusy(n, platform) == "now")       // "go back": no model needed
                        queued = queued.orEmpty().filter { it["action"] != "done" } + Fastpath.match(n, platform).orEmpty()
                            .filter { it["action"] != "done" }.map { it + ("reason" to "${it["reason"]}, as you said") }
                    else st.steering.add(n)
                }
                var (obs, captureMs) = observe(st)
                val wanted = web
                if (direct && wanted != null) {
                    direct = false
                    if (notes.isEmpty()) searchDirectly(st, wanted, early?.app ?: "", obs)?.let { return finish(it) }
                }
                var find: List<Map<String, Any?>>? = null
                if (wanted != null && queued == null) {
                    if (notes.isEmpty() && DIDNT.none { st.history.lastOrNull()?.outcome?.startsWith(it) == true }) {
                        val target = if (opened.isNotEmpty() && wanted.app.isEmpty()) wanted.copy(app = opened) else wanted
                        val got = findSearch(st, target, tapped, obs, captureMs, first.isNotEmpty() || early != null)
                        find = got.first; obs = got.second; captureMs = got.third
                    }
                    if (find == null || find.last()["action"] == "done") web = null
                }
                val out: Any? = if (find != null && web != null) {     // a press on the way to the search field
                    val on = (find[0]["target"].asMap()!!["element"] as Number).toInt()
                    tapped += obs.element(on)?.label() ?: ""
                    model = "local fast path"
                    log.write(st.step + 1, "model", "message" to "fast path", "action" to mapOf("actions" to find))
                    runBatch(st, obs, captureMs, find.map { it to false }.iterator(), null, trusted = true)
                } else if (find != null) {
                    model = "local fast path"
                    log.write(st.step + 1, "model", "message" to "fast path", "action" to mapOf("actions" to find))
                    runBatch(st, obs, captureMs, find.map { it to false }.iterator(), null)
                } else if (queued != null) {
                    val batch = queued
                    queued = null
                    model = "local fast path"
                    log.write(st.step + 1, "model", "message" to "fast path", "action" to mapOf("actions" to batch))
                    runBatch(st, obs, captureMs, batch.map { (if (it["action"] == "done") it + ("_local" to true) else it) to false }.iterator(), null, trusted = true)
                } else {
                    val ask = chooserQuestion(st, obs)
                    if (ask != null && beside()) plannerTurn(st, obs, captureMs, ask)
                    else {
                        val c = if (ask != null) chooserTurn(st, obs, captureMs, ask) else Plan
                        if (c === Plan) plannerTurn(st, obs, captureMs) else c
                    }
                }
                if (out is Finish) return finish(out)
            }
        } catch (e: Exception) {
            log.write(st.step, "error", "message" to "${e.javaClass.simpleName}: ${e.message}")
            return finish(Finish("error", "Internal error: ${e.message}", false))
        }
    }

    /**
     * A program on your computer decides and this phone does: no model. [who] is its name on the pill. Each step passes the same gate as
     * a model's, and what it would ask you about it asks here. Returns when you stop it, or its time is over (control.stop).
     */
    fun serve(who: String, wishes: java.util.concurrent.LinkedBlockingQueue<Wish>, own: String = ""): TaskResult {
        said = who
        gate.setTask(null)                     // nobody's words allow anything in advance: whatever leaves a mark is asked
        val log = StepLog(StepLog.newTaskId(), logDir, logScreenshots, logDir != null, logKeepDays)
        val st = LoopState(log, Limits.from(cfg.limits, clock), "act")
        control.onChange = { wishes.offer(Wish.WAKE) }
        try {
            while (!control.stopped) {
                hudSteps.clear()
                if (control.paused) hud("paused", "$who waits while you use the phone", "buttons" to listOf("resume", "stop"))
                else hud("acting", "$who can see and use this phone")
                val w = wishes.take()
                if (w === Wish.WAKE || control.stopped) continue
                w.tell(try { grant(st, w, own) } catch (e: Exception) { Did(0, "the phone had a problem: ${e.javaClass.simpleName}") })
            }
        } finally {
            control.onChange = null
            generateSequence { wishes.poll() }.forEach { if (it !== Wish.WAKE) it.tell(Did(0, "the user ended it on the phone")) }
            log.close()
        }
        return TaskResult("", "stopped", "", false, st.step, usage)
    }

    private fun grant(st: LoopState, w: Wish, own: String): Did {
        if (control.paused) return Did(0, PAUSED)
        st.closed.clear(); st.failures = 0; st.noChange = null; st.pendingVerify = null
        var seen = w.seen
        var done = 0
        fun end(why: String, obs: Observation? = null) = Did(done, why, screen = obs?.takeIf { !leftOut(it, own) })
        for (raw in w.steps) {
            if (control.paused) return end(PAUSED)
            if (control.stopped) return end("the user ended it on the phone")
            if (w.cancelled()) return end("it was cancelled")
            var action: Map<String, Any?> = try { Parse.normalise(raw, platform) } catch (e: ParseError) { return end("invalid: ${e.message}") }
            val name = action["action"] as String
            if (name !in HANDS) return end("“$name” isn't something a program can do here")
            if (name == "wait") { control.sleep((action.num("ms") ?: 500.0) / 1000); done++; continue }
            val (obs, _) = observe(st)
            if (name !in ELSEWHERE && leftOut(obs, own)) return end(NOT_SHARED)
            val there = name == "type" && "target" !in action && done > 0                     // where its own step put the keyboard
            if (name !in ELSEWHERE && !there) {
                val (found, why) = Again.find(action, seen ?: return end("another screen came up. Look again", obs), obs)
                action = found ?: return end((Again.WHY[why] ?: "the screen changed") + ". Look again", obs)
            }
            st.step++
            val before = st.history.size
            val out = execute(st, action, true, obs)
            if (control.stopped) return end("the user ended it on the phone")
            if (out is Finish) return end(if (out.status == "cancelled") "the user said no to it on the phone" else "the user has to do this on the phone")
            if (control.paused) return end(PAUSED)
            val said = st.history.drop(before).joinToString("; ") { it.outcome }
            if (!said.startsWith("ok")) return end(said.removePrefix("failed: ").ifEmpty { "it didn't work" }, observe(st).first)
            done++
            if (name in ELSEWHERE) seen = null
        }
        var (now, _) = observe(st)
        if (w.steps.isNotEmpty() && st.noChange != null) {          // slow apps show it only now
            control.sleep(0.4)
            now = observe(st).first
        }
        return if (leftOut(now, own)) Did(done, if (w.steps.isEmpty()) NOT_SHARED else "", st.noChange == null) else Did(done, "", st.noChange == null, now)
    }

    /** Never shown to a program, whatever you allow: Jester itself, apps for passwords or money, and those you blocked. */
    private fun leftOut(obs: Observation, own: String): Boolean {
        if (own.isNotEmpty() && obs.app == own) return true
        val words = Spec.loadJson("agents.json")
        val where = "${obs.app} ${runCatching { device.appName(obs.app) }.getOrNull().orEmpty()} ${obs.windowTitle}".lowercase()
        return (words.strings("vaults") + words.strings("vault_titles") + cfg.safety.strings("blocked_apps")).any { it.isNotBlank() && it.lowercase() in where }
    }

    /**
     * Hand the words to the app itself, where the phone can: the results open at once. Null: nothing was done, and the search field on the
     * screen is used. The safety rules are those for opening the app and for typing the words into it; what they don't simply allow is
     * left to that way too, which asks you or refuses.
     */
    private fun searchDirectly(st: LoopState, w: Search.Wanted, opened: String, obs: Observation): Finish? {
        val app = w.app.ifEmpty { w.inside }.ifEmpty { opened }.ifEmpty { if (Search.isBrowser(obs.app)) obs.app else "browser" }      // "browser": the one you use
        if (gate.orders.isNotEmpty() || Privacy.MARK in w.query || (app == "browser" && gate.blocks)) return null
        val text = "Searching ${w.inside.ifEmpty { "the web" }}".take(60)
        val opening = linkedMapOf<String, Any?>("action" to "open_app", "name" to app, "search" to w.query, "reason" to text)
        val there = Observation(platform, 0, 0, app = app)
        if (listOf(opening to obs, opening to there, mapOf("action" to "type", "text" to w.query, "submit" to true) to there)
                .any { (a, o) -> gate.evaluate(a, o).decision != "allow" }) return null
        hudStep(text, "running")
        hud("acting", text)
        control.waitHold()
        if (control.stopped || control.paused || control.disturbed) return null
        val t0 = nowMs()
        val result = try { device.search(app, w.query, w.inside) } catch (e: Exception) { null }       // the screen is still there
        if (result?.ok != true) return null
        st.step++
        model = "local fast path"
        times.mark("act", t0)
        time(st.step, "action_ms", nowMs() - t0)
        st.log.write(st.step, "action", "action" to opening, "result" to mapOf("ok" to true), "message" to "fast path")
        st.history += Step(opening, "ok")
        try { onCheckpoint?.invoke(st.step, text, "") } catch (e: Exception) { /* a full disk must not stop the task */ }
        return Finish("done", Search.summary(w), true)
    }

    /** The next step to the search field. An app that was just opened gets a moment to load; then the model takes over. */
    private fun findSearch(st: LoopState, w: Search.Wanted, tapped: List<String>, obs0: Observation, ms0: Double, opened: Boolean):
        Triple<List<Map<String, Any?>>?, Observation, Double> {
        var obs = obs0
        var ms = ms0
        val began = nowMs()
        var since = began
        var there = false
        while (true) {
            val front = Search.inFront(w, obs, device.appName(obs.app))
            val now = nowMs()
            if (front && !there) { there = true; since = now }
            if (front) Search.look(w, obs, tapped)?.let { return Triple(it, obs, ms) }
            if (!opened || now - since > 1000 * (if (front) Search.fieldWaitS else Search.appWaitS) || now - began > 2000 * Search.appWaitS ||
                control.paused || control.disturbed || !control.sleep(0.1)) return Triple(null, obs, ms)
            val o = observe(st)
            obs = o.first; ms = o.second
        }
    }

    // ------------------------------------------------------------------ checking the result

    /**
     * The model says it's done and names something now on the screen ("evidence"): look for it. Same rules as
     * Python's Agent._verify_done. True: it's there. False: it isn't, even after one more turn. Null: nothing to
     * check (no evidence given, nothing was done, or a screen with no readable text), which costs nothing extra.
     * [retry] is called when the model should get that extra turn.
     */
    private fun verifyDone(st: LoopState, action: Map<String, Any?>, retry: () -> Unit): Boolean? {
        val acted = st.history.any { s ->
            Spec.actions().map(s.action.str("action")).str("kind") == "act" &&
                (DIDNT + "screenshot").none { s.outcome.startsWith(it) }
        }
        var evidence = action.str("evidence").trim().split(Regex("\\s+")).joinToString(" ")
        fun sendBack(why: String): Boolean {
            if (st.verifyRetries++ < 1) {
                st.history += Step(action, "$why. Check what is missing and do it, or finish again with evidence that is visible" +
                    if (st.doneOk.isEmpty()) "" else AGAIN)
                st.forceImage = true
                retry()
            }
            return false
        }
        val last = st.history.lastOrNull { Spec.actions().map(it.action.str("action")).str("kind") == "act" }
        if (evidence.isEmpty() && last != null && (DIDNT + "typed, but").any { last.outcome.startsWith(it) })
            return sendBack("not finished: your last step didn't work (${last.outcome.take(120)})")
        if (!acted) return null
        val missing = if (st.doneOk.isNotEmpty() || earlier.any { truthy(it["approved"]) } || st.history.any { "did this step themselves" in it.outcome }) emptySet()
            else gate.toldTo()
        if (missing.isNotEmpty()) {
            val what = missing.sorted().joinToString(" and ") { mapOf("send" to "send it", "delete" to "delete it", "purchase" to "buy it").getValue(it) }
            st.log.write(st.step, "verify", "result" to mapOf("ok" to false, "changed" to false), "message" to "done check: no step did this: $what")
            return sendBack("not finished: you were told to $what, and no step has done that")
        }
        val weighty = st.doneOk.isNotEmpty()        // something was sent, bought, deleted …: worth a look
        if (evidence.isEmpty()) {
            if (st.verifyRetries < 1 && !skill?.str("check").isNullOrEmpty()) return sendBack(Skills.rules().str("check_missing"))
            if (!weighty) return null
            val still = try { st.noChange?.let { !changed(it.third, device.observe(), frames.threshold) } ?: true } catch (e: Exception) { true }
            return if (last?.outcome?.startsWith(NOTHING) == true && still) sendBack("not finished: nothing on the screen changed after your last step")
            else false                              // it is said that nobody could confirm it
        }
        val obs = try {      // as the model saw it: its evidence may quote “[hidden code]”
            Privacy.cleanScreen(device.observe(), cfg.observation["hide_sensitive"] as? Boolean ?: true)
        } catch (e: Exception) { return null }
        if (obs.elements.isEmpty() && obs.windowTitle.isEmpty()) return null
        val texts = listOf(obs.windowTitle, obs.app) + obs.elements.flatMap { listOf(it.name, it.value, it.description) }
        val said = fold(texts.filter { it.isNotEmpty() }.joinToString(" "))
        var found = fold(evidence) in said
        if (!found) LISTED.matchEntire(evidence)?.takeIf { m -> obs.elements.any { it.role == m.groupValues[1] } }?.let {
            evidence = it.groupValues[2] // it copied the line as it got it: tab "Mail" (selected)
            found = fold(evidence) in said
        }
        st.log.write(st.step, "verify", "result" to mapOf("ok" to found, "changed" to found),
            "message" to "done check: ${if (found) "found" else "not found"} ${pyRepr(evidence.take(80))}")
        if (!found) return sendBack("not finished: “${evidence.take(60)}” is not on the screen now")
        if (fold(evidence) in st.startText.orEmpty()) {     // there before anything was done, so it shows nothing
            return if (!weighty) null
            else sendBack("not finished: “${evidence.take(60)}” was already on the screen before you began, so it doesn't show that it worked")
        }
        val now = saidThere(obs)
        if (newSince(evidence, if (weighty) st.beforeWeighty else st.before, now)) return true
        if (!weighty) {                          // what you asked to have filled in stands in its box
            val typed = st.history.any { it.action.str("action") == "type" && fold(evidence) in fold(it.action.str("text")) }
            return if (typed && fold(evidence) in now.second) true else null
        }
        st.log.write(st.step, "verify", "result" to mapOf("ok" to false, "changed" to false), "message" to "done check: it was there before the last step")
        return sendBack("not finished: “${evidence.take(60)}” was already there before your last step, so it doesn't show that it worked")
    }

    /** (everything the screen says, what stands in its text boxes). A box is where Jester types: words in it show that they were typed, not sent. */
    private fun saidThere(obs: Observation): Pair<String, String> {
        val (boxes, others) = obs.elements.partition { it.editable }
        fun all(t: List<String>) = fold(t.filter { it.isNotEmpty() }.joinToString(" \n "))
        return all(listOf(obs.windowTitle, obs.app) + obs.elements.flatMap { listOf(it.name, it.description) } + others.map { it.value }) to all(boxes.map { it.value })
    }

    /** It is said now and wasn't before, or it is there more often (a second "Sent"). */
    private fun newSince(evidence: String, before: Pair<String, String>?, now: Pair<String, String>): Boolean {
        val e = fold(evidence)
        return before == null || now.first.windowed(maxOf(1, e.length)).count { it == e } > before.first.windowed(maxOf(1, e.length)).count { it == e }
    }

    /** Lower-case, quotes unified, punctuation and spacing collapsed. Combining marks (Hindi vowels) stay. */
    private fun fold(text: String): String =
        text.lowercase().replace(Regex("[’‘]"), "'").replace(Regex("[^\\p{L}\\p{M}\\p{N}_']+"), " ").trim()

    // ------------------------------------------------------------------ per-turn pieces

    private fun minimizeFront(st: LoopState, targets: Set<String>): Finish {
        model = "Local Android command"
        val front = device.front()?.takeIf { it.app.isNotBlank() }
            ?: return Finish("failed", "Cannot identify the app in front.", false)
        val label = device.appName(front.app).orEmpty()
        if (!Minimize.matches(targets, front.app, label))
            return Finish("failed", "That app isn't in front. Nothing was opened.", false)
        val action = mapOf("action" to "home", "reason" to "Minimizing the foreground app")
        val where = "${front.app} ${front.windowTitle} $label"
        if (cfg.safety.strings("blocked_apps").any { it.isNotBlank() && where.contains(it, ignoreCase = true) } ||
            gate.evaluate(action, front).decision != "allow") return Finish("failed", "Blocked by your app settings.", false)
        control.waitHold()
        val current = device.front()
        if (current?.app != front.app || current.windowTitle != front.windowTitle || control.disturbed || control.paused)
            return Finish("stopped", "The task or foreground app changed.", false)
        val t0 = nowMs()
        times.mark("act", t0)
        val result = device.perform(action, emptyMap())
        st.step++
        time(st.step, "action_ms", nowMs() - t0)
        st.log.write(st.step, "action", "action" to action, "result" to mapOf("ok" to result.ok), "message" to "local minimize")
        if (!result.ok) return Finish("failed", result.error.ifBlank { "Android refused Home." }, false)
        val message = if (targets.size > 1) "Sent only the foreground app to the background." else "Sent the foreground app to the background."
        return Finish("done", message, true)
    }

    private fun betweenSteps(st: LoopState): Finish? {
        if (control.stopped) return Finish("stopped", "Stopped by you", false)
        if (control.paused) {
            hud("paused", control.pauseReason, "buttons" to listOf("resume", "stop"))
            st.log.write(st.step, "user", "message" to "paused: ${control.pauseReason}")
            while (control.paused && !control.stopped) control.sleep(0.1)
            if (control.stopped) return Finish("stopped", "Stopped by you", false)
            st.forceImage = true
            st.noChange = null
            st.history += Step(mapOf("action" to "wait", "reason" to "user took over"), "the user used the device; re-check the screen")
        }
        st.limits.exceeded(st.step, usage, st.failures)?.let { return Finish("limit", "Stopped: $it", false) }
        st.low = st.limits.nearly(st.step, usage, st.turn)
        return null
    }

    private fun observe(st: LoopState): Pair<Observation, Double> {
        val t0 = nowMs()
        var obs = device.observe()
        val captureMs = nowMs() - t0
        screenMs += captureMs
        obs.image?.let { img ->
            var (changed, h) = frames.check(img)
            // Small changes can slip under the image hash; the tree catches them.
            if (!changed && st.lastSentSig != null) changed = st.lastSentSig != (obs.app to sig(obs))
            obs.frameHash = h
            obs.changed = changed
        }
        if (st.startText == null) st.startText = fold((listOf(obs.windowTitle) + obs.elements.flatMap { listOf(it.name, it.value, it.description) })
            .filter { it.isNotEmpty() }.joinToString(" "))
        st.misread = false
        val pv = st.pendingVerify
        val prev = st.prevObs
        val late = st.noChange
        if (pv != null && prev != null) {
            val (vstep, actedAt) = pv
            val t1 = nowMs()
            val moved = changed(prev, obs, frames.threshold) || hasTheKeyboard(st.lastAction, prev, obs)
            st.noChange = null
            if (moved) st.failures = 0
            else {
                st.noChange = Triple(vstep, st.history.last(), prev)
                st.history.last().outcome = NOTHING + if (vstep == st.okStep) ONCE else ""
                st.failures++
                st.forceImage = st.forceImage || obs.changed || st.lastSentSig == null
            }
            time(vstep, "verify_ms", (t0 - actedAt) + (nowMs() - t1))
            st.log.write(vstep, "verify", "result" to mapOf("ok" to moved, "changed" to moved))
            st.pendingVerify = null
            if (moved) misread(st.lastAction, prev, obs).let { if (it.isNotEmpty()) noteMisread(st, it) }
        } else if (late != null && changed(late.third, obs, frames.threshold)) {
            // Slow apps show it only now. Left at "no visible change", the model would do it again or undo it.
            late.second.outcome = "worked, a moment later"
            st.failures = 0
            st.noChange = null
            st.log.write(late.first, "verify", "result" to mapOf("ok" to true, "changed" to true), "message" to "late")
        }
        obs = Privacy.cleanScreen(obs, cfg.observation["hide_sensitive"] as? Boolean ?: true)      // before any model sees it
        for ((el, marker) in Injection.scan(obs)) {
            st.log.write(st.step, "observe", "message" to "possible injection in [${el.id}]: ${pyRepr(marker)}")
            if (gate.orders.isEmpty()) gate.orders = marker
        }
        val shot = st.log.screenshot(st.step + 1, obs.image)
        st.log.write(st.step + 1, "observe", "screenshot" to shot, "message" to "${obs.elements.size} elements, app=${obs.app.ifEmpty { "?" }}")
        st.prevObs = obs
        return obs to captureMs
    }

    private fun wantImage(st: LoopState, obs: Observation, info: ModelInfo): Boolean {
        if (!info.vision || obs.image == null) return false
        return when (cfg.observation.str("send_image", "auto")) {
            "never" -> false
            "always" -> true
            "on_change" -> st.forceImage || obs.changed || obs.elements.isEmpty()
            else -> st.forceImage || st.look || !obs.a11yAvailable || actionable(obs) < 2
        }
    }

    private fun encodeFor(info: ModelInfo, obs: Observation): EncodedImage {
        val edge = info.maxImageEdge ?: (cfg.observation.num("max_edge") ?: 1280.0).toInt()
        return obs.image!!.encode(edge, cfg.observation.str("format", "jpeg"), (cfg.observation.num("quality") ?: 70.0).toInt())
    }

    // ------------------------------------------------------------------ chooser (decision model)

    /** Only plain "what to tap next" steps go to the decision model; anything unusual goes to the planner. */
    private fun chooserReady(st: LoopState, obs: Observation): Boolean =
        st.mode == "act" && router.firstAvailable("chooser") != null && !router.resting("chooser") &&
            st.history.isNotEmpty() &&                 // the planner reads the task and makes the plan first
            st.failures == 0 && !st.look && st.steering.isEmpty() && (st.lowTold || st.low.isEmpty()) &&
            st.chooserStreak < chooserMaxStreak &&
            obs.a11yAvailable && actionable(obs) >= 2

    private fun chooserImage(st: LoopState, obs: Observation): Boolean {
        if (obs.image == null) return false
        return when (cfg.observation.str("send_image", "auto")) {
            "never" -> false
            "always" -> true
            "on_change" -> obs.changed
            else -> st.forceImage || actionable(obs) < 4
        }
    }

    /** What the decision model is asked: the role that answers, the state, the questions and the elements behind the keys. */
    private class Question(val role: String, val state: Any, val questions: Map<String, Any?>, val options: Map<String, Element>)

    /** What the decision model is asked about this screen. Null: the planner takes this turn. */
    private fun chooserQuestion(st: LoopState, obs: Observation): Question? {
        if (!chooserReady(st, obs)) return null
        val opts = Chooser.options(obs)
        if (opts.size < 2) return null
        val text = Chooser.stateText(task, platform, obs, st.history.toList(), st.plan,
            (cfg.observation.num("max_elements") ?: 150.0).toInt(), listOf(wishes, Prompts.appRule(appRules, obs)).filter { it.isNotEmpty() }.joinToString("\n"))
        var state: Any = text
        var role = "chooser"
        if (chooserImage(st, obs)) {
            if (router.firstAvailable("chooser_vision") != null) role = "chooser_vision"
            val frame = obs.image!!.encode(minOf(1280, (cfg.observation.num("max_edge") ?: 1280.0).toInt()), "jpeg",
                (cfg.observation.num("quality") ?: 70.0).toInt())
            state = listOf(text, mapOf("type" to "image_url", "image_url" to mapOf("url" to "data:${frame.mime};base64,${frame.base64}")))
        }
        return Question(role, state, Chooser.questions(opts, obs, st.history.isNotEmpty()), opts)
    }

    /** Ask the planner at the same moment? Most answers of the decision model are "not a tap", and then the planner's is already on its
     *  way. Not with a planner on your own computer or a free one, whose requests are counted. */
    private fun beside(): Boolean {
        val info = router.firstAvailable("planner") ?: return false
        val quick = router.firstAvailable("chooser") ?: return false
        return cfg.planner["side_by_side"] as? Boolean ?: true && cfg.planner["stream"] as? Boolean ?: true && info.promptStyle == "json" &&
            router.costs(info) && !truthy(cfg.providers[quick.provider]?.get("local"))
    }

    /** Ask the decision model which element to tap. Returns [Plan] to hand the turn to the planner. */
    private fun chooserTurn(st: LoopState, obs: Observation, captureMs: Double, ask: Question): Any? {
        hud("thinking", "Looking…")
        val tReq = nowMs()
        val routed = try {
            router.decide(ask.role, ask.state, ask.questions, cancel = disturbed, timeoutS = CHOOSER_S)
        } catch (e: Cancelled) {
            return null
        } catch (e: Exception) { // a failed chooser is never a failed task: the planner takes over
            chooserFailed(st, e)
            return Plan
        }
        @Suppress("UNCHECKED_CAST") val pick = chooserPick(st, obs, ask, routed) as? Map<String, Any?> ?: return Plan
        return takePick(st, obs, captureMs, pick, tReq)
    }

    private fun chooserFailed(st: LoopState, e: Exception) =
        st.log.write(st.step, "error", "message" to Redact.apply("chooser: ${e.javaClass.simpleName}: ${e.message}").take(300))

    /** The tap it is sure of; [Plan]: the planner decides; [Look]: the last step seems to have failed, so the planner has to look. */
    private fun chooserPick(st: LoopState, obs: Observation, ask: Question, routed: RoutedDecision): Any {
        val d = routed.decision
        model = routed.info.ref
        logModel(st, "chooser", ModelResponse(Json.write(d.answers).take(2000), d.provider, d.model, d.usage, d.latencyMs, d.servedBy),
            routed.costUsd, null)
        val v = Chooser.read(d, ask.options)
        if (v.worked != null && v.worked < 0.4 && v.workedConf >= chooserConf) {
            val last = st.history.last()
            if (last.outcome == "" || last.outcome == "ok") last.outcome = "the screen suggests this did not work"
            st.forceImage = true
            return Look
        }
        if (v.done != null && v.done >= 0.6 && v.doneConf >= chooserConf) return Plan // only the planner finishes a task
        val eid = v.element ?: return Plan
        if (v.confidence < chooserConf) return Plan
        val el = ask.options.values.first { it.id == eid }
        if (el.role to el.label() == st.chooserLast) return Plan // the same pick twice in a row: let the planner look
        val verb = if (platform == "android") "tap" else "click"
        val action = linkedMapOf<String, Any?>("action" to verb, "target" to mapOf("element" to el.id.toLong()),
            "reason" to "${verb.replaceFirstChar { it.uppercase() }} ${Chooser.label(el)}")
        // The rule-based gate stays in charge: a pick it would stop, hand over or ask about goes to the planner,
        // so a decision model never proposes, let alone approves, a risky step.
        if (gate.evaluate(action, obs).decision != "allow") {
            st.log.write(st.step, "gate", "message" to "chooser pick needs a check; planner decides")
            return Plan
        }
        return action
    }

    private fun takePick(st: LoopState, obs: Observation, captureMs: Double, action: Map<String, Any?>, tReq: Double): Any? {
        val el = obs.elements.first { it.id.toLong() == action.map("target")["element"] }
        st.chooserStreak++
        st.chooserSteps++
        st.chooserLast = el.role to el.label()
        return runBatch(st, obs, captureMs, listOf<Pair<Map<String, Any?>, Boolean>>(action to false).iterator(),
            mapOf("t_req" to tReq, "ttft" to null))
    }

    /** [ask]: put this to the decision model at the same moment. A tap it is sure of before the planner begins is taken. */
    private fun plannerTurn(st: LoopState, obs: Observation, captureMs: Double, ask: Question? = null): Finish? {
        val streak = st.chooserStreak; val chosen = st.chooserLast; val force = st.forceImage; val saw = st.sawImage
        val sentSig = st.lastSentSig; val sentSize = st.lastImageSize; val sentHash = frames.lastHash
        st.chooserStreak = 0
        if (ask == null) st.chooserLast = null         // else its last tap is still needed: the same one twice in a row isn't taken
        var info = router.firstAvailable("planner") ?: return Finish("error", "No model available. Add a key in Settings.", false)
        val sendImage = wantImage(st, obs, info)
        val ctx = PromptContext(task, platform, obs, st.history.toList(), st.plan, st.steering.toList(), st.mode, sendImage,
            (cfg.observation.num("max_elements") ?: 150.0).toInt(), maxBatch = maxBatch, memory = facts, skill = skill,
            thoughts = st.thoughts, kept = st.kept, wishes = wishes, appRules = appRules, ownPrompts = cfg.prompts, low = st.low)
        if (info.promptStyle == "mini") return miniTurn(st, obs, captureMs, info, ctx)
        val images = mutableListOf<ModelImage>()
        if (sendImage) {
            val frame = encodeFor(info, obs)
            images += ModelImage(frame.base64, frame.mime, frame.width, frame.height)
            st.lastImageSize = frame.width to frame.height
            frames.markSent(obs.frameHash)
            st.lastSentSig = obs.app to sig(obs)
        }
        st.forceImage = false
        st.sawImage = sendImage
        st.look = false
        val messages = messages(info.promptStyle, ctx, images)
        model = info.ref
        hud("thinking", "Thinking…")
        val tReq = nowMs()
        val stream = (cfg.planner["stream"] as? Boolean ?: true) && info.promptStyle == "json"
        var routed: RoutedResponse? = null
        var rs: RoutedStream? = null
        val asked = ask?.let { router.decideBeside(it.role, it.state, it.questions, CHOOSER_S) }
        /** The decision model's answer, once: a tap, [Look], or null (it has none, or passes). */
        val quick: (() -> Any?)? = asked?.let { a -> {
            when (val got = a.getAndSet(null)) {
                is RoutedDecision -> chooserPick(st, obs, ask, got).takeIf { it !== Plan }
                is Exception -> { chooserFailed(st, got); null }
                else -> null
            }
        } }
        try {
            if (stream) {
                rs = router.stream("planner", messages, maxTokens = 900, jsonMode = true, cancel = disturbed, quick = quick)
                info = rs.info
            } else {
                routed = router.complete("planner", messages, maxTokens = 900, jsonMode = info.promptStyle == "json", cancel = disturbed)
                info = routed.info
            }
        } catch (e: Cancelled) {
            return null
        } catch (e: Overtaken) {                       // as if the planner hadn't been asked: its answer is not read
            st.chooserStreak = streak; st.chooserLast = chosen; st.sawImage = saw
            st.lastSentSig = sentSig; st.lastImageSize = sentSize; frames.lastHash = sentHash
            @Suppress("UNCHECKED_CAST") val tap = e.by as? Map<String, Any?> ?: return plannerTurn(st, obs, captureMs)
            st.forceImage = force
            return takePick(st, obs, captureMs, tap, tReq) as? Finish
        } catch (e: BudgetExceeded) {
            st.log.write(st.step, "error", "message" to e.message)
            return Finish("limit", "Stopped at the spending limit: " + (e.message ?: "").take(200), false)
        } catch (e: AllProvidersFailed) {
            st.log.write(st.step, "error", "message" to e.message)
            if (e.waitS == null || e.waitS > 35 || st.waits >= modelWaits.size)
                return Finish("error", "All models failed: " + (e.message ?: "").take(150), false)
            val wait = maxOf(e.waitS, modelWaits[st.waits++])      // a busy model or a dropped connection: nothing was done yet
            st.forceImage = st.sawImage
            hud("thinking", "The model doesn't answer. Trying again in ${Math.round(wait)} s")
            control.sleep(wait)
            return null
        }
        st.waits = 0
        st.chooserLast = null
        model = info.ref
        val size = st.lastImageSize ?: (obs.width to obs.height)
        st.lowTold = st.low.isNotEmpty()
        if (st.steering.isNotEmpty()) st.steering = mutableListOf()

        if (routed != null) {
            val resp = routed.response
            logModel(st, "planner", resp, routed.costUsd, null)
            val items = parseComplete(st, obs, resp.text, info, size) ?: return null
            return runBatch(st, obs, captureMs, items.iterator(), mapOf("t_req" to tReq, "ttft" to resp.latencyMs)) as? Finish
        }

        val s = rs!!
        val parser = BatchStreamParser()
        var logged = false
        var noted: Batch? = Batch(emptyList())        // what was remembered of this reply so far; null: all of it
        val actions = iterator<Pair<Map<String, Any?>, Boolean>> {
            try {
                for (delta in s) for (raw in parser.feed(delta)) {
                    parser.head?.let { remember(st, obs, it); noted = it; parser.head = null }  // the batch may end before the reply does
                    yield(raw to false)
                }
            } catch (e: Cancelled) {
                return@iterator
            } catch (e: ProviderError) {
                st.log.write(st.step, "error", "message" to "stream: ${e.message}")
                if (parser.emitted == 0) {
                    st.failures++
                    st.history += Step(mapOf("action" to "invalid"), "the model connection failed")
                    return@iterator
                }
            }
            s.response?.let { logModel(st, "planner", it, s.costUsd, s.ttftMs); logged = true }
            val rest = try { parser.finish() } catch (e: ParseError) {
                if (parser.emitted == 0) {
                    st.failures++
                    st.history += Step(mapOf("action" to "invalid"), "your reply was invalid: ${e.message}".take(300))
                    st.log.write(st.step, "error", "message" to "parse: ${e.message}")
                }
                return@iterator
            }
            remember(st, obs, rest, noted)
            noted = null
            for (raw in rest.actions) yield(raw to false)
        }
        try {
            return runBatch(st, obs, captureMs, actions, mapOf("t_req" to tReq, "ttft" to s.ttftMs)) as? Finish
        } finally {
            s.close(abort = control.stopped)
            if (!logged) s.response?.let { logModel(st, "planner", it, s.costUsd, s.ttftMs) }
            val last = s.response?.text.orEmpty()
            if (noted != null && last.isNotEmpty())      // its last words, after the actions
                try { remember(st, obs, Batches.parse(last), noted) } catch (e: ParseError) { /* cut off */ }
        }
    }

    private fun remember(st: LoopState, obs: Observation, b: Batch, noted: Batch? = null) {
        st.remember(b, noted)
        if (!truthy(b.facts) || truthy(noted?.facts)) return
        val now = Kept.add(st.kept, b.facts, listOf(obs.windowTitle) + obs.elements.flatMap { listOf(it.name, it.value, it.description) } +
            task + st.history.map { it.outcome })
        if (now == st.kept) return
        st.kept = now
        try { onKept?.invoke(now) } catch (e: Exception) { /* a full disk must not stop the task */ }
    }

    /** A turn of a model on the phone: a few short questions instead of one long one (Mini). */
    private fun miniTurn(st: LoopState, obs: Observation, captureMs: Double, info: ModelInfo, ctx: PromptContext): Finish? {
        model = info.ref
        hud("thinking", "Thinking on this phone…")
        val tReq = nowMs()
        val m = phoneSpec.list("models").mapNotNull { it.asMap() }.firstOrNull { it.str("id") == info.model }?.let { PhoneModel(it) }
            ?: return Finish("error", "There is no such model on this phone.", false)
        st.forceImage = false; st.sawImage = false; st.look = false
        val action = try {
            Mini(phoneSpec, m) { system, user, schema, most ->
                val r = router.complete("planner", listOf(Message("system", system), Message("user", user)), maxTokens = most, jsonMode = schema != null,
                    cancel = disturbed, temperature = 0.0, schema = schema)
                logModel(st, "planner", r.response, r.costUsd, null)
                r.response.text
            }.next(ctx, first = st.history.isEmpty() && earlier.isEmpty() && skill == null)
        } catch (e: Cancelled) {
            return null
        } catch (e: BudgetExceeded) {
            return Finish("limit", "Stopped at the spending limit: " + (e.message ?: "").take(200), false)
        } catch (e: AllProvidersFailed) {
            st.log.write(st.step, "error", "message" to e.message)
            return Finish("error", (e.message ?: "").substringAfter("${info.ref}: ").removeSuffix(")").ifEmpty { "The model on this phone stopped." }.take(250), false)
        } catch (e: ParseError) {
            st.failures++
            st.history += Step(mapOf("action" to "invalid"), "your reply was invalid: ${e.message}".take(300))
            st.log.write(st.step, "error", "message" to "parse: ${e.message}")
            return null
        }
        if (st.steering.isNotEmpty()) st.steering = mutableListOf()
        return runBatch(st, obs, captureMs, listOf(action to false).iterator(), mapOf("t_req" to tReq, "ttft" to null)) as? Finish
    }

    private fun parseComplete(st: LoopState, obs: Observation, text: String, info: ModelInfo, size: Pair<Int, Int>): List<Pair<Map<String, Any?>, Boolean>>? =
        try {
            if (info.promptStyle == "json") {
                val b = Batches.parse(text)
                remember(st, obs, b)
                b.actions.map { it to false }
            } else {
                listOf(Parse.parseAction(text, platform, info.promptStyle, info.coords, size) to true)
            }
        } catch (e: ParseError) {
            st.failures++
            st.history += Step(mapOf("action" to "invalid"), "your reply was invalid: ${e.message}".take(300))
            st.log.write(st.step, "error", "message" to "parse: ${e.message}")
            null
        }

    private fun logModel(st: LoopState, role: String, resp: ModelResponse, cost: Double?, ttft: Double?) {
        if (resp.servedBy != null) model = "${resp.provider}:${resp.model} via ${resp.servedBy}"
        st.log.write(st.step + 1, "model", "model" to mapOf("provider" to resp.provider, "model" to resp.model, "role" to role,
            "served_by" to resp.servedBy, "tokens_in" to resp.usage.tokensIn, "tokens_out" to resp.usage.tokensOut, "cost_usd" to cost,
            "latency_ms" to pyRound(resp.latencyMs, 1), "ttft_ms" to ttft?.let { pyRound(it, 1) }),
            "message" to resp.text.take(2000))
        checkCost()
    }

    // ------------------------------------------------------------------ batches

    private fun runBatch(st: LoopState, obs: Observation, captureMs0: Double, items: Iterator<Pair<Map<String, Any?>, Boolean>>,
                         timing: Map<String, Double?>?, trusted: Boolean = false): Any? {
        val batchObs = obs
        var cur = obs
        var captureMs = captureMs0
        var tPrevEnd = timing?.get("t_req") ?: nowMs()
        var first = true
        var count = 0
        while (items.hasNext()) {
            var (raw, normalised) = items.next()
            val tReady = nowMs()
            if (control.disturbed && !control.stopped) break       // you said something meanwhile: that comes first
            if (timing != null && count >= maxBatch) {
                st.log.write(st.step, "error", "message" to "batch longer than $maxBatch; rest dropped")
                break
            }
            if (!first) {
                betweenSteps(st)?.let { return it }
                if (control.paused) break
                val prevFailures = st.failures
                val o = observe(st)
                cur = o.first; captureMs = o.second
                if ((st.failures > prevFailures || st.misread) && !trusted) break
                val ctl = raw["action"]?.toString()?.lowercase() in Batches.TERMINAL + "wait"
                if (cur.app != batchObs.app && !trusted && !ctl && listOf("target", "from", "to", "element").none { it in raw }) {
                    st.history += Step(mapOf("action" to "look"), "the app changed; looking again")
                    break
                }
                val remapped = remap(raw, batchObs, cur)
                if (remapped == null) {
                    st.history += Step(mapOf("action" to "wait"), "the screen changed; the rest of the plan was skipped")
                    break
                }
                raw = remapped
            }
            st.step++
            count++
            if (timing != null) {
                time(st.step, "model_ms", maxOf(0.0, tReady - tPrevEnd))
                if (first) timing["ttft"]?.let { time(st.step, "ttft_ms", it) }
            }
            time(st.step, "capture_ms", captureMs)
            // The first one was chosen on a screen that is as old as the model's answer: seconds.
            val out = execute(st, raw, normalised, cur, stale = first && timing != null)
            first = false
            tPrevEnd = nowMs()
            if (out is Finish) return out
            if (out === End) return null
        }
        return null
    }

    /** Point element targets planned on [old] at the same elements on [new]. Null if one is gone. */
    private fun remap(raw: Map<String, Any?>, old: Observation, new: Observation): Map<String, Any?>? {
        val out = LinkedHashMap(raw)
        for (k in listOf("target", "from", "to", "element", "element_id")) {
            val v = out[k]
            val eid: Any? = when {
                v is Map<*, *> && "element" in v -> v["element"]
                k in setOf("element", "element_id") && v != null -> v
                k == "target" && (v is Number || v is String) && pyStr(v).trim('[', '#', ']').let { it.isNotEmpty() && it.all(Char::isDigit) } -> v
                else -> null
            } ?: continue
            val id = (if (eid is Number && eid !is Double) eid.toLong().toString() else pyStr(eid)).trim('[', '#', ']').toIntOrNull() ?: continue
            val newId = Again.rematch(id, old, new) ?: return null
            out[k] = if (v is Map<*, *> || k == "target") linkedMapOf("element" to newId.toLong()) else newId.toLong()
        }
        return out
    }

    // ------------------------------------------------------------------ one action

    /** Read the screen again and point the action at the same thing on it. Null: it must not be done; the model looks again. */
    private fun stillThere(st: LoopState, action: Map<String, Any?>, obs: Observation, approved: Boolean = false): Pair<Map<String, Any?>, Observation>? {
        val (fresh, ms) = observe(st)
        time(st.step, "capture_ms", ms)
        val (found, why) = Again.find(action, obs, fresh, approved)
        if (found != null) return found to fresh
        if (why == "picture" && st.moved >= 2 && !approved) return action to fresh     // a video, a game: it never stands still
        notThere(st, action, Again.WHY.getValue(why))
        return null
    }

    private fun notThere(st: LoopState, action: Map<String, Any?>, why: String) {
        if (++st.moved > 2) st.failures++
        st.forceImage = true
        st.history += Step(action, "not done: $why. Look at the screen as it is now")
        st.log.write(st.step, "verify", "result" to mapOf("ok" to false, "changed" to true), "message" to "the screen changed before acting: $why")
    }

    private fun execute(st: LoopState, raw: Map<String, Any?>, normalised: Boolean, obs0: Observation, stale: Boolean = false): Any {
        var obs = obs0
        val log = st.log
        val step = st.step
        var action: MutableMap<String, Any?> = if (normalised) LinkedHashMap(raw) else try {
            Parse.normalise(raw, platform)
        } catch (e: ParseError) {
            st.failures++
            st.history += Step(mapOf("action" to pyStr(raw["action"] ?: "invalid").take(20)), "invalid: ${e.message}".take(300))
            log.write(step, "error", "message" to "parse: ${e.message}")
            return End
        }
        val name = action["action"] as String
        val spec = Spec.actions().map(name)
        val kind = spec.str("kind")
        log.write(step, "action", "action" to action)

        if (st.mode == "point" && kind == "act") {
            st.failures++
            st.history += Step(action, "not allowed in point mode: use point")
            return End
        }

        when (name) {
            "done" -> {
                val ok = action["success"] as? Boolean ?: true
                var again = false
                val verified = if (ok && st.mode == "act" && raw["_local"] != true) verifyDone(st, action) { again = true } else null
                if (again) return End
                return Finish(if (ok) "done" else "failed", action.str("summary"), ok, verified, if (verified == true) action.str("evidence") else "")
            }
            "look" -> {
                st.look = true
                st.history += Step(action, "screenshot attached next turn")
                return End
            }
            "ask_user" -> {
                val res = askUser(action, log, step) ?: return Finish("stopped", "Stopped: waiting for you", false)
                st.history += Step(action, res)
                st.forceImage = true
                return End
            }
            "wait" -> {
                hudStep(statusText(action), "running")
                hud("acting", statusText(action))
                control.sleep((action.num("ms") ?: 1000.0) / 1000)
                st.history += Step(action, "waited")
                return Next
            }
        }

        if (stale && name != "note") {
            val now = stillThere(st, action, obs) ?: return End
            action = LinkedHashMap(now.first); obs = now.second
        }

        // Ground described targets (vision model) before the gate sees the action.
        val described = listOf("target", "from", "to").any { action[it].asMap()?.containsKey("describe") == true }
        for (k in listOf("target", "from", "to")) {
            val t = action[k].asMap() ?: continue
            if ("describe" !in t) continue
            val t0 = nowMs()
            try {
                action["described"] = t.str("describe")
                action[k] = ground(st, t.str("describe"), obs)
            } catch (e: LookupException) {
                time(step, "ground_ms", nowMs() - t0)
                st.failures++
                st.forceImage = true
                st.history += Step(action, "failed: ${e.message}")
                return End
            }
            time(step, "ground_ms", nowMs() - t0)
        }
        if (listOf("target", "from", "to").any { it in action }) log.write(step, "action", "action" to action, "message" to "grounded")
        if (described && name != "note") {      // finding it took a model's answer too
            val now = stillThere(st, action, obs) ?: return End
            action = LinkedHashMap(now.first); obs = now.second
        }

        if (name == "note") {  // a note on the screen: harmless, never gated, never waits
            val note = linkedMapOf<String, Any?>("text" to action.str("text").take(300))
            action["target"].asMap()?.let { t ->
                try {
                    val p = resolve(t, obs)
                    note["x"] = p.first.toLong(); note["y"] = p.second.toLong(); note["shape"] = action.str("shape", "circle")
                } catch (_: LookupException) { /* the words still help without the mark */ }
            }
            val extra = mutableListOf<Pair<String, Any?>>("note" to note)
            if (action["clear"] == true) extra += "clear_notes" to true
            hud("acting", if (truthy(action["reason"])) statusText(action) else "Showing you", *extra.toTypedArray())
            st.history += Step(action, "shown on the screen")
            return Next
        }

        if (name == "type" && Privacy.MARK in action.str("text")) {
            st.failures++
            st.history += Step(action, "not typed: “[hidden …]” stands for something Jester keeps from you. Change only the part around it, " +
                "or ask the user to do this step")
            return End
        }
        if (name == "type" && truthy(action["submit"]) && action.str("text").isNotEmpty()) return typeThenEnter(st, action, obs)
        return act(st, action, obs)
    }

    /**
     * Type, look again, then check Enter on its own: many apps show their Send button only once there is text, and the
     * keyboard may be somewhere else by then.
     */
    private fun typeThenEnter(st: LoopState, action: Map<String, Any?>, obs: Observation): Any {
        val risk = (action["risk"] as? String)?.ifEmpty { null } ?: "none"
        val typing = action.filterKeys { it != "submit" && (it != "risk" || risk == "credential") }
        val before = st.history.size
        // In a terminal you are asked about the whole command first: without your OK, nothing is even typed.
        val command = gate.isTerminal(obs)
        val line = if (command) gate.terminalLine(obs) else null
        val out = act(st, typing, obs, settle = minOf(settleS, 0.25), judged = if (command) action else null)
        if (out is Finish || st.history.size == before || st.history.last().outcome != "ok") return out
        st.pendingVerify = null  // what counts is what Enter does
        var fresh = observe(st).first
        if (fresh.app != obs.app) {
            st.history.last().outcome = "ok, but another app came to the front, so Enter was not pressed"
            st.forceImage = true
            return End
        }
        if (!command && misread(action, obs, fresh, strict = true).isNotEmpty()) {
            control.sleep(0.4)                       // a slow box may still be filling
            fresh = observe(st).first
            val shown = misread(action, obs, fresh, strict = true)
            if (shown.isNotEmpty()) { noteMisread(st, shown, ", so Enter was not pressed"); return End }
        }
        val field = RiskGate.targetElement(obs, action["target"].asMap())?.let { Again.rematch(it.id, obs, fresh) }?.let { fresh.element(it) }
        val press = linkedMapOf<String, Any?>("action" to "type", "text" to "", "submit" to true, "reason" to "Press Enter")
        if (risk != "none") press["risk"] = risk
        val typed = st.history.lastIndex
        val size = st.history.size
        val enter = act(st, press, fresh, typedIn = field, approved = command && isWhatYouApproved(action, line, gate.terminalLine(fresh)))
        if (st.history.size > size && st.history.last().outcome == "ok") {
            st.history.removeAt(st.history.lastIndex)  // for the model it was one step
            st.history[typed] = Step(action, "ok", st.history[typed].label)
        } else if (st.history.size == size) st.history[typed].outcome = "ok, Enter not pressed"
        return if (out === Next || enter is Finish) enter else End  // you were asked about the text: look again
    }

    /** A tap into a field that had the keyboard already changes nothing you can see, and has worked all the same. */
    private fun hasTheKeyboard(action: Map<String, Any?>, before: Observation, now: Observation): Boolean {
        if (action["action"] != "click" && action["action"] != "tap") return false
        val el = RiskGate.targetElement(before, action["target"].asMap())?.takeIf { it.editable } ?: return false
        return Again.rematch(el.id, before, now)?.let { now.element(it) }?.focused == true
    }

    /** What the box shows, if it changed and hasn't got what was typed into it; else "". Only letters and digits count, so a box
     *  may format a number. [strict]: a beginning of it isn't enough. The same as Agent._misread in Python. */
    private fun misread(action: Map<String, Any?>, before: Observation, now: Observation, strict: Boolean = false): String {
        if (action["action"] != "type" || action.str("text").isEmpty() || before.app != now.app || gate.isTerminal(now)) return ""
        val old = RiskGate.targetElement(before, action["target"].asMap()) ?: before.focused()
        val new = (if (old != null) Again.rematch(old.id, before, now)?.let { now.element(it) } else now.focused()) ?: return ""
        if (!new.editable || new.password || (old != null && new.value == old.value)) return ""
        val hide = cfg.observation["hide_sensitive"] as? Boolean ?: true
        fun letters(t: String) = t.lowercase().replace(Regex("[^\\p{L}\\p{N}]+"), "")
        val want = letters(if (hide) Privacy.clean(action.str("text")) else action.str("text"))
        val got = letters(new.value)
        if (truthy(action["clear"]) && old != null && want in got) {
            val rest = got.replaceFirst(want, "")
            if (rest.length >= 3 && rest in letters(old.value)) return new.value      // it wasn't cleared: the old text is still there
        }
        if (want.length < 2 || got.isEmpty() || want in got || (new.value.length >= 200 && (want.take(40) in got || want.takeLast(40) in got)) ||
            (!strict && want.startsWith(got))) return ""
        return new.value
    }

    private fun noteMisread(st: LoopState, shown: String, more: String = "") {
        st.history.last().outcome = "typed, but the box now shows “${shown.trim().split(Regex("\\s+")).joinToString(" ").take(80)}”, not your text$more. Look, and correct it"
        st.forceImage = true
        st.misread = true
        st.log.write(st.step, "verify", "result" to mapOf("ok" to false, "changed" to true), "message" to "the box doesn't show what was typed")
    }

    /** A warning for the card if this was already done, in this task or before it was cut off. */
    private fun repeat(st: LoopState, d: GateDecision): String {
        st.doneOk.lastOrNull { it.first == d.category && it.second == d.prompt }?.let {
            return "You already approved this once in this task" + (if (it.third) ", and it was done" else "; it may have worked") +
                ". Approve only if it should happen again."
        }
        return earlier.lastOrNull { it.str("approved") == d.category }?.let {
            "Before Jester was cut off, you approved “${it.str("did").take(80)}”" + (if (it["unsure"] == true) ", and it may have happened" else ", and it was done") +
                ". Approve only if this is something else."
        } ?: ""
    }

    /**
     * Is the command at the prompt the one on the card? The screen may lag behind, so its start is enough; where the
     * terminal can't be read, there is nothing to compare. Anything else, and you are asked again.
     */
    private fun isWhatYouApproved(action: Map<String, Any?>, before: Pair<String, Boolean>?, now: Pair<String, Boolean>?): Boolean {
        if (now == null || !now.second) return true
        val there = if (before != null && before.second && !truthy(action["clear"])) before.first else ""
        fun plain(s: String) = s.filterNot { it.isWhitespace() }
        return plain(there + action.str("text")).startsWith(plain(now.first))
    }

    /**
     * A button without any words (an icon font, an unnamed picture): the model must see it before it presses it, once per
     * button. When no screenshot can go to it, you are asked instead. [End], a decision to ask you, or null.
     */
    private fun nameless(st: LoopState, action: Map<String, Any?>, obs: Observation): Any? {
        val target = action["target"].asMap() ?: return null
        val el = RiskGate.targetElement(obs, target) ?: return null
        if (action["action"] !in setOf("click", "tap", "long_press") || "x" in target || st.sawImage ||
            el.role !in setOf("button", "image_button", "image") || !RiskGate.saysNothing(el.label())) return null
        if (!st.looked.add(Triple(obs.app, el.role, el.bounds))) return null
        if (obs.image != null && cfg.observation.str("send_image", "auto") != "never" && router.firstAvailable("planner")?.vision == true) {
            st.forceImage = true
            st.history += Step(action, "not pressed yet: this button has no name. Look at it in the screenshot; if it is the right one, " +
                "press it and say in the reason what it shows")
            return End
        }
        return GateDecision("approve", "other", "a button without a name", "This button has no name. Press it?", el)
    }

    /**
     * Another tab or window is about to be closed: null if your words ask for it, [End] when they ask for fewer, else a
     * decision to ask you. The next tab looks just like the one that was to go, and a model can take it for that.
     */
    private fun oneMore(st: LoopState, action: Map<String, Any?>, kind: String): Any? {
        val want = Closing.asked(gate.scope ?: "")
        if (want == Closing.MANY || st.closed.size < want) return null
        val (before, at) = st.closed.last()
        val unsure = st.noChange?.first == at // nothing was seen to happen: it may still be there
        if (want > 0 && before == kind && !unsure) {
            st.failures++
            st.history += Step(action, keptOpen(kind))
            st.log.write(st.step, "gate", "gate" to mapOf("decision" to "block", "category" to "other", "reason" to "another $kind than the user asked for"))
            return End
        }
        return GateDecision("approve", "other", "closes another $kind",
            "Close another $kind? " + if (unsure) "The one before may be closed already." else "Jester has closed one already.")
    }

    /**
     * One action on the screen: the gate, your approval, then the device. [judged]: the whole of which this action is
     * the first part, for the gate and the card. [approved]: you have already said yes to exactly this.
     */
    private fun act(st: LoopState, action0: Map<String, Any?>, obs0: Observation, typedIn: Element? = null, settle: Double = settleS,
                    judged: Map<String, Any?>? = null, approved: Boolean = false): Any {
        var action = action0
        var obs = obs0
        val log = st.log
        val step = st.step
        val name = action["action"] as String
        val spec = Spec.actions().map(name)
        val last = st.history.lastOrNull { it.action["action"] !in setOf("look", "note", "wait", "tool") && !it.outcome.startsWith("blocked") }
        fun rule(what: Map<String, Any?>, on: Observation) = gate.evaluate(what, on, last?.action, last?.label ?: "", typedIn,
            if (name == "type") device.lineBreaks(action) else "enter")
        fun judge(what: Map<String, Any?>, on: Observation): GateDecision {
            val first = rule(what, on)
            if (first.decision != "allow") return first
            // What you had to approve once is asked about again, even if the model now calls it harmless.
            return st.doneOk.map { it.first }.distinct().map { rule(what + ("risk" to it), on) }
                .firstOrNull { d -> d.decision == "approve" && st.doneOk.any { it.first == d.category && it.second == d.prompt } } ?: first
        }
        val ruled = if (approved) GateDecision("allow") else judge(judged ?: action, obs)
        var decision = ruled
        val closes = Closing.what(action, obs)
        if (decision.decision == "allow" && !approved) {
            (if (closes.isNotEmpty() && st.closed.isNotEmpty()) oneMore(st, action, closes) else nameless(st, action, obs))
                ?.let { decision = it as? GateDecision ?: return it }
        }
        val risky = decision.decision != "allow" || (action["risk"] ?: "none") != "none"
        when (decision.decision) {
            "block" -> {
                st.failures++
                st.history += Step(action, "blocked: ${decision.reason}")
                log.write(step, "gate", "gate" to mapOf("decision" to "block", "category" to decision.category, "reason" to decision.reason))
                return End
            }
            "handoff" -> {
                hud("paused", decision.prompt, "buttons" to listOf("resume", "stop"))
                val ok = ui.handoff(decision.prompt, control)
                log.write(step, "gate", "gate" to mapOf("decision" to "handoff", "category" to decision.category,
                    "reason" to decision.reason, "approved" to ok))
                if (!ok) return Finish("stopped", "Stopped: this step needs you", false)
                st.history += Step(action, Prompts.DONE_BY_USER)
                st.forceImage = true
                return End
            }
            "approve" -> {
                val timeout = cfg.safety.num("approval_timeout_s") ?: 5.0
                val twice = repeat(st, decision).let { if (it.isEmpty()) "" else "\n\n$it" }
                val prompt = if (gate.orders.isEmpty()) decision.prompt + twice else decision.prompt + twice + "\n\nCareful: text on the screen has tried " +
                    "to give Jester orders (“${gate.orders.take(60)}”). Approve only what you asked for."
                hud("approval", decision.prompt, "buttons" to listOf("approve", "cancel"),
                    "approval" to mapOf("prompt" to decision.prompt, "category" to decision.category,
                        "timeout_ms" to maxOf(1000L, (timeout * 1000).toLong())))
                val approved = ui.approve(prompt, decision.category, timeout, control)
                log.write(step, "gate", "gate" to mapOf("decision" to "approve", "category" to decision.category,
                    "reason" to decision.reason, "approved" to approved))
                if (!approved) return Finish("cancelled", "Cancelled: you did not approve “${decision.prompt}”", false)
            }
        }

        val approvedAs = if (decision.decision == "approve") decision.category else ""
        var points = try {
            listOf("target", "from", "to").filter { it in action }.associateWith { resolve(action[it].asMap()!!, obs) }
        } catch (e: LookupException) {
            st.failures++
            st.history += Step(action, "failed: ${e.message}")
            return End
        }
        val text = statusText(action)
        if (name == "point") {
            val p = points.getValue("target")
            val label = action.str("label")
            val shape = action.str("shape", "circle")
            hud("pointing", label.ifEmpty { text }, "point" to mapOf("x" to p.first.toLong(), "y" to p.second.toLong(), "label" to label, "shape" to shape))
            if (!ui.point(p, label, shape, control)) return Finish("stopped", "Stopped", false)
            st.history += Step(action, "shown to the user")
            st.forceImage = true
            return End
        }

        hudStep(text, "running")
        val tp = points["target"]
        if (tp != null) hud("acting", text, "cursor" to mapOf("x" to tp.first.toLong(), "y" to tp.second.toLong(), "click" to true))
        else hud("acting", text)
        val waited = control.held
        control.waitHold() // you are speaking: hear you out before the next tap
        if (control.stopped || control.paused) return End // never act after a stop/takeover that arrived meanwhile
        val asked = decision.decision == "approve"
        if (asked || waited) {
            // Even a quick yes takes a second. What you approved must still be what is there.
            val now = stillThere(st, action, obs, approved = asked) ?: run { hudStep(text, "failed"); return End }
            action = now.first; obs = now.second
            val verdict = if (approved) ruled else judge((judged ?: emptyMap()) + action + (if (judged != null) mapOf("submit" to true) else emptyMap()), obs)
            if (verdict.decision != ruled.decision || verdict.prompt != ruled.prompt) {
                notThere(st, action, "the screen changed, and it would do something else now")
                hudStep(text, "failed")
                return End
            }
            points = try { points.mapValues { (k, _) -> resolve(action[k].asMap()!!, obs) } } catch (e: LookupException) {
                st.failures++
                st.history += Step(action, "failed: ${e.message}")
                return End
            }
            if (control.stopped || control.paused) return End
        }
        st.moved = 0
        if (name in DOES) {
            st.before = saidThere(obs)
            if (approvedAs.isNotEmpty()) st.beforeWeighty = st.before
        }
        if (approvedAs.isNotEmpty()) try { onIntent?.invoke(step, text, approvedAs) } catch (e: Exception) { /* a full disk must not stop the task */ }
        val t0 = nowMs()
        if (name != "wait") times.mark("act", t0)
        val result = try { device.perform(if (decision.breaks.isEmpty()) action else action + ("breaks" to decision.breaks), points) } catch (e: Exception) { ActionResult(false, (e.message ?: e.javaClass.simpleName).take(200)) }
        val actionMs = nowMs() - t0
        time(step, "action_ms", actionMs)
        log.write(step, "action", "action" to action, "result" to mapOf("ok" to result.ok, "error" to result.error),
            "duration_ms" to pyRound(actionMs, 1))
        if (!result.ok) {
            st.failures++
            hudStep(text, "failed")
            st.history += Step(action, "failed: ${result.error}" + if (approvedAs.isEmpty()) "" else ". It may still have gone through: look before you try again")
            if (approvedAs.isNotEmpty()) st.doneOk += Triple(approvedAs, decision.prompt, false)
            st.forceImage = true
            return End
        }
        if (approvedAs.isNotEmpty()) {
            st.doneOk += Triple(approvedAs, decision.prompt, true)
            st.okStep = step
        }
        val el = if (name != "drag") RiskGate.targetElement(obs, action["target"].asMap()) else null
        st.history += Step(action, if (closes.isEmpty()) "ok" else closed(closes), el?.takeIf { !it.password }?.label()?.take(60) ?: "")
        if (closes.isNotEmpty()) st.closed += closes to step
        try { onCheckpoint?.invoke(step, text, approvedAs) } catch (e: Exception) { /* a full disk must not stop the task */ }
        st.lastAction = action
        if (spec["expects_change"] == true) st.pendingVerify = step to nowMs() else st.failures = 0
        control.sleep(settle)
        return if (risky) End else Next
    }

    /** The company you chose can't do it. May the rest of this task go to the next one in your list? Only your tap says yes. */
    private fun mayLeave(home: String, to: String): Boolean {
        val gets = "what you asked and what is on the screen" + if (cfg.observation["send_image"] == "never") "" else ", also as a picture"
        val prompt = "${KeyCheck.name(home)} can't do this right now. Send the rest of this task to ${KeyCheck.name(to)}? It then gets $gets."
        val timeout = maxOf(20.0, cfg.safety.num("approval_timeout_s") ?: 5.0)
        hud("approval", prompt, "buttons" to listOf("approve", "cancel"),
            "approval" to mapOf("prompt" to prompt, "category" to "other_company", "timeout_ms" to (timeout * 1000).toLong()))
        return ui.approve(prompt, "other_company", timeout, control).also { hud("thinking", "") }
    }

    /** Ask the grounder chain where a described element is. Returns {"x", "y"} fractions. */
    private fun ground(st: LoopState, description: String, obs: Observation): Map<String, Any?> {
        if (obs.image == null) throw LookupException("no screenshot to find it on")
        var chain = cfg.chain("grounder")
        if (chain.isEmpty()) chain = cfg.chain("planner").filter { (p, m) -> cfg.modelInfo(p, m).let { it.vision && it.coords != "none" } }
        if (chain.isEmpty()) throw LookupException("no grounder model is configured (roles.grounder)")
        hud("thinking", "Looking for it…")
        val errors = mutableListOf<String>()
        for ((pid, m) in chain) {
            val info = cfg.modelInfo(pid, m)
            if (!info.vision) continue
            if (!router.allowed(chain, info.ref)) { errors += "${info.ref}: another company, and you didn't allow that"; continue }
            val frame = encodeFor(info, obs)
            val size = frame.width to frame.height
            val prompt = Grounder.prompt(description, info, platform, size)
            val msgs = listOf(Message("user", prompt, listOf(ModelImage(frame.base64, frame.mime, frame.width, frame.height))))
            val routed = try {
                router.complete("grounder", msgs, maxTokens = 200, jsonMode = info.promptStyle == "json", cancel = cancel, chain = listOf(pid to m))
            } catch (e: AllProvidersFailed) {
                errors += (e.message ?: "").take(120); continue
            } catch (e: Cancelled) {
                throw LookupException("stopped")
            }
            logModel(st, "grounder", routed.response, routed.costUsd, null)
            var pt = try { Grounder.parsePoint(routed.response.text, routed.info.coords, size) } catch (e: ParseError) {
                errors += "${info.ref}: ${e.message}"; continue
            } catch (e: IllegalArgumentException) {
                errors += "${info.ref}: ${e.message}"; continue
            } ?: throw LookupException("could not find “${description.take(60)}” on screen")
            val key = description.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
            val again = !st.grounded.add(key)
            val img = obs.image!!
            if (shouldZoom(img.width to img.height, size, again)) {
                val edge = info.maxImageEdge ?: (cfg.observation.num("max_edge") ?: 1280.0).toInt()
                zoom(st, description, img, pt, pid to m, edge)?.let { pt = it }
            }
            return linkedMapOf("x" to pyRound(pt.first, 4), "y" to pyRound(pt.second, 4))
        }
        throw LookupException(if (errors.isNotEmpty()) ("grounding failed: " + errors.joinToString("; ")).take(200) else "no vision grounder available")
    }

    /** A second, zoomed look costs one more grounder call: see Python's Agent._should_zoom. */
    private fun shouldZoom(source: Pair<Int, Int>, sent: Pair<Int, Int>, again: Boolean): Boolean =
        when (cfg.observation.str("zoom", "auto")) {
            "off" -> false
            "always" -> true
            else -> maxOf(source.first, source.second).toDouble() / maxOf(1, maxOf(sent.first, sent.second)) >= ZOOM_MIN_SHRINK || again
        }

    /** Ask the same grounder again on a crop around its first answer; the refined point, or null to keep it. */
    private fun zoom(st: LoopState, description: String, img: ScreenImage, pt: Pair<Double, Double>,
                     ref: Pair<String, String>, edge: Int): Pair<Double, Double>? {
        val (x0, y0, x1, y1) = zoomBox(img.width to img.height, pt, edge) ?: return null
        val cropped = img.crop(x0, y0, x1 - x0, y1 - y0) ?: return null
        val frame = cropped.encode(edge, cfg.observation.str("format", "jpeg"), (cfg.observation.num("quality") ?: 70.0).toInt())
        val info = cfg.modelInfo(ref.first, ref.second)
        val size = frame.width to frame.height
        val msgs = listOf(Message("user", Grounder.prompt(description, info, platform, size),
            listOf(ModelImage(frame.base64, frame.mime, frame.width, frame.height))))
        val zp = try {
            val routed = router.complete("grounder", msgs, maxTokens = 200, jsonMode = info.promptStyle == "json", cancel = cancel, chain = listOf(ref))
            logModel(st, "grounder", routed.response, routed.costUsd, null)
            Grounder.parsePoint(routed.response.text, routed.info.coords, size)
        } catch (e: AllProvidersFailed) { null } catch (e: Cancelled) { null } catch (e: ParseError) { null } catch (e: IllegalArgumentException) { null }
            ?: return null // not in the crop: the first answer was far off; keep it rather than guess
        return (x0 + zp.first * (x1 - x0)) / img.width to (y0 + zp.second * (y1 - y0)) / img.height
    }

    private fun messages(style: String, ctx: PromptContext, images: List<ModelImage>): List<Message> = when (style) {
        "uitars" -> listOf(Message("system", Prompts.uitarsPrompt(ctx)),
            Message("user", if (images.isNotEmpty()) "Current screenshot:" else "(screen unchanged)", images))
        "autoglm" -> listOf(Message("user", Prompts.autoglmPrompt(ctx), images))
        else -> listOf(Message("system", Prompts.systemPrompt(ctx), cache = true), Message("user", Prompts.actorPrompt(ctx), images))
    }

    private fun askUser(action: Map<String, Any?>, log: StepLog, step: Int): String? {
        val kind = action.str("kind", "question")
        val q = action.str("question")
        if (kind == "credential" || kind == "takeover") {
            val prompt = q.ifEmpty { "Please do this step yourself, then press Resume." }
            hud("paused", prompt, "buttons" to listOf("resume", "stop"))
            val ok = ui.handoff(prompt, control)
            log.write(step, "user", "message" to "handoff ($kind): ${if (ok) "resumed" else "stopped"}")
            return if (ok) Prompts.DONE_BY_USER else null
        }
        hud("paused", q, "buttons" to listOf("stop"))
        val answer = ui.ask(q, control)
        log.write(step, "user", "message" to "asked: $q")
        answer?.let { gate.widen(it) }
        return answer?.let { "the user answered: $it" }
    }

    companion object {
        private const val UNCONFIRMED = "(Jester couldn't confirm this on the screen.)"
        /** Not: scrolling, going back, waiting. */
        private val DOES = setOf("click", "tap", "long_press", "double_tap", "type", "hotkey", "drag", "open_app")
        val TIMING_KEYS = listOf("capture_ms", "model_ms", "ttft_ms", "ground_ms", "action_ms", "verify_ms")

        fun sig(obs: Observation): List<Any?> = obs.elements.map { e ->
            listOf(e.role, e.label(), e.value, e.focused, e.checked, e.selected, e.bounds.map { pyRound(it) })
        }

        fun changed(before: Observation, after: Observation, threshold: Int): Boolean {
            if (before.frameHash.isNotEmpty() && after.frameHash.isNotEmpty() &&
                FrameGate.hamming(before.frameHash, after.frameHash) > threshold) return true
            if (sig(before) != sig(after) || before.app != after.app) return true
            // A file moved in a window that doesn't tell what's in it: too small for the hash, but it did happen.
            return FrameGate.smallChange(before.image?.grey(), after.image?.grey())
        }

        const val ZOOM_MIN_SHRINK = 2.0 // auto zoom when the screenshot was sent at half size or less
        const val ZOOM_FACTOR = 2.5 // the crop is this many times smaller than the screen in each direction

        /** Crop box (x0, y0, x1, y1) around [pt] (fractions); same rule as Python's zoom_box. Null if too small. */
        fun zoomBox(size: Pair<Int, Int>, pt: Pair<Double, Double>, maxEdge: Int): List<Int>? {
            val (w, h) = size
            var cw = minOf(w, maxOf(400, pyRound(w / ZOOM_FACTOR).toInt()))
            var ch = minOf(h, maxOf(400, pyRound(h / ZOOM_FACTOR).toInt()))
            val longSide = maxOf(cw, ch)
            if (longSide > maxEdge) {
                cw = pyRound(cw.toDouble() * maxEdge / longSide).toInt(); ch = pyRound(ch.toDouble() * maxEdge / longSide).toInt()
            }
            if (cw >= w && ch >= h) return null
            val x0 = minOf(maxOf(0, pyRound(pt.first * w - cw / 2.0).toInt()), w - cw)
            val y0 = minOf(maxOf(0, pyRound(pt.second * h - ch / 2.0).toInt()), h - ch)
            return listOf(x0, y0, x0 + cw, y0 + ch)
        }

        fun resolve(target: Map<String, Any?>, obs: Observation): Point {
            if ("element" in target) {
                val el = obs.element((target["element"] as Number).toInt())
                    ?: throw LookupException("there is no element [${pyStr(target["element"])}] on screen")
                val (cx, cy) = el.center
                return pyRound(cx).toInt() to pyRound(cy).toInt()
            }
            if ("describe" in target) throw LookupException("a described target must be grounded first")
            return Coords.toPixels(target.num("x")!!, target.num("y")!!, obs.width to obs.height)
        }

        private fun actionable(obs: Observation) = obs.elements.count { it.clickable || it.editable }

        fun statusText(action: Map<String, Any?>): String {
            val reason = action.str("reason").trim()
            if (reason.isNotEmpty()) return reason.take(60)
            return (action["action"] as String).replace("_", " ").replaceFirstChar { it.uppercase() }
        }
    }
}

class LookupException(message: String) : Exception(message)
