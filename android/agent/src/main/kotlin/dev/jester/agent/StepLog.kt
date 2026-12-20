package dev.jester.agent

import java.io.File
import java.io.Writer
import java.text.SimpleDateFormat
import java.util.Base64
import java.util.Date
import java.util.Locale
import java.util.UUID

/**
 * Step log: one JSON line per event in <dir>/<task_id>/steps.jsonl, plus screenshots. Every string is redacted
 * before it is written. Records follow spec/schema/step-log.schema.json.
 */
class StepLog(val taskId: String, directory: File?, val screenshots: Boolean = true, val enabled: Boolean = true) {
    val dir: File? = directory?.let { File(it, taskId) }
    val records = mutableListOf<Map<String, Any?>>()
    private var out: Writer? = null

    init {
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
        out?.apply { write(Json.write(rec) + "\n"); flush() }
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
