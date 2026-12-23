package dev.jester.agent

import java.io.File
import java.io.Writer
import java.text.SimpleDateFormat
import java.util.Base64
import java.util.Date
import java.util.Locale
import java.util.UUID

/**
 * Step log: one JSON line per event in <dir>/<task_id>/steps.jsonl, plus screenshots only if turned on. Every string
 * is redacted before it is written. Task folders older than [keepDays] are deleted when a task starts.
 * Records follow spec/schema/step-log.schema.json.
 */
class StepLog(val taskId: String, directory: File?, val screenshots: Boolean = false, val enabled: Boolean = true,
              keepDays: Double = 0.0) {
    val dir: File? = directory?.let { File(it, taskId) }
    val records = mutableListOf<Map<String, Any?>>()
    private var out: Writer? = null

    init {
        if (enabled && directory != null && keepDays > 0) prune(directory, keepDays)
        if (enabled && dir != null) {
            dir.mkdirs()
            out = java.io.OutputStreamWriter(java.io.FileOutputStream(File(dir, "steps.jsonl"), true), Charsets.UTF_8)
        }
    }

    @Synchronized
    fun write(step: Int, kind: String, vararg fields: Pair<String, Any?>): Map<String, Any?> {
        val rec = linkedMapOf<String, Any?>("task_id" to taskId, "step" to step.toLong(),
            "ts" to pyRound(System.currentTimeMillis() / 1000.0, 3), "kind" to kind)
        for ((k, v) in fields) if (v != null) rec[k] = clean(v)
        records += rec
        out?.apply { write(Vault.seal(Json.write(rec), taskId) + "\n"); flush() }
        return rec
    }

    /** Save a frame as JPEG; returns its name inside the task folder. */
    fun screenshot(step: Int, image: ScreenImage?, suffix: String = ""): String? {
        if (!(enabled && screenshots && image != null && dir != null)) return null
        val name = "step%03d%s.jpg".format(Locale.ROOT, step, suffix)
        return try {
            val enc = image.encode(maxOf(image.width, image.height), "jpeg", 60)
            File(dir, name).writeBytes(Base64.getDecoder().decode(enc.base64))
            name
        } catch (e: Exception) { null }
    }

    @Synchronized
    fun close() { out?.close(); out = null }

    companion object {
        /** Delete task folders (those holding steps.jsonl) untouched for [keepDays]; 0 keeps all. Returns how many. */
        fun prune(root: File, keepDays: Double, now: Long = System.currentTimeMillis()): Int {
            if (keepDays <= 0) return 0
            val cutoff = now - (keepDays * 86_400_000).toLong()
            var n = 0
            root.listFiles()?.forEach { d ->
                if (d.isDirectory && File(d, "steps.jsonl").isFile && d.lastModified() < cutoff && d.deleteRecursively()) n++
            }
            return n
        }

        fun newTaskId(): String = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ROOT).format(Date()) + "-" +
            UUID.randomUUID().toString().replace("-", "").take(6)

        private fun clean(v: Any?): Any? = when (v) {
            is String -> Redact.apply(v)
            is Map<*, *> -> v.entries.associate { it.key.toString() to clean(it.value) }
            is List<*> -> v.map { clean(it) }
            is Int -> v.toLong()
            is Float -> v.toDouble()
            else -> v
        }
    }
}

/** Change detection: has the frame moved enough since the last one sent to be worth sending again? */
class FrameGate(val threshold: Int = 6) {
    var lastHash = ""; private set

    fun check(img: ScreenImage): Pair<Boolean, String> {
        val h = img.dhash()
        return (hamming(h, lastHash) > threshold) to h
    }

    fun markSent(h: String) { lastHash = h }
    fun reset() { lastHash = "" }

    companion object {
        private const val SMALL_CHANGE = 20 // pixels, as in jester_core.observe.frames
        private const val CURSOR_WIDE = 4   // a phone's blinking text cursor: over 20 pixels, but never wider than this

        /** Something small changed that the fingerprint can't see: a file left a folder, a tick appeared. */
        fun smallChange(a: Grey?, b: Grey?): Boolean {
            if (a == null || b == null) return false
            if (a.width != b.width || a.height != b.height) return true
            var n = 0; var left = a.width; var right = -1
            for (i in a.px.indices) {
                val p = a.px[i]; val q = b.px[i]
                if (p < 0 || q < 0 || kotlin.math.abs(p - q) < 25) continue
                n++
                val x = i % a.width
                if (x < left) left = x
                if (x > right) right = x
            }
            return n >= SMALL_CHANGE && right - left + 1 > CURSOR_WIDE
        }

        fun hamming(a: String, b: String): Int {
            if (a.isEmpty() || b.isEmpty() || a.length != b.length) return 1_000_000
            var n = 0
            for (i in a.indices) {
                val x = Character.digit(a[i], 16); val y = Character.digit(b[i], 16)
                if (x < 0 || y < 0) return 1_000_000
                n += Integer.bitCount(x xor y)
            }
            return n
        }
    }
}
