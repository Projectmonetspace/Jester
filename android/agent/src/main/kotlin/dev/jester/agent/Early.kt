package dev.jester.agent

/** When things happened for one sentence, from your last word to the app on the screen (jester_core.stats.Moments). */
class Moments(vararg at: Pair<String, Double>) {
    private val at = java.util.concurrent.ConcurrentHashMap(at.toMap())

    fun mark(name: String, now: Double = (System.nanoTime() / 1e6)) { at.putIfAbsent(name, now) }

    /** Milliseconds since you stopped speaking, or since the task was there when you typed it. */
    fun ms(): Map<String, Double> {
        val zero = ORDER.firstNotNullOfOrNull { at[it] } ?: 0.0
        return ORDER.filter { at.containsKey(it) }.associateWith { pyRound(at.getValue(it) - zero, 1) }
    }

    companion object {
        /** You stopped speaking, your words were text, the first action began, the app's window was there. */
        val ORDER = listOf("spoken", "heard", "text", "act", "window")
    }
}

/**
 * "Jester, open Chrome and …" may open Chrome at the "and", and "Jester, open Chrome" when nothing follows. This follows one sentence through the unfinished texts of the phone's
 * own speech recogniser; [Clauses.Early] decides. Nothing more is recorded or sent for it: they are texts of what it hears anyway.
 */
class EarlyListener(private val rules: HandsFreeRules, private val apps: () -> List<String>, private val clock: () -> Double = { System.nanoTime() / 1e9 }) {
    /** An app to open now, and the apps there were to choose from. */
    data class Found(val place: Int, val have: List<String>) { val app: String get() = have[place] }

    private var early: Clauses.Early? = null
    private var have: List<String> = emptyList()
    private var began = 0.0
    private var done = false

    /** A new sentence. */
    fun begin() { early = null; done = false }

    /** The sentence so far. Returns an app once at most. */
    fun partial(text: String): Found? {
        if (done) return null
        val said = rules.ahead(text) ?: return null       // not for Jester, so far
        val e = early ?: apps().let { have = it; began = clock(); Clauses.Early(it) }.also { early = it }
        val found = e.feed(said, said, clock() - began)
        done = e.over
        return found?.let { Found(it, have) }
    }

    /** You stopped speaking: was that "open <app>" and no more? */
    fun end(): Found? {
        if (done) return null
        done = true
        return early?.end()?.let { Found(it, have) }
    }

    companion object {
        /** What the safety rules allow without asking you. [front]: what is on the screen now, [target]: the app that would open. */
        fun allowed(cfg: AgentConfig, name: String, front: Observation, target: Observation): Boolean {
            val gate = RiskGate.of(cfg).apply { setTask("open $name") }
            val open = mapOf("action" to "open_app", "name" to name)
            return cfg.mode == "act" && name.isNotBlank() && listOf(front, target).all { gate.evaluate(open, it).decision == "allow" }
        }
    }
}
