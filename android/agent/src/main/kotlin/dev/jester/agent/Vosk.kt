package dev.jester.agent

import com.sun.jna.Library
import com.sun.jna.Native
import com.sun.jna.Pointer
import java.io.File

/** The few calls Jester needs from libvosk (Apache-2.0), through JNA. Loaded only when you chose the on-device detector. */
class Vosk(library: File, model: File) : WakeEngine {
    @Suppress("FunctionName")
    private interface Lib : Library {
        fun vosk_set_log_level(level: Int)
        fun vosk_model_new(path: String): Pointer?
        fun vosk_model_free(model: Pointer)
        fun vosk_model_find_word(model: Pointer, word: ByteArray): Int
        fun vosk_recognizer_new_grm(model: Pointer, rate: Float, grammar: ByteArray): Pointer?
        fun vosk_recognizer_set_words(rec: Pointer, on: Int)
        fun vosk_recognizer_set_max_alternatives(rec: Pointer, n: Int)
        fun vosk_recognizer_accept_waveform(rec: Pointer, data: ByteArray, n: Int): Int
        fun vosk_recognizer_final_result(rec: Pointer): Pointer
        fun vosk_recognizer_reset(rec: Pointer)
        fun vosk_recognizer_free(rec: Pointer)
    }

    private val c: Lib = try { Native.load(library.absolutePath, Lib::class.java) } catch (e: LinkageError) {
        throw WakeUnavailable("The on-device wake word can't start on this phone.", e)
    }
    private var model: Pointer? = c.run {
        vosk_set_log_level(-1)
        vosk_model_new(model.absolutePath) ?: throw WakeUnavailable("The wake word files can't be read. Delete them in Settings and get them again.")
    }

    private fun z(s: String) = s.toByteArray(Charsets.UTF_8) + 0

    override fun knows(word: String) = c.vosk_model_find_word(model!!, z(word)) >= 0

    override fun recognizer(phrases: Collection<String>, guesses: Int): Any {
        val known = phrases.filter { ph -> ph.split(" ").all { knows(it) } } + "[unk]"
        val rec = c.vosk_recognizer_new_grm(model!!, 16000f, z(Json.write(known))) ?: throw WakeUnavailable("The on-device wake word can't start on this phone.")
        c.vosk_recognizer_set_words(rec, 1)
        if (guesses > 0) c.vosk_recognizer_set_max_alternatives(rec, guesses)
        return rec
    }

    /** For each recogniser: seconds of sound it had before this one, and this one's. */
    private val before = java.util.concurrent.ConcurrentHashMap<Any, Double>()
    private val last = java.util.concurrent.ConcurrentHashMap<Any, Double>()

    private fun final(rec: Any, pcm: ByteArray): Map<String, Any?> {
        rec as Pointer
        c.vosk_recognizer_reset(rec)
        before[rec] = (before[rec] ?: 0.0) + (last[rec] ?: 0.0)
        last[rec] = pcm.size / 2 / LocalEars.RATE
        c.vosk_recognizer_accept_waveform(rec, pcm, pcm.size)
        return Json.parse(c.vosk_recognizer_final_result(rec).getString(0, "UTF-8")).asMap() ?: emptyMap()
    }

    /** The words and when each began, from the start of this sound. (The library's own clock runs on over a reset: from the second sentence on, its times count from the first.) */
    override fun words(rec: Any, pcm: ByteArray) = (final(rec, pcm).list("result")).mapNotNull { it.asMap() }
        .map { it.str("word") to maxOf(0.0, (it.num("start") ?: 0.0) - (before[rec] ?: 0.0)) }

    override fun guesses(rec: Any, pcm: ByteArray) = (final(rec, pcm).list("alternatives")).mapNotNull { it.asMap() }
        .map { it.str("text") to (it.num("confidence") ?: 0.0) }

    override fun free(rec: Any) { before.remove(rec); last.remove(rec); c.vosk_recognizer_free(rec as Pointer) }

    override fun close() { model?.let { c.vosk_model_free(it) }; model = null }
}
