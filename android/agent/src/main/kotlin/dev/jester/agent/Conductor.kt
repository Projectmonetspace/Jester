package dev.jester.agent

/**
 * What a new message means while a task runs: a correction for it, the next task, another task instead, or stop. The same as
 * jester_core.conductor; both read spec/conductor.json and run spec/fixtures/conductor.json. A clear message is decided here at once;
 * anything else costs one short text-only model call, and [fallback] decides if nobody answers in time.
 */
object Conductor {
    /** [intent]: steer, queue, replace, stop, cancel, clear, or same (you said it again). [index]: which waiting task, for cancel. */
    data class Route(val intent: String, val text: String = "", val index: Int? = null, val source: String = "rule")

    private val INTENTS = setOf("steer", "queue", "replace", "stop", "cancel", "clear")
    private val s by lazy { Spec.loadJson("conductor.json") }
    private val rx = HashMap<String, Regex>()
    private fun rx(key: String): Regex = synchronized(rx) { rx.getOrPut(key) { Rx.u(s.str(key), ignoreCase = true) } }
    private val tasks by lazy { s.strings("task").map { Rx.u(it, ignoreCase = true) } }
    private val WORD = Rx.u("[\\p{L}\\p{M}\\p{N}_]+")

    private fun one(text: String) = text.trim().split(Rx.u("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
    private fun bare(text: String) = WORD.findAll(rx("task_lead").replace(text.lowercase(), "")).joinToString(" ") { it.value }

    /** A task of its own ("open YouTube", "search for cats"), without its "and also": nothing in it points at the task that is running. */
    fun newTask(message: String): String? {
        val m = rx("task_lead").replace(one(message), "").trim(' ', ',').ifEmpty { message }
        return m.takeIf { t -> tasks.any { it.containsMatchIn(t.trimEnd(' ', '.', '!', '?')) } && !rx("refers").containsMatchIn(t) }
    }

    /** An order that needs no thinking: a new task, a stop, "go back". */
    fun plain(message: String, platform: String = "android"): Boolean = one(message).let {
        newTask(it) != null || rx("clear").containsMatchIn(it) || rx("stop").containsMatchIn(it) || Fastpath.whileBusy(it, platform) != null }

    /** Local rules for clear messages while a task runs. Null: ask the model. */
    fun quick(message: String, queued: List<String>, current: String = "", platform: String = "android"): Route? {
        val m = one(message)
        if (m.isEmpty()) return null
        if (rx("clear").containsMatchIn(m)) return Route("clear")
        if (rx("stop").containsMatchIn(m) || Wake.isStop(m)) return Route("stop")
        Fastpath.whileBusy(m, platform)?.let { return Route(if (it == "now") "steer" else "replace", m) }
        if (rx("queue").containsMatchIn(m)) return Route("queue", rx("queue").replaceFirst(m, "").trimStart(' ', ',', ':').ifEmpty { m })
        val rep = rx("replace").matchAt(m, 0)
        if (rep != null && rx("instead").containsMatchIn(m) && m.split(" ").size >= 3)
            return Route("replace", rx("instead").replace(m.substring(rep.range.last + 1), "").trim(' ', ',', '.').ifEmpty { m })
        rx("no").matchAt(m, 0)?.let { no -> newTask(m.substring(no.range.last + 1))?.let { return Route("replace", it) } }
        newTask(m)?.let { task ->
            val said = bare(task)
            // It took too long, so you said it again.
            return Route(if (queued.any { bare(it) == said } || (bare(current) + " ").startsWith("$said ")) "same" else "queue", task)
        }
        val said = bare(m)
        if (said.isNotEmpty() && (listOf(current) + queued).any { bare(it) == said }) return Route("same", m)
        return if (rx("steer_now").containsMatchIn(m)) Route("steer", m) else null
    }

    /** When the model can't be asked: short corrections steer, anything like a task waits its turn. */
    fun fallback(message: String): Route = one(message).let { Route(if (rx("steer").containsMatchIn(it) || it.split(" ").size <= 3) "steer" else "queue", it) }

    fun parse(text: String, message: String, queued: Int): Route {
        val a = text.indexOf('{'); val b = text.lastIndexOf('}')
        require(a in 0 until b) { "no JSON in reply" }
        val data = Json.parse(text.substring(a, b + 1)).asMap() ?: throw IllegalArgumentException("not an object")
        var intent = data["intent"]?.toString()?.trim()?.lowercase() ?: ""
        if (intent == "cancel_queued" || intent == "remove") intent = "cancel"
        require(intent in INTENTS) { "unknown intent '$intent'" }
        val out = data["text"]?.toString()?.trim().orEmpty().ifEmpty { message }
        if (intent != "cancel") return Route(intent, out, null, "model")
        if (queued == 0) return Route("steer", message, null, "model")
        val i = data["index"]?.toString()?.toDoubleOrNull()?.toInt()?.minus(1)
        return Route(intent, out, if (i != null && i in 0 until queued) i else queued - 1, "model")     // "cancel that": most often the last one
    }

    /** The whole decision; it can take up to [timeoutS], so not on the main thread. [router] null: no model may be asked. */
    fun route(message: String, current: String, queued: List<String>, router: Router?, timeoutS: Double = 3.0): Route {
        quick(message, queued, current)?.let { return it }
        if (router != null) try {
            val lines = listOf("Current task: ${current.ifEmpty { "(none)" }}") +
                queued.mapIndexed { i, q -> "Queued ${i + 1}: $q" }.ifEmpty { listOf("Queued: (none)") } + "New message: $message"
            val until = System.nanoTime() + (timeoutS * 1e9).toLong()
            val r = router.complete("planner", listOf(Message("system", s.str("prompt").replace("{device}", "phone"), cache = true),
                Message("user", lines.joinToString("\n"))), maxTokens = 120, jsonMode = true, temperature = 0.0, cancel = { System.nanoTime() > until })
            return parse(r.response.text, message, queued.size)
        } catch (e: Exception) { /* the simple rule answers too */ }
        return fallback(message)
    }
}

/** What waits for the running task to end, and what to do with each new message (the phone's part of the desktop's Session). Not thread-safe. */
class NextTasks(private val most: Int = 20) {
    enum class Do { NOTHING, STEER, START, STOP }

    /** [START]: nothing is running, so begin the first one that waits. [STOP]: end the running task; [ended] tells what comes next. */
    data class What(val todo: Do, val note: String = "", val text: String = "")

    private val waiting = ArrayDeque<Pair<String, String>>()          // task to mode ("act" or "point")
    private var goOn = false                                          // the running task was stopped by a message: what waits still counts
    val texts: List<String> get() = waiting.map { it.first }

    fun take(r: Conductor.Route, mode: String, running: Boolean): What = when (r.intent) {
        "steer" -> if (running) What(Do.STEER, "Noted: ${r.text}", r.text) else add(r.text, mode, running)
        "same" -> if (!running) add(r.text, mode, running) else What(Do.NOTHING, if (waiting.any { it.first.equals(r.text, true) }) "Already on the list: ${r.text}" else "I'm on it")
        "queue" -> add(r.text, mode, running)
        "replace" -> { waiting.addFirst(r.text to mode); if (running) end("Switching to: ${r.text}") else What(Do.START) }
        "stop" -> if (running) end("Stopped that" + if (waiting.isEmpty()) "" else "; ${waiting.size} still waiting") else What(Do.NOTHING)
        "cancel" -> r.index?.takeIf { it in waiting.indices }?.let { What(Do.NOTHING, "Dropped: ${waiting.removeAt(it).first}") } ?: What(Do.NOTHING)
        "clear" -> { waiting.clear(); if (running) end("Stopped, and cleared the list") else What(Do.NOTHING, "Cleared the list") }
        else -> What(Do.NOTHING)
    }

    private fun end(note: String): What { goOn = true; return What(Do.STOP, note) }

    private fun add(text: String, mode: String, running: Boolean): What {
        if (waiting.size >= most) return What(Do.NOTHING, "The list is full; say “clear the list” to start over")
        waiting.addLast(text to mode)
        return if (running) What(Do.NOTHING, if (waiting.size == 1) "Next up: $text" else "Queued (${waiting.size}): $text") else What(Do.START)
    }

    /** You pressed Stop: nothing that waits is started any more. */
    fun drop() { waiting.clear(); goOn = false }

    fun next(): Pair<String, String>? = waiting.removeFirstOrNull()

    /** The task ended with this [status]: the next one, or null if you stopped it or nothing waits. */
    fun ended(status: String?): Pair<String, String>? {
        val on = goOn; goOn = false
        return if (status != "stopped" || on) next() else null
    }
}
