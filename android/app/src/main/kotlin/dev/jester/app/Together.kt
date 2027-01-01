package dev.jester.app

import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.StatFs
import android.os.SystemClock
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.provider.Settings
import android.webkit.MimeTypeMap
import dev.jester.agent.Computer
import dev.jester.agent.Devices
import dev.jester.agent.Json
import dev.jester.agent.Kept
import dev.jester.agent.Peer
import dev.jester.agent.Redact
import dev.jester.agent.TaskResult
import dev.jester.agent.asMap
import dev.jester.agent.list
import dev.jester.agent.num
import dev.jester.agent.str
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import java.io.OutputStream
import java.util.concurrent.CompletableFuture
import kotlin.concurrent.thread

/**
 * This phone and your computer as one: the phone's half of desktop/jester_desktop/together.py. Main thread, except
 * where noted.
 *
 * - "On my computer, …" runs there; how it goes and what it asks shows here.
 * - A task from the computer starts at once while the phone is unlocked. Otherwise a notification waits for your tap:
 *   Jester never unlocks the phone.
 * - What a task asks can be answered on either device. An approval is always your own tap, for that one question.
 */
object Together {
    /** A task of yours that runs on the computer. */
    data class There(val id: String, val text: String, val doing: String = "", val lane: Int? = null)

    /** What a task on the computer asks you. */
    data class Ask(val id: String, val q: String, val kind: String, val prompt: String, val category: String, val details: String,
                   val task: String, val until: Long, val since: Long = SystemClock.uptimeMillis())

    private val voice = WebVoice()
    data class Web(val single: String, val pair: String, val research: String = "Update Jester on the computer.")
    data class External(val id: String, val text: String, val since: Long = SystemClock.elapsedRealtime(), val accepted: Boolean = false,
                        /** The program that asks to see and use this phone itself. Empty: it only gives one task. */
                        val who: String = "")
    private var runningExternal: String? = null
    data class View(val computer: String? = null, val connected: Boolean = false, val there: List<There> = emptyList(),
                    val ask: Ask? = null, val web: Web? = null, val external: External? = null)

    private class Here(val id: String, val text: String, val done: List<Map<String, Any?>>, val kept: Map<String, String>) {
        val since = SystemClock.uptimeMillis()
        var tapOnly = false
        var said = ""
    }

    private class Incoming(val uri: Uri, val name: String, val size: Long, val out: OutputStream) { var got = 0L; var bad = "" }

    private const val KEY = "JESTER_COMPUTER"        // in the encrypted store: it holds the secret of the link
    private const val SETTLE_MS = 700L               // a card that just appeared under your finger isn't answered yet
    private const val CONNECT_MS = 8000L             // Android may need a moment to bring the service back
    private const val DOING_MS = 700L
    private const val MAX_WAITING = 10
    private const val FILE_KEEP_MS = 86_400_000L
    private const val NOTE_ASK = 31
    private const val NOTE_START = 32
    private const val NOTE_TOLD = 33
    const val EXTRA_START = "start_from_computer"
    const val EXTRA_SCREEN = "screen"

    private val app get() = JesterApp.instance
    private val main = Handler(Looper.getMainLooper())
    private val notes get() = app.getSystemService(NotificationManager::class.java)
    private val _view = MutableStateFlow(View())
    val view: StateFlow<View> = _view

    @Volatile private var peer: Peer? = null
    private var conversation: SharedConversation? = null
    internal val reviewing: Boolean get() = conversation?.open == true

    internal fun openConversation(): SharedConversation? {
        if (!_view.value.connected || !open() || TaskRunner.isRunning) return null
        TaskRunner.forgetEarly()
        clearConversation()
        return SharedConversation { send(it) }.also { conversation = it; it.begin() }
    }

    internal fun clearConversation(current: SharedConversation? = conversation, tell: Boolean = true) {
        if (conversation === current) {
            current?.close(tell)
            conversation = null
        }
    }

    private var watching = false
    private val waiting = mutableListOf<Here>()
    private var active: Pair<Here, Remote>? = null
    private val known = LinkedHashSet<String>()      // task ids seen: a task is taken once
    private var told = 0

    // ------------------------------------------------------------------ life

    /** Stay in touch with the computer, if there is one. */
    fun start() {
        val c = saved() ?: return
        if (peer != null) return
        _view.value = View(computer = c.name)
        lateinit var p: Peer
        p = Peer(c, myName(), object : Peer.Listener {
            private fun mine(block: () -> Unit) { main.post { if (peer === p) block() } }
            override fun onMessage(msg: Map<String, Any?>) { if (peer !== p) return
                when (msg.str("t")) {                // files stay in the link's thread, in order with their pieces
                    "file" -> Files.begin(p, msg)
                    "file_end" -> Files.end(p, msg)
                    else -> mine { message(msg) }
                }
            }
            override fun onChunk(fileId: String, data: ByteArray) = Files.chunk(fileId, data)
            override fun onState(connected: Boolean) {
                if (!connected) Files.lost()
                mine {
                    voice.clear()
                    if (!connected) {
                        clearConversation(tell = false)
                        revokeExternal()
                    }
                    _view.value = _view.value.copy(connected = connected, web = null)
                    if (connected) { shared = null; sent = null; sentHistory = null; takes = false; share(); shareHistory(); Files.send(); checkWeb() }
                }
            }
            override fun onComputer(computer: Computer) = mine { save(computer); _view.value = _view.value.copy(computer = computer.name) }
            override fun onForgotten() = mine { drop(); tell("Your computer has forgotten this phone", "Connect it again in Jester → Your computer.") }
        })
        peer = p
        p.idle(!app.getSystemService(PowerManager::class.java).isInteractive)
        p.start()
        TaskRunner.memory.onChange = { main.post { share() } }
        watch()
    }

    /** Pair with the computer that shows [code]. Not on the main thread. Throws PeerError. */
    fun pair(host: String, port: Int, code: String) {
        val was = saved()
        val c = Peer.pair(host, port, code, myName(), was?.id.orEmpty())
        main.post { drop(); save(c); start() }
    }

    fun forget() { peer?.close(goodbye = true); drop() }

    private fun drop() {
        clearConversation(tell = false)
        revokeExternal()
        peer?.close()
        peer = null
        app.keys.remove(KEY)
        waiting.forEach { notes.cancel(it.id, NOTE_START) }
        waiting.clear()
        notes.cancel(NOTE_ASK)
        Files.forget()
        voice.clear()
        _view.value = View()
    }

    /** As after a restart of the app. For the tests. */
    internal fun restart() {
        clearConversation(tell = false)
        revokeExternal()
        peer?.close(); peer = null
        main.removeCallbacks(step)
        waiting.clear(); active = null; known.clear(); shared = null; sent = null; sentHistory = null; takes = false
        voice.clear()
        _view.value = View()
    }

    private fun save(c: Computer) = app.keys.set(KEY, Json.write(mapOf("id" to c.id, "token" to c.token, "print" to c.print,
        "name" to c.name, "host" to c.host, "port" to c.port.toLong(), "away" to c.away)))

    private fun saved(): Computer? {
        val d = Json.parseOrNull(app.keys.get(KEY) ?: return null).asMap() ?: return null
        Redact.remember(d.str("token"))
        return Computer(d.str("id"), d.str("token"), d.str("print"), d.str("name"), d.str("host"), d.num("port")?.toInt() ?: return null,
            d.list("away").map { it.toString() })
    }

    internal fun myName(): String = Devices.cleanName(
        Settings.Global.getString(app.contentResolver, Settings.Global.DEVICE_NAME) ?: "", Build.MODEL ?: "Phone")

    /** Connect again as soon as it can work: the screen came on, or there is a (new) network. */
    private fun watch() {
        if (watching) return
        watching = true
        app.registerReceiver(object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) { peer?.idle(intent.action == Intent.ACTION_SCREEN_OFF) }
        }, IntentFilter().apply { addAction(Intent.ACTION_SCREEN_OFF); addAction(Intent.ACTION_SCREEN_ON) })
        runCatching {
            app.getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) { peer?.nudge() }
            })
        }
    }

    private val name get() = _view.value.computer ?: "your computer"
    private fun send(msg: Map<String, Any?>, keepS: Long = 0) = peer?.send(msg, keepS) ?: false

    // ------------------------------------------------------------------ what you say here

    /** "On my computer, …", "continue this on my computer": the reply, or null if it is about something else. */
    fun handle(text: String, act: Boolean = !app.prefs.showMode): String? {
        voice.handle(text, act)?.let { return it }
        val got = Devices.parse(text, "computer", listOfNotNull(_view.value.computer)) ?: return null
        if (peer == null) return if (got.leading) "No computer is connected yet. Open Jester → Your computer." else null
        return when (got.intent) {
            "stop" -> if (stopThere()) "Stopping it on $name." else "Nothing of yours is running on $name."
            "send" -> "To send a file to $name, open it, tap Share and choose “Your computer”."
            "continue" -> {
                val rec = TaskRunner.handOver() ?: return "There is no task here to pass on."
                give(rec.str("text"), rec.list("done"), Kept.restore(rec["kept"]))
            }
            else -> give(got.text, emptyList())
        }
    }

    internal fun discardWebDraft() = voice.clear()

    fun checkWeb() {
        _view.value = _view.value.copy(web = null)
        if (_view.value.connected) send(mapOf("t" to "web_check"))
    }

    /** A separate message keeps these requests out of the foreground planner on older computers. */
    fun startWeb(tasks: List<String>, research: Boolean = false, automatic: Boolean = false): String {
        if (app.prefs.showMode) return "Switch to Act mode first."
        val v = _view.value
        val status = v.web ?: return "Check the paired computer first."
        if (!v.connected || tasks.size !in 1..2 || tasks.any { it.isBlank() || it.length > 4000 })
            return "Connect the computer and enter one or two tasks of up to 4,000 characters each."
        if (research && tasks.size != 1) return "Give one web research goal."
        val why = if (research) status.research else if (tasks.size == 1) status.single else status.pair
        if (why.isNotBlank()) return why
        if (v.there.size + tasks.size > MAX_WAITING) return "Wait for another task to finish."
        if (tasks.size == 2 && tasks[0].trim().equals(tasks[1].trim(), true)) return "Please give two different tasks."
        val pending = tasks.mapIndexed { i, text -> There(Devices.random(8), text.trim(), lane = if (research) -1 else if (tasks.size == 1) 0 else i + 1) }
        val kind = if (research) "research_start" else "web_start"
        val message = mapOf("t" to kind, "jobs" to pending.map { mapOf("id" to it.id, "text" to it.text) })
        if (!send(if (research && automatic) message + ("automatic" to true) else message))
            return "The computer disconnected. No tasks were queued."
        _view.value = v.copy(there = v.there + pending)
        return ""
    }

    /** Give the computer a task. */
    fun give(text: String, done: List<Any?> = emptyList(), kept: Map<String, String> = emptyMap()): String {
        val id = Devices.random(8)
        val now = send(mapOf("t" to "task", "id" to id, "text" to text, "done" to done) + (if (kept.isEmpty()) emptyMap() else mapOf("kept" to kept)), Devices.int("task_wait_s").toLong())
        _view.value = _view.value.run { copy(there = (there + There(id, text)).takeLast(MAX_WAITING)) }
        return if (now) "Working on it on $name: $text" else "$name isn't connected right now. It starts when it is (within an hour): $text"
    }

    fun stopResearchWorker(id: String, number: Int): Boolean =
        number in 1..3 && _view.value.there.any { it.id == id && it.lane == -1 } &&
            send(mapOf("t" to "research_stop", "id" to id, "number" to number))

    /** Stop one task on the computer, or all of yours. */
    fun stopThere(id: String? = null): Boolean {
        val these = _view.value.there.filter { id == null || it.id == id }
        for (t in these) {
            // A task can already be running before its acknowledgement reaches this phone.
            peer?.dropKept { it.str("t") == "task" && it.str("id") == t.id }
            send(mapOf("t" to "stop", "id" to t.id), 600)
            gone(t.id)
        }
        return these.isNotEmpty()
    }

    private fun gone(id: String) {
        _view.value = _view.value.run { copy(there = there.filter { it.id != id }) }
        if (_view.value.ask?.id == id) close()
    }

    // ------------------------------------------------------------------ messages

    internal fun message(msg: Map<String, Any?>) {
        when (msg.str("t")) {
            "conversation" -> conversation?.let {
                if (_view.value.connected && open() && !TaskRunner.isRunning) it.receive(msg)
                else clearConversation()
            }
            "web_status" -> if (_view.value.connected && msg["single"] is String && msg["pair"] is String)
                _view.value = _view.value.copy(web = Web(msg.str("single"), msg.str("pair"),
                    msg["research"] as? String ?: "Update Jester on the computer."))
            "external_request" -> requestExternal(msg)
            "external_start" -> startExternal(msg.str("id"))
            "external_stop" -> revokeExternal(msg.str("id"))
            "hands_request" -> requestHands(msg)
            "hands_do" -> hands?.ask(msg)
            "hands_cancel" -> hands?.cancel(msg)
            "hands_stop" -> revokeExternal(msg.str("id"))
            "task" -> take(msg)
            "stop" -> stopHere(msg.str("id"))
            "answer" -> active?.second?.answer(msg)
            "state" -> state(msg)
            "ask" -> asked(msg)
            "asked" -> if (_view.value.ask?.q == msg.str("q")) close()
            "note" -> tell(msg.str("title").ifEmpty { "From $name" }, msg.str("text"))
            "memory" -> merge(msg)
            "history" -> { takes = msg["takes"] == true; Asked.merge(msg); shareHistory() }
            "file_got" -> Files.got(msg)
        }
    }

    private fun state(msg: Map<String, Any?>) {
        val id = msg.str("id")
        val task = _view.value.there.firstOrNull { it.id == id }
        if (msg.str("state") != "ended") {
            _view.value = _view.value.run { copy(there = there.map { if (it.id == id) it.copy(doing = msg.str("text").take(160)) else it }) }
            return
        }
        gone(id)
        if (task?.lane != null && _view.value.there.none { it.lane != null }) checkWeb()
        if (msg.str("status") == "stopped" && task == null) return           // you stopped it from here
        val ok = msg["ok"] == true
        val text = msg.str("text").ifEmpty { task?.text.orEmpty() }
        tell(if (ok) "Done on $name" else "It didn't finish on $name", text)
        TaskRunner.say(text)
    }

    // ------------------------------------------------------------------ the computer asks you something

    private val expire = Runnable { if ((_view.value.ask?.until ?: Long.MAX_VALUE) <= SystemClock.uptimeMillis()) close() }

    private fun asked(msg: Map<String, Any?>) {
        val kind = msg.str("kind")
        if (kind !in setOf("approve", "handoff", "ask") || msg.str("q").isEmpty()) return
        val left = (msg.num("left_s") ?: 60.0).coerceIn(5.0, 600.0)
        val a = Ask(msg.str("id"), msg.str("q"), kind, msg.str("prompt").take(600), msg.str("category"), msg.str("details").take(1500),
            msg.str("task").take(300), SystemClock.uptimeMillis() + (left * 1000).toLong())
        _view.value = _view.value.copy(ask = a)
        main.postDelayed(expire, (left * 1000).toLong() + 50)
        // No Approve button on the notification: what is to be approved has to be read first, in the app.
        post(null, NOTE_ASK, Scheduled.builder("$name needs you", a.prompt, JesterApp.CHANNEL_REMIND).setContentIntent(open("computer")).setTimeoutAfter((left * 1000).toLong()))
        TaskRunner.say(a.prompt)
    }

    private fun close() {
        _view.value = _view.value.copy(ask = null)
        notes.cancel(NOTE_ASK)
    }

    /** Your tap or answer. Null, or why it doesn't count: only you answer, never a task that is tapping on this phone. */
    fun answer(a: Ask, kind: String, text: String = ""): String? {
        if (_view.value.ask?.q != a.q) return "That question is over"
        if (SystemClock.uptimeMillis() - a.since < SETTLE_MS) return ""
        val service = JesterService.instance
        if (kind == "approve" && (TaskRunner.isRunning || (service != null && SystemClock.uptimeMillis() < service.injectingUntil)))
            return "Jester is using this phone right now. Stop it first, or approve on the computer."
        if (!send(mapOf("t" to "answer", "id" to a.id, "q" to a.q, "kind" to kind, "text" to text.take(4000)), 30)) return "$name isn't connected right now"
        close()
        return null
    }

    // ------------------------------------------------------------------ a task from the computer

    private val step = Runnable { next() }
    private fun again(ms: Long) { main.removeCallbacks(step); main.postDelayed(step, ms) }

    private fun open(): Boolean = app.getSystemService(PowerManager::class.java).isInteractive &&
        !app.getSystemService(KeyguardManager::class.java).isKeyguardLocked

    // This protocol is deliberately distinct from "task", which can start without a tap.
    private fun externalAvailable() = peer?.connected == true && open() && !app.prefs.showMode &&
        !TaskRunner.isRunning && !Scheduled.counting && JesterService.instance != null && waiting.isEmpty() &&
        active == null && runningExternal == null && _view.value.ask == null

    private fun reportExternal(id: String, status: String, res: TaskResult? = null) {
        send(mapOf("t" to "external_state", "id" to id, "state" to status,
            "ok" to (res?.success == true), "text" to res?.summary.orEmpty().take(1000),
            "steps" to (res?.steps ?: 0), "calls" to (res?.usage?.calls ?: 0),
            "cost" to res?.usage?.costUsd, "unpriced" to (res?.usage?.unknownCostCalls ?: 0),
            "verified" to res?.verified))
    }

    private fun revokeExternal(id: String? = null) {
        val ui = _view.value
        if (id == null || ui.external?.id == id) {
            if (ui.external?.who?.isNotEmpty() == true) notes.cancel(NOTE_ASK)
            _view.value = ui.copy(external = null)
        }
        runningExternal?.let {
            if (id == null || it == id) {
                runningExternal = null
                TaskRunner.stopExternal(it)
            }
        }
    }

    private fun requestExternal(msg: Map<String, Any?>) {
        val id = msg.str("id")
        val text = msg.str("text")
        if (!Regex("[a-f0-9]{16}").matches(id) || !known.add(id)) return
        while (known.size > 200) known.remove(known.first())
        if (!externalAvailable() || _view.value.external != null || text.isBlank() || text.length > 1000 ||
            text.any { it.isISOControl() || it.category == CharCategory.FORMAT }) return reportExternal(id, "unavailable")
        val req = External(id, text)
        _view.value = _view.value.copy(external = req)
        reportExternal(id, "pending")
        main.postDelayed({
            if (_view.value.external?.id == id) {
                revokeExternal(id)
                reportExternal(id, "expired")
            }
        }, 60_000)
    }

    // ------------------------------------------------------------------ a program that uses this phone itself

    private var hands: Hands? = null

    private fun reportHands(id: String, state: String, leftS: Long = 0) {
        send(mapOf("t" to "hands_state", "id" to id, "state" to state, "left_s" to leftS))
    }

    private fun requestHands(msg: Map<String, Any?>) {
        val id = msg.str("id")
        val who = msg.str("who").trim()
        if (!Regex("[a-f0-9]{16}").matches(id) || !known.add(id)) return
        while (known.size > 200) known.remove(known.first())
        if (!externalAvailable() || _view.value.external != null || who.isEmpty() || who.length > 60 ||
            who.any { it.isISOControl() || it.category == CharCategory.FORMAT }) return reportHands(id, "unavailable")
        _view.value = _view.value.copy(external = External(id, "", who = who))
        reportHands(id, "pending")
        // No Allow on the notification: what is allowed has to be read first, in the app.
        post(null, NOTE_ASK, Scheduled.builder("$who wants to use this phone", "Tap to decide", JesterApp.CHANNEL_REMIND)
            .setContentIntent(open("computer")).setTimeoutAfter(60_000))
        main.postDelayed({
            if (_view.value.external?.id == id) {
                revokeExternal(id)
                reportHands(id, "expired")
            }
        }, 60_000)
    }

    /** Your tap. [minutes] 0: no. */
    fun decideHands(req: External, minutes: Int) {
        if (_view.value.external !== req || req.who.isEmpty()) return
        val age = SystemClock.elapsedRealtime() - req.since
        if (minutes > 0 && age < SETTLE_MS) return
        _view.value = _view.value.copy(external = null)
        notes.cancel(NOTE_ASK)
        if (minutes <= 0) return reportHands(req.id, "denied")
        if (!externalAvailable() || age >= 60_000) return reportHands(req.id, "unavailable")
        val h = Hands(req.id) { send(it) }
        val error = TaskRunner.startHands(req.id, req.who, h.wishes) {
            if (runningExternal == req.id) runningExternal = null
            if (hands === h) hands = null
            reportHands(req.id, "off")
        }
        if (error != null) return reportHands(req.id, "unavailable")
        runningExternal = req.id
        hands = h
        reportHands(req.id, "on", minutes * 60L)
        main.postDelayed({ revokeExternal(req.id) }, minutes * 60_000L)
        MainActivity.current?.moveTaskToBack(true)        // it is never shown Jester itself
    }

    fun decideExternal(req: External, allow: Boolean) {
        if (_view.value.external !== req || req.who.isNotEmpty()) return
        val age = SystemClock.elapsedRealtime() - req.since
        if (!allow || !externalAvailable() || age >= 60_000) {
            revokeExternal(req.id)
            return reportExternal(req.id, "denied")
        }
        if (age < SETTLE_MS || req.accepted) return
        _view.value = _view.value.copy(external = req.copy(accepted = true))
        reportExternal(req.id, "approved")
    }

    private fun startExternal(id: String) {
        val req = _view.value.external ?: return
        if (req.id != id || !req.accepted || req.who.isNotEmpty()) return
        _view.value = _view.value.copy(external = null)
        if (!externalAvailable() || SystemClock.elapsedRealtime() - req.since >= 60_000)
            return reportExternal(id, "unavailable")
        runningExternal = id
        val error = TaskRunner.startExternal(id, req.text) { result ->
            if (runningExternal == id) {
                runningExternal = null
                reportExternal(id, result?.status ?: "failed", result)
            }
        }
        if (error != null) {
            runningExternal = null
            reportExternal(id, "failed")
        } else reportExternal(id, "running")
    }

    private fun take(msg: Map<String, Any?>) {
        val id = msg.str("id")
        val text = msg.str("text").trim().split(Regex("\\s+")).joinToString(" ").take(4000)
        if (id.isEmpty() || text.isEmpty() || !known.add(id)) return
        while (known.size > 200) known.remove(known.first())
        val done = msg.list("done").mapNotNull { it.asMap() }.take(60).mapIndexed { n, d ->
            mapOf("step" to (n + 1).toLong(), "did" to d.str("did").take(300), "approved" to d.str("approved").take(40)) }
        val h = Here(id, text, done, Kept.restore(msg["kept"]))
        if (waiting.size >= MAX_WAITING) return ended(h, false, "failed", "There is already a lot waiting on the phone.")
        waiting += h
        next()
    }

    private fun say(h: Here, text: String) {
        if (h.said == text) return
        h.said = text
        send(mapOf("t" to "state", "id" to h.id, "state" to "waiting", "text" to text))
    }

    private fun ended(h: Here, ok: Boolean, status: String, text: String, steps: Int = 0) {
        waiting -= h
        notes.cancel(h.id, NOTE_START)
        send(mapOf("t" to "state", "id" to h.id, "state" to "ended", "ok" to ok, "status" to status, "text" to text.take(1000), "steps" to steps.toLong()), 86_400)
    }

    /** Start the first task that waits, once the screen is free. */
    private fun next() {
        val limit = Devices.int("task_wait_s") * 1000L
        waiting.filter { SystemClock.uptimeMillis() - it.since > limit }.forEach { ended(it, false, "failed", "Nobody started it on the phone.") }
        if (waiting.isEmpty()) return
        val h = waiting.firstOrNull { !it.tapOnly } ?: return again(60_000)
        if (h.done.isEmpty()) Scheduled.handle(h.text)?.let { ended(h, true, "done", it); return next() }    // a reminder needs no screen
        if (!open()) {
            h.tapOnly = true
            say(h, "The phone is locked. Unlock it and tap Jester's notification.")
            val skip = PendingIntent.getBroadcast(app, h.id.hashCode(), Intent(app, TogetherReceiver::class.java).putExtra(EXTRA_START, h.id),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            post(h.id, NOTE_START, Scheduled.builder("From $name: ${h.text}", "Tap to start.", JesterApp.CHANNEL_REMIND)
                .setContentIntent(PendingIntent.getActivity(app, h.id.hashCode(), Intent(app, MainActivity::class.java).putExtra(EXTRA_START, h.id)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
                .setDeleteIntent(skip).addAction(Notification.Action.Builder(null, "Skip", skip).build()))
            return next()
        }
        if (TaskRunner.isRunning || Scheduled.counting) { say(h, "The phone is busy. It starts right after."); return again(1500) }
        if (JesterService.instance == null) {
            if (SystemClock.uptimeMillis() - h.since < CONNECT_MS) return again(1000)
            ended(h, false, "failed", "Jester is off in the phone's Accessibility settings. Turn it on there and try again.")
            return next()
        }
        launch(h)
    }

    private fun launch(h: Here) {
        waiting -= h
        notes.cancel(h.id, NOTE_START)
        val remote = Remote(h.id, h.text)
        active = h to remote
        val err = TaskRunner.startFromComputer(app, h.text, h.done, h.kept, remote) { res: TaskResult? ->
            active = null
            if (res == null || res.status == "stopped") ended(h, false, "stopped", "Stopped on the phone")
            else ended(h, res.success, res.status, res.summary, res.steps)
        } ?: return
        active = null
        ended(h, false, "failed", err)
        next()
    }

    /** You tapped the notification. Null, or what is wrong. */
    fun startTapped(id: String): String? {
        val h = waiting.firstOrNull { it.id == id } ?: return "That task isn't waiting any more"
        h.tapOnly = false
        waiting -= h; waiting.add(0, h)
        notes.cancel(id, NOTE_START)
        again(600)                                   // Jester's own screen is moving out of the way
        return null
    }

    fun skip(id: String) { waiting.firstOrNull { it.id == id }?.let { ended(it, false, "stopped", "Skipped on the phone") } }

    private fun stopHere(id: String) {
        waiting.firstOrNull { it.id == id }?.let { return ended(it, false, "stopped", "Stopped by you") }
        if (active?.first?.id == id) TaskRunner.stop("Stopped from $name")
    }

    /** Any task on this phone ended. */
    fun taskEnded() { if (waiting.isNotEmpty()) again(1500) }

    /** What a task from the computer shows and asks, on the computer too. Called from the task's thread. */
    class Remote internal constructor(private val id: String, private val title: String) {
        private var said = ""
        private var saidAt = 0L
        private var details = ""
        @Volatile private var open: Triple<String, String, CompletableFuture<Any?>>? = null

        fun hud(state: Map<String, Any?>) {
            details = state.str("reply")
            val text = state.str("text")
            val now = SystemClock.uptimeMillis()
            if (state.str("state") !in setOf("thinking", "acting") || text.isEmpty() || text == said || now - saidAt < DOING_MS) return
            said = text; saidAt = now
            send(mapOf("t" to "state", "id" to id, "state" to "running", "text" to text.take(160)))
        }

        fun asking(kind: String, prompt: String, category: String, leftS: Long, answer: CompletableFuture<Any?>) {
            if (kind == "approve" && !app.prefs.approveElsewhere) {
                send(mapOf("t" to "note", "title" to "Your phone needs you", "text" to prompt.take(300)), 600)
                return
            }
            val q = Devices.random(6)
            open = Triple(q, kind, answer)
            send(mapOf("t" to "ask", "id" to id, "q" to q, "kind" to kind, "task" to title.take(300), "prompt" to prompt.take(600), "category" to category,
                "details" to details.take(1500), "left_s" to leftS), leftS)
        }

        fun settled() {
            val q = open?.first ?: return
            open = null
            // Never sent: never mind. Sent, but the computer's "got it" isn't here yet: it still has to hear that this is over.
            val p = peer ?: return
            if (p.dropKept { it.str("q") == q } == 0 || p.connected) send(mapOf("t" to "asked", "id" to id, "q" to q), 600)
        }

        fun answer(msg: Map<String, Any?>) {
            val (q, kind, f) = open ?: return
            if (msg.str("q") != q) return            // an answer counts for its own question only
            when (kind to msg.str("kind")) {
                "approve" to "approve", "handoff" to "resume" -> f.complete(true)
                "approve" to "cancel", "handoff" to "stop" -> f.complete(false)
                "ask" to "answer" -> f.complete(msg.str("text").take(4000))
                "ask" to "stop" -> f.complete(null)
            }
        }
    }

    // ------------------------------------------------------------------ memory

    private var shared: Any? = null                  // what the computer knows
    private var sent: Any? = null                    // what it was told last

    private fun share() {
        if (!_view.value.connected || !app.prefs.shareMemory || !app.prefs.memoryOn) return
        val now = TaskRunner.memory.share()
        if (now == shared || now == sent) return
        sent = now
        send(mapOf("t" to "memory") + now)
    }

    private fun merge(msg: Map<String, Any?>) {
        if (!app.prefs.shareMemory || !app.prefs.memoryOn) return
        TaskRunner.memory.merge(msg)
        shared = mapOf("facts" to msg.list("facts"), "gone" to (msg["gone"].asMap() ?: emptyMap<String, Any?>()))
        share()
    }

    // ------------------------------------------------------------------ history

    private var sentHistory: Any? = null                    // which exchanges and deletions the computer was told last (no words)
    private var takes = false                               // the computer said, in this connection, that it wants what you asked

    /** Any thread. */
    fun historyChanged() { main.post { shareHistory() } }

    /**
     * What you deleted, always: the computer may still have it from before. What you asked, only if you share it here and the computer
     * said, in this connection, that it is on there too. So the first message never has any words, and an old computer gets none.
     */
    private fun shareHistory() {
        if (!_view.value.connected) return
        val on = Asked.sharing()
        val now = Asked.history().share(goneOnly = !(on && takes))
        val told = listOf(on, now.list("entries").map { it.asMap()!!.str("id") }, now["gone"], now["cleared"])
        if (told == sentHistory) return
        val was = sentHistory
        sentHistory = told
        if (on || was != null || now["gone"].asMap().orEmpty().isNotEmpty() || now.num("cleared") != 0.0) send(mapOf("t" to "history", "takes" to on) + now)
    }

    // ------------------------------------------------------------------ files

    fun files(uris: List<Uri>, text: String?): Int = Files.add(uris, text)

    /** Any thread. */
    private object Files {
        private val lock = Any()
        private val coming = HashMap<String, Incoming>()
        private val going = HashMap<String, File>()  // file id -> its folder in the outbox
        private val outbox get() = File(app.filesDir, "outbox")

        // ---------------------------------------------------------------- to the computer

        /** Copy what you shared (Android lets us read it only now) and send it, now or when the computer is there. */
        fun add(uris: List<Uri>, text: String?): Int {
            var n = 0
            fun put(name: String, write: (OutputStream) -> Unit) {   // in the outbox only once it is whole
                val id = "${System.currentTimeMillis()}-${Devices.random(3)}"
                val tmp = File(app.cacheDir, id).also { it.mkdirs() }
                try {
                    File(tmp, plain(name)).outputStream().use(write)
                    outbox.mkdirs()
                    if (tmp.renameTo(File(outbox, id))) n++
                } finally { tmp.deleteRecursively() }
            }
            for (u in uris) {
                if (u.scheme != "content") continue  // never a path: that could name Jester's own files
                val name = app.contentResolver.query(u, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) c.getString(0) else null } ?: u.lastPathSegment.orEmpty()
                app.contentResolver.openInputStream(u)?.use { input -> put(name) { input.copyTo(it) } }
            }
            if (uris.isEmpty() && !text.isNullOrBlank()) put("Shared text.txt") { it.write(text.toByteArray()) }
            main.post { send() }
            return n
        }

        fun send() {
            val p = peer ?: return
            thread(isDaemon = true, name = "jester-files") {
                synchronized(lock) {
                    for (dir in outbox.listFiles().orEmpty().sortedBy { it.name }) {
                        if (dir in going.values) continue
                        val f = dir.listFiles()?.firstOrNull()
                        if (f == null || System.currentTimeMillis() - dir.lastModified() > FILE_KEEP_MS) { dir.deleteRecursively(); continue }
                        if (f.length() > Devices.int("max_file_mb") * 1_000_000L) {
                            tell("A file wasn't sent", "${f.name} is too big"); dir.deleteRecursively(); continue
                        }
                        val id = p.sendFile(f.name, f.length(), f.inputStream()) ?: break
                        going[id] = dir
                    }
                }
            }
        }

        fun got(msg: Map<String, Any?>) {
            val dir = synchronized(lock) { going.remove(msg.str("id")) } ?: return
            val file = dir.listFiles()?.firstOrNull()?.name.orEmpty()
            dir.deleteRecursively()
            if (msg["ok"] == true) tell("Sent to $name", file) else tell("A file wasn't sent", "$file: ${msg.str("text").ifEmpty { "the computer could not save it" }}")
        }

        fun forget() { synchronized(lock) { going.clear() }; outbox.deleteRecursively() }

        // ---------------------------------------------------------------- from the computer, into Download/Jester

        fun begin(p: Peer, msg: Map<String, Any?>) {
            val id = msg.str("id")
            val size = msg.num("size")?.toLong() ?: -1
            val file = plain(msg.str("name"))
            fun no(why: String) { p.send(mapOf("t" to "file_got", "id" to id, "ok" to false, "text" to why), 600) }
            if (size < 0 || size > Devices.int("max_file_mb") * 1_000_000L) return no("it is too big")
            if (StatFs(Environment.getDataDirectory().path).availableBytes < size + 200_000_000) return no("there isn't enough room on the phone")
            try {
                val uri = app.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, file)
                    MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.substringAfterLast('.', "").lowercase())?.let { put(MediaStore.Downloads.MIME_TYPE, it) }
                    put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/Jester")
                    put(MediaStore.Downloads.IS_PENDING, 1)
                })!!
                synchronized(lock) { coming[id] = Incoming(uri, file, size, app.contentResolver.openOutputStream(uri)!!) }
            } catch (e: Exception) {
                no("the phone could not save it")
            }
        }

        fun chunk(id: String, data: ByteArray) {
            val i = synchronized(lock) { coming[id] } ?: return
            if (i.bad.isNotEmpty()) return
            i.got += data.size
            i.bad = if (i.got > i.size) "more arrived than was announced"
                else try { i.out.write(data); "" } catch (e: Exception) { "the phone could not save it" }
        }

        fun end(p: Peer, msg: Map<String, Any?>) {
            val i = synchronized(lock) { coming.remove(msg.str("id")) } ?: return
            var bad = i.bad.ifEmpty { if (msg["ok"] == true && i.got == i.size) "" else "it didn't arrive whole" }
            try {
                i.out.close()
                if (bad.isEmpty()) app.contentResolver.update(i.uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
            } catch (e: Exception) { bad = "the phone could not save it" }
            if (bad.isNotEmpty()) runCatching { app.contentResolver.delete(i.uri, null, null) }
            p.send(mapOf("t" to "file_got", "id" to msg.str("id"), "ok" to bad.isEmpty(), "text" to bad), 600)
            if (bad.isEmpty()) main.post {
                tell("From $name: ${i.name}", "In Downloads → Jester. Tap to see it.",
                    PendingIntent.getActivity(app, 6, Intent(android.app.DownloadManager.ACTION_VIEW_DOWNLOADS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE))
            }
        }

        /** The connection broke: half a file is no file, and what was on its way goes again. */
        fun lost() = synchronized(lock) {
            coming.values.forEach { i -> runCatching { i.out.close() }; runCatching { app.contentResolver.delete(i.uri, null, null) } }
            coming.clear()
            going.clear()
        }

        /** A plain file name, whatever it was called. */
        private fun plain(raw: String): String = raw.replace(Regex("[\\x00-\\x1f\\x7f<>:\"/\\\\|?*]"), "_").trim(' ', '.').takeLast(120).ifEmpty { "file" }
    }

    // ------------------------------------------------------------------ notifications

    private fun open(screen: String) = PendingIntent.getActivity(app, 2, Intent(app, MainActivity::class.java).putExtra(EXTRA_SCREEN, screen)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    private fun tell(title: String, text: String, tap: PendingIntent? = null) {
        post("told${told++ % 5}", NOTE_TOLD, Scheduled.builder(title, text, JesterApp.CHANNEL_REMIND).apply { if (tap != null) setContentIntent(tap) })
        if (!notes.areNotificationsEnabled()) main.post { TaskRunner.tellOnPill("$title: $text") }
    }

    private fun post(tag: String?, id: Int, b: Notification.Builder) = Scheduled.post(tag, id, b)
}

/** Skip on the notification of a task from the computer. */
class TogetherReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) { intent.getStringExtra(Together.EXTRA_START)?.let { Together.skip(it) } }
}
