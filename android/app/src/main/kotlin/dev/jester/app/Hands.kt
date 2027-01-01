package dev.jester.app

import android.app.KeyguardManager
import android.os.PowerManager
import dev.jester.agent.Did
import dev.jester.agent.Observation
import dev.jester.agent.Wish
import dev.jester.agent.asMap
import dev.jester.agent.list
import dev.jester.agent.num
import dev.jester.agent.str
import java.util.Collections
import java.util.concurrent.LinkedBlockingQueue

/**
 * One program on your computer that may see and use this phone for a time. Its requests come one by one over the paired link;
 * the work itself is Agent.serve. Pictures are made only when one is asked for, and nothing is read in between.
 */
internal class Hands(private val id: String, private val send: (Map<String, Any?>) -> Unit) {
    val wishes = LinkedBlockingQueue<Wish>()
    private val app = JesterApp.instance
    private val views = LinkedHashMap<String, Observation>()          // the last looks: what its numbers and places mean
    private val gone = Collections.synchronizedSet(HashSet<Long>())
    private var count = 0

    fun cancel(msg: Map<String, Any?>) { if (msg.str("id") == id) msg.num("n")?.toLong()?.let { gone += it } }

    fun ask(msg: Map<String, Any?>) {
        if (msg.str("id") != id) return
        val n = msg.num("n")?.toLong() ?: return
        val steps = msg.list("steps").mapNotNull { it.asMap() }
        val seen = synchronized(views) { views[msg.str("view")] }
        val why = when {
            !app.getSystemService(PowerManager::class.java).isInteractive || app.getSystemService(KeyguardManager::class.java).isKeyguardLocked ->
                "the phone is locked. The user has to unlock it"
            steps.size > MOST_STEPS || wishes.size > 3 -> "that is too much at once"
            else -> ""
        }
        if (why.isNotEmpty()) { send(mapOf("t" to "hands_did", "id" to id, "n" to n, "done" to 0L, "why" to why)); return }
        wishes.offer(Wish(steps, seen, { n in gone }) { did ->
            gone -= n
            send(mapOf("t" to "hands_did", "id" to id, "n" to n, "done" to did.done.toLong(), "why" to did.why, "changed" to did.changed) +
                (did.screen?.takeIf { msg.str("detail") != "none" }?.let { mapOf("screen" to screen(it, msg)) } ?: emptyMap()))
        })
    }

    private fun screen(o: Observation, msg: Map<String, Any?>): Map<String, Any?> {
        val detail = msg.str("detail", "auto")
        val before = synchronized(views) { views[msg.str("since")] }
        if (before != null && before.app == o.app && before.windowTitle == o.windowTitle && before.elements == o.elements &&
            before.image != null && o.image != null && before.image!!.dhash() == o.image!!.dhash())
            return mapOf("view" to msg.str("since"), "unchanged" to true)
        val name = "p${++count}"
        synchronized(views) { views[name] = o; while (views.size > 2) views.remove(views.keys.first()) }
        val label = runCatching { JesterService.instance?.appName(o.app) }.getOrNull().orEmpty().ifEmpty { o.app }
        val out = linkedMapOf<String, Any?>("view" to name, "app" to label, "package" to o.app, "window" to o.windowTitle,
            "width" to o.width.toLong(), "height" to o.height.toLong())
        // The numbers on the computer are this phone's: what it can press or read, in the order of the screen.
        out["elements"] = o.elements.take(MOST_ELEMENTS).map { it.toMap() }
        val may = app.prefs.value("observation.send_image") != "never" && o.image != null
        out["pictures"] = may
        val sparse = o.elements.count { it.clickable || it.editable } < 2
        if (may && (detail == "image" || detail == "both" || detail == "auto" && sparse)) {
            val edge = (msg.num("edge") ?: 1024.0).toInt().coerceIn(320, JesterService.MAX_EDGE)
            val shot = o.image!!.encode(edge, "jpeg", 65)
            out["picture"] = mapOf("mime" to shot.mime, "data" to shot.base64, "width" to shot.width.toLong(), "height" to shot.height.toLong())
        }
        return out
    }

    private companion object { const val MOST_STEPS = 10; const val MOST_ELEMENTS = 200 }
}
