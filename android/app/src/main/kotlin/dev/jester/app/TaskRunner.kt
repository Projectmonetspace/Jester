package dev.jester.app

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import dev.jester.agent.Agent
import dev.jester.agent.AgentConfig
import dev.jester.agent.AgentControl
import dev.jester.agent.Begun
import dev.jester.agent.Budget
import dev.jester.agent.Clauses
import dev.jester.agent.Conductor
import dev.jester.agent.PhoneProvider
import dev.jester.agent.EarlyListener
import dev.jester.agent.FakeProvider
import dev.jester.agent.Interaction
import dev.jester.agent.Json
import dev.jester.agent.Kept
import dev.jester.agent.Memory
import dev.jester.agent.Minimize
import dev.jester.agent.Moments
import dev.jester.agent.NextTasks
import dev.jester.agent.Observation
import dev.jester.agent.Point
import dev.jester.agent.Router
import dev.jester.agent.SimDevice
import dev.jester.agent.Skills
import dev.jester.agent.Step
import dev.jester.agent.TaskResult
import dev.jester.agent.Wake
import dev.jester.agent.TaskStore
import dev.jester.agent.UsageTracker
import dev.jester.agent.asMap
import dev.jester.agent.list
import dev.jester.agent.num
import dev.jester.agent.str
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** What the overlay is asking the user right now, if anything. */
sealed class Pending {
    data class Approve(val prompt: String, val category: String, val deadline: Long) : Pending()
    data class Handoff(val prompt: String) : Pending()
    data class Point(val point: dev.jester.agent.Point, val label: String, val shape: String) : Pending()
    data class Question(val question: String) : Pending()
}

/** Runs one task at a time on a background thread and bridges the agent to the overlay and notification. */
object TaskRunner {
    private val _hud = MutableStateFlow<Map<String, Any?>>(mapOf("state" to "hidden"))
    val hud: StateFlow<Map<String, Any?>> = _hud
    private val _pending = MutableStateFlow<Pending?>(null)
    val pending: StateFlow<Pending?> = _pending
    private val _last = MutableStateFlow<TaskResult?>(null)
    val lastResult: StateFlow<TaskResult?> = _last

    @Volatile private var control: AgentControl? = null
    private val next = NextTasks()                    // what you said to do after this task, or in its place. Main thread
    private val cancellations = java.util.concurrent.atomic.AtomicLong()
    private val deciding = java.util.concurrent.Executors.newSingleThreadExecutor { r -> Thread(r, "jester-conductor").apply { isDaemon = true } }
    @Volatile private var thread: Thread? = null
    @Volatile private var answer: CompletableFuture<Any?>? = null
    @Volatile var lastTask: Pair<String, String>? = null; private set

    val isRunning: Boolean get() = thread?.isAlive == true

    @Volatile internal var reviewable = false
        private set

    internal fun reviewExchange(): String {
        if (isRunning || !reviewable) return ""
        val request = lastTask?.first ?: return ""
        val result = lastResult.value ?: return ""
        return dev.jester.agent.Redact.apply("Request — $request\nReply — ${result.summary}")
    }

    /**
     * Start a task. mode is "act" (do it) or "point" (show me). demo = true runs on the built-in pretend phone
     * instead of the real screen, so people can see how it works without giving it a real app.
     */
    fun start(context: Context, task: String, mode: String, demo: Boolean = false): String? {
        if (!demo && (Wake.stopsAll(task) || Wake.stopsWeb(task))) return submit(context, task)
        if (isRunning && !demo) { meanwhile(context, task.trim(), mode); return null }
        return launch(context, task, mode, demo, null)
    }

    /** Finish the task a crash cut off, told what was already done. */
    fun resumeInterrupted(context: Context): String? {
        if (isRunning) return "A task is already running"
        if (JesterService.instance == null) return "Turn on Jester in Accessibility settings first"
        val rec = JesterApp.instance.tasks.interrupted() ?: return "Nothing to resume"  // dropped only once it really starts
        return launch(context, TaskStore.resumeText(rec) ?: return "Nothing to resume", rec.str("mode", "act"), false, rec)
    }

    /** A scheduled task takes the screen now. onEnd (main thread): the result, and whether you approved something in it. */
    fun startScheduled(context: Context, task: String, onEnd: (TaskResult?, Boolean) -> Unit): String? =
        launch(context, task, "act", false, null, onEnd)

    /** A task from your computer. [done], [kept]: what was already done there, and the exact values it had kept; [remote]: the computer sees and may answer too. */
    fun startFromComputer(context: Context, text: String, done: List<Map<String, Any?>>, kept: Map<String, String>, remote: Together.Remote, onEnd: (TaskResult?) -> Unit): String? {
        val rec = mapOf("text" to text, "done" to done, "kept" to kept)
        return launch(context, TaskStore.handoverText(rec, "computer"), "act", false, rec, { res, _ -> onEnd(res) }, remote)
    }

    /** External requests have local prompts, no resumable state, and a scoped stop. */
    internal fun startExternal(id: String, text: String, finished: (TaskResult?) -> Unit): String? {
        if (isRunning || starting || JesterApp.instance.prefs.showMode) return "Phone unavailable"
        return launch(JesterApp.instance, text, "act", false, null, { result, _ -> finished(result) }, external = id)
    }

    /** A program on your computer uses this phone itself, as you allowed here for a time: no model, and the same pill, Stop and questions. */
    internal fun startHands(id: String, who: String, wishes: java.util.concurrent.LinkedBlockingQueue<dev.jester.agent.Wish>, finished: () -> Unit): String? {
        if (isRunning || starting || JesterApp.instance.prefs.showMode) return "Phone unavailable"
        return launch(JesterApp.instance, "$who can see and use this phone", "act", false, null, { _, _ -> finished() }, external = id, serve = who to wishes)
    }

    private var externalId: String? = null
    internal fun stopExternal(id: String) {
        if (externalId == id && isRunning) {
            control?.stop()
            answer?.complete(null)
        }
    }

    /** The task that is running (it stops here) or that wasn't finished, to go on on the computer. */
    fun handOver(): Map<String, Any?>? {
        val tasks = JesterApp.instance.tasks
        if (isRunning) return tasks.current()?.also { handed = true; stop("Goes on on your computer") }
        return left?.also { left = null } ?: tasks.takeInterrupted()
    }

    private var left: Map<String, Any?>? = null       // the last task, if it wasn't finished
    @Volatile private var handed = false

    /** An app that opens while you are still speaking. Its sentence may still turn out to be another one. */
    internal class Early(val app: String, val have: List<String>, val moments: Moments) {
        val dispatch = EarlyDispatch()
    }

    internal val voiceGeneration: Long get() = cancellations.get()

    private var early: Early? = null          // main thread

    /**
     * You are still speaking, and began with "open <app> and …" (EarlyListener): open it now. Main thread; returns at once.
     * Only when nothing else is going on, and only what the safety rules allow without asking you.
     */
    fun beginEarly(found: EarlyListener.Found) {
        val app = JesterApp.instance
        val service = JesterService.instance ?: return
        if (early != null || isRunning || Together.reviewing || _pending.value != null || Scheduled.counting || ListenService.muted || app.prefs.showMode) return
        val cfg = try { app.prefs.agentConfig(app.keys) } catch (e: Exception) { return }
        val this_ = Early(found.app, found.have, Moments())
        early = this_
        val generation = voiceGeneration
        Thread({
            try {
                val pkg = service.apps().filter { it.second == found.app }.map { it.first }.distinct().singleOrNull() ?: return@Thread
                val front = service.front() ?: return@Thread
                if (!EarlyListener.allowed(cfg, found.app, front, Observation("android", 0, 0, app = pkg, windowTitle = found.app))) return@Thread
                this_.dispatch.send {
                    if (voiceGeneration != generation || ListenService.muted || service !== JesterService.instance) false
                    else {
                        this_.moments.mark("act")
                        service.openEarly(pkg).ok
                    }
                }
            } catch (e: Exception) { /* the whole sentence is still to come */ }
        }, "jester-early-open").apply { isDaemon = true; start() }
    }

    /** Its sentence is over and wasn't a task, or couldn't be understood. Main thread. */
    fun forgetEarly() { takeEarly() }

    /** What the running task asks its models with. */
    @Volatile private var models: Router? = null

    /** Bind a partial to its final callback before the recognizer starts the next turn. */
    internal fun takeEarly(): Early? {
        val result = early
        early = null
        result?.dispatch?.withdraw()
        return result
    }

    private fun launch(context: Context, task: String, mode: String, demo: Boolean, resumed: Map<String, Any?>?,
                       onEnd: ((TaskResult?, Boolean) -> Unit)? = null, remote: Together.Remote? = null, begun: Early? = null, external: String? = null,
                       serve: Pair<String, java.util.concurrent.LinkedBlockingQueue<dev.jester.agent.Wish>>? = null): String? {
        if (Together.reviewing) return "Close Shared conversation before starting a task"
        if (!demo && onEnd == null && resumed == null && handleMemory(task, mode == "act") != null) return null
        Talker.stop()  // a new task: stop reading the last answer
        if (isRunning) return "A task is already running"
        forgetEarly()
        val app = JesterApp.instance
        val service = JesterService.instance
        if (!demo && service == null) return "Turn on Jester in Accessibility settings first"
        var cfg = try { app.prefs.taskConfig(app, if (onEnd != null) app.prefs.num("safety.background_approval_timeout_s").toLong() else null) } catch (e: Exception) { return "Settings problem: ${e.message}" }
        val here = cfg.chain("planner").firstOrNull()?.takeIf { it.first == PhoneProvider.ID }          // the model on this phone does it
        var router = Router(cfg, providers = if (here == null) emptyMap() else mapOf(PhoneProvider.ID to app.phoneProvider), budget = Budget(cfg.limits, app.ledger))
        if (demo && router.firstAvailable("planner") == null) {
            // No key yet: the demo replays a scripted model so the approval flow can still be seen.
            router.close()
            cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
            var i = 0
            router = Router(cfg, providers = mapOf("fake" to FakeProvider("fake", responder = { Thread.sleep(700); DEMO_SCRIPT[minOf(i++, DEMO_SCRIPT.lastIndex)] })))
        }
        models = router
        val ctl = AgentControl()
        externalId = external
        control = ctl
        val words = task.substringBefore(TaskStore.RESUME_MARK)  // your own words, without the note a resumed task carries
        reviewable = false
        lastTask = if (external == null) words to mode else null
        if (onEnd == null) app.prefs.remember(words)
        val ui = OverlayInteraction(context.applicationContext, scheduled = onEnd != null, remote)
        left = null; handed = false
        val store = if (demo || external != null) null else app.tasks
        store?.takeInterrupted()  // you moved on to something else: the unfinished task is no longer offered
        val before = resumed?.let(TaskStore::doneSteps).orEmpty()       // a second crash still knows the first steps
        val kept = Kept.restore(resumed?.get("kept"))
        store?.begin(words, mode, before, kept)
        val device = if (demo) SimDevice("android") else service!!
        val logDir = if (external == null && app.prefs.keepLogs) File(app.filesDir, "logs") else null
        val agent = Agent(cfg, device, ui, router, control = ctl,
            settleS = if (demo) 0.2 else app.prefs.num("planner.settle_s"), logDir = logDir, logKeepDays = app.prefs.num("log.keep_days"), memory = if (app.prefs.memoryOn && !demo && external == null) memory else null,
            onCheckpoint = store?.let { it::checkpoint }, onIntent = store?.let { it::intent }, earlier = before, kept = kept, onKept = store?.let { it::keep }, skills = if (demo || external != null) null else skills)
        waitsShown()
        service?.overlay?.taskStarted(ctl)
        notify(context, words)
        readyOpen = false; readySeq++; shown = false
        thread = Thread({
            var res: TaskResult? = null
            try {
                val launch = begun?.dispatch?.resolve()
                if (begun != null && launch == EarlyDispatch.Result.OPENED) {
                    val left = Clauses.rest(task, begun.app, begun.have)
                    if (left != null) {
                        agent.begun = Begun(begun.app, left.text, left.changed)
                        agent.moments = begun.moments
                    } else note("I opened ${begun.app}, but that isn't what you said. It stays open")
                }
                res = when {
                    serve != null -> agent.serve(serve.first, serve.second, app.packageName)
                    launch != EarlyDispatch.Result.UNCERTAIN -> agent.run(task, mode)
                    ctl.stopped -> TaskResult("", "stopped", "Stopped by you", false, 0, router.usage)
                    else -> {
                        val warning = "Android hasn't confirmed the app opened. Check the screen. I stopped to avoid opening it twice."
                        main.post { if (!ctl.stopped && control === ctl) message(warning) }
                        TaskResult("", "failed", warning, false, 0, router.usage)
                    }
                }
                if (!demo && external == null && res.status == "done" && res.success && res.steps > 0) lastGood = Triple(agent.said, res.history, res.evidence)
            } finally {
                agent.router.close()
                if (res?.success != true && !handed) left = store?.current()
                store?.end()
                _pending.value = null
                service?.overlay?.taskEnded()
                cancelNotification(context)
                val r = res
                if (r != null) ListenService.event(r.whereTheTimeWent())
                if (r != null && !demo && external == null) Asked.keep(words, r)
                val me = Thread.currentThread()
                main.post {
                    val more = if (demo || thread !== me) null else next.ended(r?.status)      // another one that has begun already: after that
                    if (more != null && r != null && !r.success && r.status != "stopped") publish(mapOf("note" to mapOf("text" to "Didn't finish: ${r.summary}".take(120))))
                    if (more != null) startNext(context, more) else afterTask(r)
                    onEnd?.invoke(r, ui.approved)
                    Scheduled.taskEnded()
                    Together.taskEnded()
                }
            }
            _last.value = res
            reviewable = !demo && external == null && onEnd == null && remote == null && resumed == null &&
                task == words && res?.let { it.success && it.status == "done" } == true
        }, "jester-task").apply { isDaemon = true; start() }
        return null
    }

    @Volatile private var starting = false            // the next task is about to begin: the last one's thread needs a moment to end

    private fun startNext(context: Context, task: Pair<String, String>, tries: Int = 50,
                          epoch: Long = cancellations.get()) {
        if (epoch != cancellations.get()) return
        starting = true
        if (isRunning && tries > 0) { main.postDelayed({ startNext(context, task, tries - 1, epoch) }, 20); return }
        starting = false
        ListenService.instance?.openWindow()          // you are in the middle of saying things
        launch(context, task.first, task.second, false, null)?.let { message(it) }
    }

    /** You said or typed something while a task runs. Clear messages are filed at once; one short model call decides about the others. */
    private fun meanwhile(context: Context, text: String, mode: String) {
        if (mode == "act" && Minimize.targets(text) != null) {
            apply(context, Conductor.Route("queue", text), mode)
            return
        }
        val quick = Conductor.quick(text, next.texts, lastTask?.first ?: "")
        if (quick != null) { apply(context, quick, mode); return }
        note("Got it: $text")
        val app = JesterApp.instance
        val current = lastTask?.first ?: ""
        val waiting = next.texts
        val epoch = cancellations.get()
        val owner = thread
        deciding.execute {
            if (epoch != cancellations.get()) return@execute
            val r = try {
                val cfg = app.prefs.taskConfig(app)
                if (cfg.chain("planner").firstOrNull()?.first == PhoneProvider.ID) throw IllegalStateException()       // busy with the task, and not good at this
                // Deciding what you meant belongs to the task it is about: one limit and one count for both.
                val of = models.takeIf { thread === owner && isRunning }
                val router = Router(cfg, of?.usage ?: UsageTracker(), budget = of?.budget ?: Budget(cfg.limits, app.ledger))
                try { Conductor.route(text, current, waiting, router.takeIf { it.firstAvailable("planner") != null }) } finally { router.close() }
            } catch (e: Exception) { Conductor.fallback(text) }
            main.post {
                if (epoch == cancellations.get() && (r.intent == "queue" || thread === owner) &&
                    (r.intent != "cancel" || waiting == next.texts)) apply(context, r, mode)
            }
        }
    }

    private fun apply(context: Context, r: Conductor.Route, mode: String) {
        val running = isRunning || starting
        val what = next.take(r, mode, running)
        ListenService.event("while busy: ${r.intent}${if (r.source == "model") " (asked a model)" else ""} “${r.text.take(50)}”")
        when (what.todo) {
            NextTasks.Do.STEER -> steer(what.text)
            NextTasks.Do.START -> next.next()?.let { startNext(context, it) }
            NextTasks.Do.STOP -> {
                cancellations.incrementAndGet()
                Talker.stop()
                control?.stop()
                answer?.complete(null)
                if (starting) {
                    starting = false
                    next.ended("stopped")?.let { startNext(context, it) }
                }
            }
            NextTasks.Do.NOTHING -> {}
        }
        if (what.note.isNotEmpty()) { if (running) note(what.note) else if (what.todo == NextTasks.Do.NOTHING) message(what.note, "done") }
        waitsShown()
    }

    private val _waiting = MutableStateFlow<List<String>>(emptyList())
    /** What Jester does after this task, for the pill. */
    val waiting: StateFlow<List<String>> = _waiting
    private fun waitsShown() { _waiting.value = next.texts }

    // ------------------------------------------------------------------ hands-free (ListenService)

    private val main = Handler(Looper.getMainLooper())
    /** The pill is waiting for your next task and takes it without the wake word. */
    @Volatile var readyOpen = false; private set
    @Volatile private var shown = false   // the pill shows hands-free "Listening…" / "Got it…"
    private var readySeq = 0
    private var lastReply = ""
    private val READY_AFTER_MS get() = (JesterApp.instance.prefs.num("appearance.done_s") * 1000).toLong()
    private val READY_MS get() = (JesterApp.instance.prefs.num("voice.ready_listen_s") * 1000).toLong()  // then the wake word is needed, so a song Jester started isn't a task

    /** Jester is waiting on you: no wake word needed. */
    val engaged: Boolean get() = _pending.value is Pending.Question || (!isRunning && (shown || readyOpen))

    /** Keep the overlay pill up after a task (the ready pill, or hands-free listening). */
    val keepPill: Boolean get() = readyOpen || shown

    /** Something you said or typed: an answer, a stop, a correction for the running task, or a new task. */
    fun submit(context: Context, text: String): String? = submit(context, text, null)

    private fun submit(context: Context, text: String, begun: Early?): String? {
        val t = text.trim()
        if (t.isEmpty()) return null
        if (Wake.stopsAll(t)) {
            stop()
            Together.stopThere()
            return null
        }
        if (Wake.stopsWeb(t)) { handleMemory(t); return null }
        if (_pending.value is Pending.Question) { reply(t); return null }
        if (handleMemory(t) != null) return null
        if (!isRunning && JesterApp.instance.tasks.interrupted() != null) {
            if (TaskStore.isResume(t)) return resumeInterrupted(context)
            if (TaskStore.isForget(t)) { JesterApp.instance.tasks.takeInterrupted(); message("Forgot the unfinished task", "done"); return null }
        }
        if (isRunning || starting) { meanwhile(context, t, if (JesterApp.instance.prefs.showMode) "point" else "act"); return null }
        return launch(context, t, if (JesterApp.instance.prefs.showMode) "point" else "act", false, null, begun = begun)
    }

    /** What you asked Jester to remember, in filesDir/memory.json. */
    val memory: Memory by lazy { Memory(File(JesterApp.instance.filesDir, "memory.json")) }

    /** Tasks you saved under a name, in filesDir/skills.json. */
    val skills: Skills by lazy { Skills(File(JesterApp.instance.filesDir, "skills.json")) }
    private var lastGood: Triple<String, List<Step>, String>? = null  // the last task that worked, to save as a skill

    /** "remember …", "save this as a skill called …", "every morning at 9 …", "remind me at 6 to …": answered here and
     *  shown, never run as a screen task. */
    fun handleMemory(text: String, act: Boolean = !JesterApp.instance.prefs.showMode): String? {
        val done = skills.handle(text, lastGood, busy = isRunning)
        val later = if (done == null && Memory.parse(text) == null) Together.handle(text, act) ?: Scheduled.handle(text) ?: return null else null
        val reply = done ?: later ?: if (JesterApp.instance.prefs.memoryOn) memory.handle(text) ?: return null
            else "Memory is off. Turn it on in Jester's settings."
        main.post { if (isRunning) note(reply) else message(reply, "done") }
        say(reply)
        return reply
    }

    /** Read aloud: Settings → "Read replies aloud" (auto = while hands-free is on, always, never). */
    fun say(text: String) {
        val mode = JesterApp.instance.prefs.speak
        if (mode == "never" || (mode == "auto" && !ListenService.active.value)) return
        main.post { Talker.say(text) }
    }

    internal fun note(text: String) { publish(_hud.value + ("note" to mapOf("text" to text.take(120), "ttl_ms" to 2600L))) }

    private fun overlay() = JesterService.instance?.overlay

    private fun afterTask(res: TaskResult?) {
        lastReply = if (res != null && res.status == "done") res.summary else ""
        if (res != null && res.status != "stopped" && res.summary.isNotBlank()) say(res.summary)
        if (!ListenService.active.value) return
        ListenService.instance?.reopenMic()                 // whatever the task did to the microphone, start clean
        if (res != null && res.status == "stopped") return  // you stopped it: the pill goes away, as asked
        if (res != null && res.status != "done") {          // an error stays up with Retry; say the next thing freely
            ListenService.instance?.openWindow(READY_MS / 1000.0)
            return
        }
        main.postDelayed({ showReady() }, READY_AFTER_MS)
    }

    fun showReady() {
        if (isRunning || !ListenService.active.value) return
        readyOpen = true
        val seq = ++readySeq
        publish(mapOf("state" to "ready", "text" to readyText(), "reply" to lastReply, "buttons" to listOf("hide")))
        overlay()?.showIdle()
        main.postDelayed({ if (seq == readySeq && !isRunning && !shown) hideReady() }, READY_MS)
    }

    private fun readyText(): String {
        val word = JesterApp.instance.prefs.wakeWord.trim().replaceFirstChar { it.uppercase() }
        val audio = JesterApp.instance.getSystemService(android.media.AudioManager::class.java)
        return when {
            ListenService.blocked.value -> "Jester can't hear you: another app has the microphone"
            audio?.isMusicActive == true && word.isNotEmpty() -> "Say “$word, …” for the next task"
            else -> "Listening for your next task"
        }
    }

    /** Put the pill away (Hide, "thanks", or nobody spoke for a while). The wake word still works. */
    fun hideReady() {
        readyOpen = false; readySeq++; shown = false
        ListenService.instance?.closeWindow()
        if (!isRunning) { publish(mapOf("state" to "hidden")); overlay()?.hideIdle() }
    }

    fun onSpeech(speaking: Boolean, free: Boolean = true) {
        if (speaking) {
            if (isRunning || !free || ListenService.muted) return  // during a task, or before the wake word: listen quietly
            shown = true
            publish(mapOf("state" to "listening", "text" to "Listening…", "buttons" to listOf("hide")))
            overlay()?.showIdle()
        } else if (shown && !isRunning) {
            publish(mapOf("state" to "thinking", "text" to "Got it…"))
        }
    }

    internal fun onHeard(kind: String, text: String, begun: Early? = null) {
        val app = JesterApp.instance
        when (kind) {
            "command" -> {
                shown = false; readyOpen = false; readySeq++
                val err = submit(app, text, begun)
                if (err != null) message(err) else if (isRunning) MainActivity.current?.moveTaskToBack(true) // let it see your app
            }
            "stop" -> {
                Together.discardWebDraft()
                if (isRunning) apply(app, Conductor.Route("stop"), "act") else stop()
            }
            "wake" -> if (isRunning) note("I'm listening") else {
                shown = true
                publish(mapOf("state" to "listening", "text" to "Yes? I'm listening", "buttons" to listOf("hide")))
                overlay()?.showIdle()
                main.postDelayed({ if (shown && _hud.value.str("state") == "listening") restore() }, (ListenService.FOLLOW_S * 1000).toLong())
            }
            "dismiss" -> { Scheduled.skip(); hideReady() }
            "sleep" -> {
                shown = false; readyOpen = false; readySeq++
                if (isRunning) note("Microphone off") else message("Microphone off. Turn hands-free back on in Jester.", "done")
            }
            "error" -> { val wasShown = shown; restore(); if (wasShown) message(text) }
            else -> restore()  // not meant for Jester, or nothing heard
        }
    }

    /** Hands-free heard nothing for Jester: back to how the pill was. */
    private fun restore() {
        if (!shown) return
        shown = false
        if (isRunning) return
        if (readyOpen) publish(mapOf("state" to "ready", "text" to readyText(), "reply" to lastReply, "buttons" to listOf("hide")))
        else { publish(mapOf("state" to "hidden")); overlay()?.hideIdle() }
    }

    internal fun message(text: String, state: String = "error") {
        val ov = overlay()
        if (ov == null) { android.widget.Toast.makeText(JesterApp.instance, text, android.widget.Toast.LENGTH_LONG).show(); return }
        val seq = ++readySeq
        readyOpen = false
        shown = true
        publish(mapOf("state" to state, "text" to text.take(120)) + (if (text.length > 120) mapOf("reply" to text.take(600)) else emptyMap()))
        ov.showIdle()
        main.postDelayed({ if (seq == readySeq && !isRunning) { shown = false; publish(mapOf("state" to "hidden")); ov.hideIdle() } },
            if (text.length > 120) 9000L else 4000L)
    }

    /** A reminder when notifications are off: the pill (or a toast) is all there is. */
    fun tellOnPill(text: String) { if (isRunning) note(text) else message(text, "done") }

    /** Hold something on the pill until [uncard]: a scheduled task's countdown. */
    fun card(text: String, reply: String, buttons: List<String>) {
        if (isRunning) return
        readySeq++; readyOpen = false; shown = true
        publish(mapOf("state" to "ready", "text" to text, "reply" to reply, "buttons" to buttons))
        overlay()?.showIdle()
    }

    fun uncard() {
        if (isRunning) return
        if (ListenService.active.value) { shown = false; showReady() } else hideReady()
    }

    fun onListeningStopped() {
        forgetEarly()
        if (keepPill && !isRunning && _hud.value.str("state") != "done") hideReady()
        readyOpen = false
    }

    /** You started (or stopped) talking while a task runs: it waits up to 6 s before its next tap. Any thread. */
    fun hold(on: Boolean, seconds: Double = HOLD_S) {
        val c = control ?: return
        if (!isRunning) return
        if (on) c.hold(seconds) else c.release()
    }

    fun stop(reason: String = "Stopped by you") {
        cancellations.incrementAndGet()
        val clear = Runnable {
            forgetEarly()
            starting = false
            next.drop()
            Scheduled.skip()
            Together.discardWebDraft()
            Talker.stop()
            waitsShown()
        }
        if (Looper.myLooper() == main.looper) clear.run() else main.postAtFrontOfQueue(clear)
        control?.stop()
        answer?.complete(null)
    }

    fun resume() { answer?.complete(true); control?.resume() }

    /** A new instruction while a task runs: it reaches the model on its next turn. */
    fun steer(note: String) { control?.steer(note); control?.resume() }

    /** The user's reply to whatever [pending] shows. */
    fun reply(value: Any?) { answer?.complete(value) }

    internal fun publish(state: Map<String, Any?>) { _hud.value = state }

    private fun <T> ask(p: Pending, timeoutMs: Long? = null, ctl: AgentControl, onTimeout: T, remote: Together.Remote? = null): T {
        val f = CompletableFuture<Any?>()
        answer = f
        _pending.value = p
        when (p) {
            is Pending.Approve -> remote?.asking("approve", p.prompt, p.category, (timeoutMs ?: 60_000) / 1000, f)
            is Pending.Handoff -> remote?.asking("handoff", p.prompt, "", 600, f)
            is Pending.Question -> remote?.asking("ask", p.question, "", 600, f)
            is Pending.Point -> {}
        }
        try {
            val deadline = timeoutMs?.let { System.currentTimeMillis() + it }
            while (true) {
                if (ctl.stopped) return onTimeout
                try {
                    @Suppress("UNCHECKED_CAST")
                    return (f.get(100, TimeUnit.MILLISECONDS) ?: onTimeout) as T
                } catch (e: TimeoutException) {
                    if (deadline != null && System.currentTimeMillis() > deadline) return onTimeout
                }
            }
        } finally {
            _pending.value = null
            answer = null
            remote?.settled()
        }
    }

    private class OverlayInteraction(val context: Context, val scheduled: Boolean, val remote: Together.Remote? = null) : Interaction {
        @Volatile var approved = false

        /** In a scheduled task you may not be looking: a notification too. */
        private fun <T> waitFor(prompt: String, block: () -> T): T {
            if (scheduled) Scheduled.needsYou(prompt)
            try { return block() } finally { if (scheduled) Scheduled.needsNobody() }
        }

        override fun hud(state: Map<String, Any?>) { publish(state); remote?.hud(state) }

        override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean {
            buzz(context)
            say("${prompt.substringBefore("\n\n")} Tap Approve if that's right.")  // only a tap approves, never a voice
            val ms = (maxOf(timeoutS, 15.0) * 1000).toLong() // a phone needs longer than a desktop key press
            return waitFor(prompt) { ask(Pending.Approve(prompt, category, System.currentTimeMillis() + ms), ms, control, false, remote) }.also { if (it) approved = true }
        }

        override fun handoff(prompt: String, control: AgentControl): Boolean {
            buzz(context)
            return waitFor(prompt) { ask(Pending.Handoff(prompt), null, control, false, remote) }
        }

        override fun ask(question: String, control: AgentControl): String? {
            buzz(context)
            say(question)
            context.startActivity(Intent(context, CommandActivity::class.java).putExtra(CommandActivity.EXTRA_QUESTION, question)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return waitFor(question) { ask<Any?>(Pending.Question(question), null, control, null, remote) as? String }
        }

        override fun point(point: Point, label: String, shape: String, control: AgentControl): Boolean =
            ask(Pending.Point(point, label, shape), null, control, false)
    }

    private fun buzz(context: Context) {
        try { context.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createPredefined(VibrationEffect.EFFECT_DOUBLE_CLICK)) } catch (_: Exception) {}
    }

    // ------------------------------------------------------------------ notification with Stop

    private const val NOTIFICATION_ID = 7
    /** How long a task waits at most for the end of what you are saying. */
    const val HOLD_S = 6.0

    private val DEMO_SCRIPT = listOf(
        mapOf("action" to "tap", "target" to mapOf("element" to 1), "reason" to "Opening Mail"),
        mapOf("action" to "tap", "target" to mapOf("element" to 1), "reason" to "New message"),
        mapOf("actions" to listOf(
            mapOf("action" to "type", "target" to mapOf("element" to 1), "text" to "sam@example.com", "reason" to "To: Sam"),
            mapOf("action" to "type", "target" to mapOf("element" to 3), "text" to "Running late, there in 15!", "reason" to "Writing the message"))),
        mapOf("action" to "tap", "target" to mapOf("element" to 4), "reason" to "Sending"),
        mapOf("action" to "done", "summary" to "Sent to Sam", "success" to true),
    ).map { Json.write(it) }

    private fun notify(context: Context, task: String) {
        val stop = PendingIntent.getBroadcast(context, 0, Intent(context, StopReceiver::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val open = PendingIntent.getActivity(context, 1, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(context, JesterApp.CHANNEL_TASK)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Jester is working")
            .setContentText(task.take(80))
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build())
            .build()
        try { context.getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, n) } catch (_: SecurityException) {}
    }

    private fun cancelNotification(context: Context) = context.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION_ID)
}

class StopReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = TaskRunner.stop("Stopped from the notification")
}
