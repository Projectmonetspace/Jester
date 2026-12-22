package dev.jester.agent

import java.io.File

/**
 * The running task on disk, so a crash or a killed app loses nothing and repeats nothing. Port of
 * jester_core/taskstore.py (the phone has no queue): "current" is the task running now with a checkpoint after
 * every action; "interrupted" is one that was cut off. It is offered back, never re-run on its own.
 */
class TaskStore(private val file: File) {
    private var state: MutableMap<String, Any?> = try {
        val d = Json.parse(file.readText()).asMap()!!
        mutableMapOf("current" to d["current"].asMap(), "interrupted" to d["interrupted"].asMap())
    } catch (e: Exception) {
        mutableMapOf("current" to null, "interrupted" to null)
    }

    private fun write() { writeAtomically(file, Json.write(state)) }

    /** Call once at start-up: a task still marked as running was cut off. Returns the one to offer back, if any. */
    @Synchronized fun recover(): Map<String, Any?>? {
        state["current"]?.let {
            state["interrupted"] = it
            state["current"] = null
            write()
        }
        return interrupted()
    }

    @Synchronized fun interrupted(): Map<String, Any?>? = state["interrupted"].asMap()

    /** Hand the cut-off task over (to resume it, or to drop it) and forget it. */
    @Synchronized fun takeInterrupted(): Map<String, Any?>? {
        val rec = interrupted() ?: return null
        state["interrupted"] = null
        write()
        return rec
    }

    @Synchronized fun begin(text: String, mode: String) {
        state["current"] = mapOf("text" to text, "mode" to mode, "done" to emptyList<Any?>())
        write()
    }

    /** One action finished. [did] is the plain description shown on the pill (redacted again here). */
    @Synchronized fun checkpoint(step: Int, did: String, approved: String = "") {
        val cur = state["current"].asMap() ?: return
        val entry = linkedMapOf<String, Any?>("step" to step.toLong(), "did" to Redact.apply(did).take(160))
        if (approved.isNotEmpty()) entry["approved"] = approved
        state["current"] = cur + ("done" to (cur.list("done").takeLast(MAX_DONE - 1) + entry))
        write()
    }

    /** The running task so far. */
    @Synchronized fun current(): Map<String, Any?>? = state["current"].asMap()

    @Synchronized fun end() { state["current"] = null; write() }

    companion object {
        private const val MAX_DONE = 60
        /** Splits your own words from the recovery note: only your words set what a task may do. */
        const val RESUME_MARK = "\n\n(Resuming:"
        private val RESUME = Regex("(please )?(resume|continue|carry on|finish (it|that|the (last|old) (one|task)))( it| please)?[.!]?", RegexOption.IGNORE_CASE)
        private val FORGET = Regex("(forget|drop|skip|never ?mind) (it|that|the (last|old) (one|task))[.!]?", RegexOption.IGNORE_CASE)

        fun isResume(text: String) = RESUME.matches(text.trim())
        fun isForget(text: String) = FORGET.matches(text.trim())

        private fun steps(done: List<Map<String, Any?>>) = done.joinToString("\n") { d ->
            "- ${d.str("did")}" + (if (d.str("approved").isNotEmpty()) "  [you approved this: ${d.str("approved")}]" else "")
        }

        /** A task that was begun on your computer (or phone) and goes on here. */
        fun handoverText(rec: Map<String, Any?>, device: String): String {
            val text = rec.str("text").trim()
            val done = rec.list("done").mapNotNull { it.asMap() }
            if (done.isEmpty()) return text
            return "$text$RESUME_MARK the user began this task on their $device and wants it finished here. These steps were already " +
                "done there:\n${steps(done)}\nThis is another screen: apps, pages and drafts that were open on the $device " +
                "aren't open here. Look first, and carry on from what was already achieved. Never send, submit, buy or delete " +
                "anything a second time. If you can't tell whether a step happened, ask.)"
        }

        /** The task to run again: the original words plus what was already done. */
        fun resumeText(rec: Map<String, Any?>): String? {
            val text = rec.str("text").trim().ifEmpty { return null }
            val done = rec.list("done").mapNotNull { it.asMap() }
            if (done.isEmpty()) return text
            val lines = steps(done)
            return "$text$RESUME_MARK Jester stopped unexpectedly part-way through this task. These steps were already done:\n" +
                "$lines\nLook at the screen first and carry on from where it stopped. Do not repeat a step that is already " +
                "done, and never send, submit, buy or delete anything a second time. If you can't tell whether a step " +
                "happened, ask.)"
        }
    }
}
