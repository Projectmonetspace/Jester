package dev.jester.app

import android.os.SystemClock

/** A short-lived, local draft. Only explicitly labelled follow-ups can start work. */
internal class WebVoice {
    // Keep in sync with desktop automatic_research.
    private val query = Regex("""^(?:please |can you |could you )?(?:compare|research|check|find|look up|which|what are|when do|how much|who has)\b""", RegexOption.IGNORE_CASE)
    private val splitSubjects = Regex("""\s(?:and|or|versus|vs\.?)\s+\S""", RegexOption.IGNORE_CASE)
    private val fact = Regex("""\b(?:prices?|costs?|hours|times?|admission|tickets?|closing|opens|closes|flights?|fares?|schedules?|reviews?|specifications|specs|features|availability|weather|policies|rates?|online|websites?)\b|https?://""", RegexOption.IGNORE_CASE)
    private val exclude = Regex("""\b(?:open|opening and closing|prices and hours|hours and prices|pros and cons|my|our|private|local|files?|folders?|documents?|email|inbox|account|password|secret|token|api key|calendar|screen|clipboard|send|write|save|delete|download|upload|buy|book|purchase|order|post|submit|click|type|install|launch|minimize|then|without|never|avoid|offline|instead|not|don’t|don't|single|one tab|one agent|no)\b|[|;]""", RegexOption.IGNORE_CASE)
    private val activation = Regex("""(?:start |enable )?swarm(?: mode| the fuck out of it)?""", RegexOption.IGNORE_CASE)
    private val prefix = Regex("""swarm(?: mode)?(?:[:,] *| +)(.+)""", RegexOption.IGNORE_CASE)
    private val first = Regex("""(?:first task|task (?:one|1))[:,. ]+(.+)""", RegexOption.IGNORE_CASE)
    private val second = Regex("""(?:second task|task (?:two|2))[:,. ]+(.+)""", RegexOption.IGNORE_CASE)
    private val split = Regex("""\s*\|\s*|[, .;]+(?:in parallel with|(?:and )?(?:second task|task (?:two|2))[:,.]?) +""", RegexOption.IGNORE_CASE)
    private val background = Regex("""(?:please )?in the background(?! of\b| music\b| noise\b| image\b),? +(.+)""", RegexOption.IGNORE_CASE)
    private val stop = dev.jester.agent.Wake.webStop
    private var until = 0L
    private var saved = ""
    fun clear() { until = 0L; saved = "" }

    fun handle(text: String, act: Boolean): String? {
        val s = text.trim().trimEnd('.', '!', '?')
        val key = s.lowercase()
        val v = Together.view.value
        if (SystemClock.elapsedRealtime() >= until) clear()
        val running = v.there.filter { it.lane != null }
        val swarm = running.filter { it.lane != 0 }
        val reason = when {
            !act -> "Switch to Act mode first."
            !v.connected -> "Connect a computer in Your computer. Browser tasks run there."
            v.web == null -> "Checking the computer. Try again in a moment."
            else -> ""
        }
        fun problem(pair: Boolean): String? {
            if (v.connected && v.web == null) Together.checkWeb()
            return (if (reason.isNotEmpty()) reason else if (pair) v.web!!.pair else v.web!!.single).ifBlank { null }
        }
        fun start(tasks: List<String>): String {
            clear()
            problem(tasks.size == 2)?.let { return it }
            val error = Together.startWeb(tasks)
            return error.ifEmpty {
                if (tasks.size == 1) "Sent one background task to your computer."
                else "Sent two web tasks to your computer. Say swarm status or stop swarm."
            }
        }
        if (reason.isEmpty() && v.web?.research == "" && v.ask == null && v.there.isEmpty() &&
            until == 0L && s.length <= 4000 && query.containsMatchIn(s) && splitSubjects.containsMatchIn(s) &&
            fact.containsMatchIn(s) && !exclude.containsMatchIn(s)) {
            return Together.startWeb(listOf(s), research = true).ifEmpty {
                "Sent the comparison to your computer. Say stop swarm to cancel."
            }
        }
        if (key == "orchestrate" || key == "orchestrator")
            return "Say orchestrate and one web research goal. The computer can compare up to three lookups."
        if (key == "orchestrator status") return swarm.firstOrNull { it.lane == -1 }?.let {
            "Research: " + it.doing.ifBlank { it.text }.take(100)
        } ?: "No research is running."
        Regex("""orchestrate[:, ]+(.+)""", RegexOption.IGNORE_CASE).matchEntire(s)?.let {
            clear()
            if (reason.isNotEmpty()) return reason
            return Together.startWeb(listOf(it.groupValues[1]), research = true).ifEmpty {
                "Sent the research goal to your computer. Say stop swarm to cancel."
            }
        }
        stop.matchEntire(key)?.let {
            val n = when (it.groupValues[1]) { "one", "1" -> 1; "two", "2" -> 2; "three", "3" -> 3; else -> null }
            if (n != null) swarm.firstOrNull { it.lane == -1 }?.let { parent ->
                return if (Together.stopResearchWorker(parent.id, n)) "Requested a stop for research task $n."
                    else "Could not reach the computer."
            }
            val jobs = if ("background" in key) running.filter { it.lane == 0 } else if ("orchestrator" in key) swarm.filter { it.lane == -1 }
                else swarm.filter { n == null || n == it.lane }
            val drafting = until > 0
            clear()
            if (jobs.isEmpty()) return if (drafting) "Swarm setup cancelled." else "No matching web task is running."
            jobs.forEach { job -> Together.stopThere(job.id) }
            return "Stopping the requested work on your computer."
        }
        if (key == "swarm status" || activation.matches(s)) {
            if (swarm.isNotEmpty()) return swarm.joinToString(". ") {
                val title = if (it.lane == -1) "Research" else "Task ${it.lane}"
                "$title: ${it.doing.ifBlank { it.text }.take(90)}"
            }
            if (key == "swarm status") return if (until > 0) "Waiting for the next swarm task." else "No swarm is running."
            clear()
            problem(true)?.let { return "Swarm runs two web tasks in separate tabs on your computer. $it" }
            until = SystemClock.elapsedRealtime() + 90_000
            return "Swarm runs two web tasks in separate tabs on your computer. Say first task and what to find, then second task and what to compare. Say stop swarm to cancel."
        }
        if (key in setOf("parallel tasks", "parallel task", "parallel mode"))
            return problem(false) ?: "Say in the background followed by a web task. The computer runs it while you use the phone."
        background.matchEntire(s)?.let { return start(listOf(it.groupValues[1])) }
        val body = prefix.matchEntire(s)?.groupValues?.get(1)
        if (body == null && until > 0 && second.matches(s)) {
            if (saved.isBlank()) return "Please give me the first task first."
            return start(listOf(saved, second.matchEntire(s)!!.groupValues[1]))
        }
        if (body == null && until > 0 && key in setOf("stop", "cancel")) {
            clear()
            return if (TaskRunner.isRunning) null else "Swarm setup cancelled."
        }
        if ((body == null && (until == 0L || !first.matches(s))) || body?.startsWith("of ", true) == true) {
            clear()
            return null
        }
        clear()
        val parts = split.split(body ?: s).map { it.trim() }.toMutableList()
        first.matchEntire(parts[0])?.let {
            parts[0] = it.groupValues[1]
            if (parts.size == 1) {
                problem(true)?.let { why -> return why }
                saved = parts[0]
                until = SystemClock.elapsedRealtime() + 90_000
                return "Got the first task. Say second task followed by the other web task."
            }
        }
        if (parts.size != 2 || parts.any { it.isBlank() }) return "Say Swarm, first web task in parallel with second web task."
        return start(parts)
    }
}
