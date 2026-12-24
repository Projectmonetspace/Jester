package dev.jester.agent

import java.io.Closeable
import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * The on-device wake word, the same as on the desktop (jester_core/wake.py): "Jester" and the stop words are heard on the
 * phone, so with it no audio leaves the phone before you say "Jester". The engine is Vosk (Apache-2.0), an optional
 * download ([WakeFiles]); it is not used to write down what you say. Words and rules: spec/wake.json, fixtures/wake.json.
 */
interface WakeEngine : Closeable {
    fun knows(word: String): Boolean
    /** A recogniser that listens for [phrases] only. With [guesses] > 0 it answers [guesses], else [words]. */
    fun recognizer(phrases: Collection<String>, guesses: Int = 0): Any
    /** What was heard and when each word began, in seconds. */
    fun words(rec: Any, pcm: ByteArray): List<Pair<String, Double>>
    /** What it may have been, best first, with a score each. */
    fun guesses(rec: Any, pcm: ByteArray): List<Pair<String, Double>>
    fun free(rec: Any)
}

/** Something that hears the wake word and stop words in one sentence. A fake one in tests. */
interface Ears : Closeable {
    fun hear(pcm: ByteArray): LocalEars.Heard
    /** Does a sentence that is still going on begin with the wake word? Only for showing at once that Jester heard you. */
    fun spot(pcm: ByteArray): Boolean = false
    /** Where the wake word begins, anywhere in this sound, in seconds. For the moments that Jester's own voice is in it too. */
    fun within(pcm: ByteArray): Double? = null
}

class WakeUnavailable(message: String, cause: Throwable? = null) : Exception(message, cause)

class LocalEars(word: String = "jester", private val engine: WakeEngine, private val hindi: WakeEngine? = null,
                stops: Collection<String> = emptyList()) : Ears {
    /** kind: "wake", "stop" or "" (not for Jester). start: where what is meant for Jester begins, in seconds. named: the wake word was in it. */
    data class Heard(val kind: String, val start: Double = 0.0, val named: Boolean = false)

    private val word = Regex("[a-z']+").findAll(word.lowercase()).joinToString(" ") { it.value }.ifEmpty { "jester" }
    private val near = (NEAR[this.word] ?: emptyList()).filter { engine.knows(it) }
    /** Your own stop words, as far as this phone knows them; the rest only count in text ([Wake.isHalt]). */
    val stops: List<String> = stops.map { it.lowercase().trim().split(Regex("\\s+")).joinToString(" ") }
        .filter { s -> s.isNotEmpty() && s.split(" ").all { Regex("[a-z']+").matches(it) && engine.knows(it) } }
    private val hindiStops: List<String> = if (hindi == null) emptyList() else stops.map { it.trim().split(Regex("\\s+")).joinToString(" ") }
        .filter { s -> s.isNotEmpty() && s !in this.stops && s.split(" ").all { hindi.knows(it) } }
    private val rec: Any
    private val stopRec: Any
    private val spotRec: Any
    private val spotLock = Any()             // it runs while an earlier sentence may still be in hear()
    private val hindiRec: Any?
    private var open = true

    init {
        if (this.word.split(" ").any { !engine.knows(it) }) {
            close(engine, hindi)
            throw WakeUnavailable("This phone can't listen for “$word”: it isn't in the on-device word list.")
        }
        val used = this.word.split(" ").toSet()
        val phrases = listOf(this.word) + (listOf("hey", "okay", "hello") + BEFORE).map { "$it ${this.word}" } +
            AFTER.map { "${this.word} $it" } + near + STOP + this.stops +
            EVERYDAY.filter { it !in used } + PHRASES
        rec = engine.recognizer(phrases.distinct())
        stopRec = engine.recognizer((phrases + SOUNDS).distinct(), GUESSES)
        spotRec = engine.recognizer(phrases.distinct())
        hindiRec = hindi?.recognizer((HINDI_STOP + hindiStops + HINDI_EVERYDAY).distinct(), GUESSES)
    }

    @Synchronized override fun hear(pcm: ByteArray): Heard {
        if (!open) return Heard("")
        val words = engine.words(rec, pcm)
        val heard = decide(words, word, near, stops)
        if (heard.kind.isEmpty()) return if (shortStop(pcm)) Heard("stop") else heard
        return if (heard.kind == "wake" && words.size <= NAMED_WORDS && namedStop(pcm)) Heard("stop", 0.0, true) else heard
    }

    override fun spot(pcm: ByteArray): Boolean = synchronized(spotLock) {
        open && begins(engine.words(spotRec, pcm).map { it.first }, word, near)
    }

    /** Names that only sound like it don't count here. */
    override fun within(pcm: ByteArray): Double? = synchronized(spotLock) {
        if (!open) return null
        val got = engine.words(spotRec, pcm)
        val first = word.split(" ")
        got.indices.firstOrNull { i -> got.drop(i).take(first.size).map { it.first } == first }?.let { got[it].second }
    }

    /** "Jester, stop", heard as "Jester, talk": is a stop word right behind the first guess? */
    private fun namedStop(pcm: ByteArray): Boolean {
        if (pcm.size / 2 / RATE > GUESS_S) return false
        val got = engine.guesses(stopRec, louder(pcm))
        return got.any { (t, c) -> got[0].second - c <= NAMED_LEAD && namedStop(split(t), word, near) }
    }

    /** A stop word the first look missed, most of all the Hindi ones. */
    private fun shortStop(pcm: ByteArray): Boolean {
        val seconds = pcm.size / 2 / RATE
        if (seconds > STOP_S) return false
        val loud = louder(pcm)
        val short = seconds <= GUESS_S
        if (guessed(engine.guesses(stopRec, loud), { soundsLikeStop(it) || isStop(it, stops) }, SOUNDS.toSet(), if (short) EN_LEAD else 0.0)) return true
        if (hindi == null || hindiRec == null) return false
        if (guessed(hindi.guesses(hindiRec, loud), { hindiStop(it, more = hindiStops) }, SURE, if (short) HI_LEAD else 0.0)) return true
        // One short word is easier to recognise when the same sound comes twice in a row.
        return short && guessed(hindi.guesses(hindiRec, loud + loud), { hindiStop(it, 12, hindiStops) && "नहीं" !in it }, SURE, HI_LEAD)
    }

    @Synchronized override fun close(): Unit = synchronized(spotLock) {
        if (!open) return
        open = false
        engine.free(rec); engine.free(stopRec); engine.free(spotRec)
        if (hindi != null && hindiRec != null) hindi.free(hindiRec)
        close(engine, hindi)
    }

    private fun close(vararg all: WakeEngine?) = all.forEach { it?.close() }

    companion object {
        const val RATE = 16000.0
        /** A stop is short: a longer sentence isn't one, and only in a [GUESS_S] one do the second guesses count. */
        const val STOP_S = 4.0
        const val GUESS_S = 2.0
        /** How far behind the first guess a second one may be. */
        const val EN_LEAD = 2.0
        const val HI_LEAD = 3.0
        /** "Jester, stop" heard as "Jester, talk": this few words, this close to the first guess. */
        const val NAMED_WORDS = 3
        const val NAMED_LEAD = 1.5
        private const val GUESSES = 10

        private val en get() = Spec.loadJson("wake.json").map("english")
        private val hi get() = Spec.loadJson("wake.json").map("hindi")
        private val NEAR: Map<String, List<String>> by lazy { en.map("near").mapValues { (_, v) -> v.asList().orEmpty().map { "$it" } } }
        /** The same, but too common in ordinary speech: only before "stop". */
        private val MISHEARD: Map<String, List<String>> by lazy { en.map("misheard").mapValues { (_, v) -> v.asList().orEmpty().map { "$it" } } }
        /** "Jester open …", "please Jester": the engine expects the wake word there. */
        private val AFTER by lazy { en.strings("after") }
        private val BEFORE by lazy { en.strings("before") }
        /** "The jester was funny" talks about one. */
        private val MENTIONS by lazy { en.strings("mentions").toSet() }
        private val GREET by lazy { en.strings("greet").toSet() }
        private val FILL by lazy { en.strings("fill").toSet() }
        private val ECHOES by lazy { en.strings("echoes").toSet() }
        private val STOP by lazy { en.strings("stop") }
        private val EVERYDAY by lazy { en.str("everyday").split(" ").filter { it.isNotEmpty() } }
        private val PHRASES by lazy { en.strings("phrases") }
        private val SOUNDS by lazy { en.strings("hindi_sounds") }
        private val HINDI_STOP by lazy { hi.strings("stop") }
        private val HINDI_FILL by lazy { hi.strings("fill").toSet() }
        private val HINDI_EVERYDAY by lazy { hi.str("everyday").split(" ").filter { it.isNotEmpty() } }
        private val SURE by lazy { hi.strings("sure").toSet() }
        /** What "Test my voice" asks you to say after "Jester". */
        val TRY_WORDS: List<String> by lazy { Spec.loadJson("wake.json").strings("try_words") }

        /** The same sound at a normal level: quiet speech is recognised better. */
        fun louder(pcm: ByteArray, peak: Int = 14_000, most: Double = 12.0): ByteArray {
            val a = ByteBuffer.wrap(pcm).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
            var top = 1
            for (i in 0 until a.remaining()) top = maxOf(top, kotlin.math.abs(a.get(i).toInt()))
            val gain = minOf(most, peak.toDouble() / top)
            val out = ByteBuffer.allocate(a.remaining() * 2).order(ByteOrder.LITTLE_ENDIAN)
            for (i in 0 until a.remaining()) out.putShort((a.get(i) * gain).toInt().toShort())
            return out.array()
        }

        /** The engine's first guess is a stop, or one of the [sure] words is at most [lead] behind it. */
        fun guessed(guesses: List<Pair<String, Double>>, isStop: (List<String>) -> Boolean, sure: Set<String>, lead: Double): Boolean {
            val best = guesses.firstOrNull() ?: return false
            return isStop(split(best.first)) || (lead > 0 && guesses.any { (t, c) -> t in sure && best.second - c <= lead })
        }

        private fun split(t: String) = t.split(" ").filter { it.isNotEmpty() }

        /** What a sentence was, from the words heard and when: the wake word counts at the start, after a greeting, or at the end. */
        fun decide(words: List<Pair<String, Double>>, word: String = "jester", near: Collection<String> = NEAR[word] ?: emptyList(),
                   stops: Collection<String> = emptyList()): Heard {
            val names = near.toSet()
            val first = word.split(" ")
            val texts = words.map { it.first }
            var at = -1
            for (i in texts.indices) {
                val whole = texts.drop(i).take(first.size) == first
                if (!whole && texts[i] !in names) continue
                val greeted = i > 0 && texts[i - 1] in GREET
                val lead = leads(texts, i, whole)
                val ends = whole && i > 0 && i + first.size == texts.size
                if (lead || greeted || ends) { at = i; break }
            }
            val stop = isStop(unnamed(texts, word, names), stops)
            if (at < 0) return if (stop) Heard("stop") else Heard("")
            if (stop) return Heard("stop", 0.0, true)
            if (at + first.size == texts.size && at > 1 && texts[at - 1] !in GREET)
                return Heard("wake", 0.0, true)                       // "open the settings, Jester": what came before is the task
            val begin = if (at > 0 && texts[at - 1] in GREET) at - 1 else at
            return Heard("wake", if (begin <= 1) 0.0 else maxOf(0.0, words[begin].second - 0.25), true)   // leave the talk before it out
        }

        /** Is a name at place i at the start of the sentence? "Hey Jester" and "um, Jester" are too. */
        private fun leads(texts: List<String>, i: Int, whole: Boolean) =
            i == 0 || (i == 1 && (texts[0] in GREET || (whole && texts[0] in FILL && texts[0] !in MENTIONS)))

        /** The wake word is at the start of these words. */
        fun begins(texts: List<String>, word: String = "jester", near: Collection<String> = NEAR[word] ?: emptyList()): Boolean {
            val first = word.split(" ")
            return (0 until minOf(2, texts.size)).any { i ->
                val whole = texts.drop(i).take(first.size) == first
                (whole || texts[i] in near) && leads(texts, i, whole)
            }
        }

        /** The sentence without the wake word, also where that was heard as something else ("yes to stop"). */
        private fun unnamed(texts: List<String>, word: String, names: Collection<String>): List<String> {
            val wrong = MISHEARD[word].orEmpty().map { split(it) }.sortedByDescending { it.size }
                .firstOrNull { texts.size == it.size + 1 && texts.take(it.size) == it }
            return texts.drop(wrong?.size ?: 0).filter { it !in names && it !in word.split(" ") }
        }

        /** The wake word and then nothing but a stop. */
        fun namedStop(texts: List<String>, word: String = "jester", near: Collection<String> = NEAR[word] ?: emptyList()): Boolean =
            texts.isNotEmpty() && (texts[0] in near || texts.take(word.split(" ").size) == word.split(" ")) &&
                soundsLikeStop(unnamed(texts, word, near))

        private fun strike(texts: List<String>, phrases: Collection<String>): Pair<Boolean, List<String>> {
            var t = " ${texts.joinToString(" ")} "
            var found = false
            for (ph in phrases.sortedByDescending { it.codePointCount(0, it.length) })
                while (" $ph " in t) { t = t.replaceFirst(" $ph ", "  "); found = true }
            return found to split(t)
        }

        /** The whole sentence is a stop: "stop", "no no wait", "ruko ruko". A longer one could be a video talking. */
        fun isStop(texts: List<String>, more: Collection<String> = emptyList()): Boolean {
            if (texts.isEmpty() || texts.size > 6) return false
            if (texts.size <= 2 && texts.last() in setOf("stop", "wait", "cancel")) return true     // "stop, stop" heard as "saw stop"
            if ("[unk]" in texts && "stop" !in texts) return false
            val (found, rest) = strike(texts, STOP + more)
            return found && (rest.toSet() - FILL - setOf("no", "nah", "nay") - GREET - ECHOES).isEmpty()
        }

        /** The same with the Hindi stop words as the English model hears them. */
        fun soundsLikeStop(texts: List<String>) = isStop(texts, SOUNDS)

        /** The same for the Hindi model: nothing but stop words, a filler or two, and the wake word. */
        fun hindiStop(texts: List<String>, most: Int = 6, more: Collection<String> = emptyList()): Boolean {
            if (texts.isEmpty() || texts.size > most || "[unk]" in texts) return false
            val (found, rest) = strike(texts, HINDI_STOP + more)
            return found && (rest.toSet() - HINDI_FILL).isEmpty()
        }
    }
}

/**
 * What may leave the phone when Jester's own detector listens (the same rules as jester_desktop/listen.py):
 * nothing before the wake word; the sentence with it; then follow-ups, for as long as [HandsFreeRules.listeningFreely].
 * A "stop" is heard here and never sent. If the detector breaks, that sentence isn't sent either.
 */
class PrivateGate(@Volatile private var ears: Ears, private val rules: HandsFreeRules, private val busy: () -> Boolean,
                  private val again: () -> Ears) : Closeable {
    sealed interface Answer {
        /** A stop word, heard on the phone. */
        data object Stop : Answer
        /** Not for Jester: it stays on the phone. */
        data object Stay : Answer
        /** Send [pcm]. named: the wake word was heard in it. */
        class Send(val pcm: ByteArray, val named: Boolean, internal val asked: Boolean) : Answer
        /** The detector broke twice in a row: stop listening. */
        data object Broken : Answer
    }

    /** What was true when you began to speak: whether you had been told it would be sent. */
    class Began internal constructor(val free: Boolean, internal val call: Int, internal val at: Double,
                                     /** Its name was heard under its own voice, whose last words may still be in front of it. */
                                     internal val over: Boolean = false)

    private var calls = 0
    private var falseCall = -1
    private var called = false        // the window is open because the wake word was heard here
    private var calledAt = 0.0
    private var before = 0.0
    private var crashes = 0

    @Synchronized fun begin(over: Boolean = false): Began =
        Began(rules.listeningFreely(), if (called && !rules.waiting()) calls else 0, rules.now(), over)

    /** While you are still speaking (not locked: an earlier sentence may still be checked). It decides nothing. */
    fun spot(pcm: ByteArray): Boolean = ears.spot(pcm)
    fun within(pcm: ByteArray): Double? = ears.within(pcm)

    /** One finished sentence. [began] null: a sound too short for a sentence, which can only be a quick "stop". */
    @Synchronized fun check(pcm: ByteArray, began: Began?): Answer {
        val heard = try { ears.hear(pcm).also { crashes = 0 } } catch (e: Throwable) {
            rules.closeWindow(); called = false
            if (++crashes >= 2) return Answer.Broken
            runCatching { ears.close() }
            ears = try { again() } catch (e: Throwable) { return Answer.Broken }
            return Answer.Stay
        }.let { if (began?.over == true && it.kind.isEmpty()) LocalEars.Heard("wake", 0.0, true) else it }
        if (heard.kind == "stop" && busy()) { rules.closeWindow(); called = false; return Answer.Stop }
        if (began == null) return Answer.Stay
        // It counts as a follow-up if you were told so when you began, or it came right after "Jester", before that was understood.
        val free = (began.free && !(began.call > 0 && began.call == falseCall)) || (called && began.at <= calledAt && rules.windowOpen())
        if (free) return Answer.Send(pcm, heard.named, asked = false)
        if (!heard.named) return Answer.Stay
        before = rules.openUntil
        called = true; calledAt = rules.now(); calls++
        rules.openWindow()                                 // you may go on talking right after "Jester"
        return Answer.Send(pcm.copyOfRange(minOf(pcm.size, (heard.start * LocalEars.RATE).toInt() * 2), pcm.size), true, asked = true)
    }

    /** What the sentence turned out to be ([HandsFreeRules.Heard.kind]). A false alarm closes the window again. */
    @Synchronized fun answered(sent: Answer.Send, kind: String) {
        if (!sent.asked || kind in setOf("command", "wake", "stop", "sleep", "dismiss")) return
        falseCall = calls; called = false
        rules.closeWindow(back = before)
    }

    @Synchronized override fun close() = ears.close()
}

/** Jester's own detector and your speech model together: the one place where a sentence can leave the phone in that mode. */
class PrivateListener(private val gate: PrivateGate, private val rules: HandsFreeRules, private val speech: CloudSpeech,
                      private val onSending: (ByteArray) -> Unit = {}) : Closeable {
    /** You begin to speak. The connection is only made ready when what you say was going to be sent anyway. */
    fun begin(over: Boolean = false): PrivateGate.Began = gate.begin(over).also { looks = if (it.free) LOOKS.size else 0 }

    private var looks = 0

    /** One more block of the sentence. True once, when it began with the wake word: show it, and get the connection ready. */
    fun called(seg: Segmenter): Boolean {
        if (looks >= LOOKS.size || seg.size < LOOKS[looks]) return false
        looks++
        val named = try { gate.spot(seg.soFar()) } catch (e: Throwable) { looks = LOOKS.size; false }   // it is checked at its end anyway
        if (named) looks = LOOKS.size
        return named
    }

    private var next = 0

    /**
     * One more block while Jester itself speaks: both voices are in one sound, so its name can be anywhere in it. True when it was just
     * said: stop talking. Then [seg] keeps only what comes from the name on, as if you had just begun. [saying]: what Jester says.
     */
    fun calledOver(seg: Segmenter, saying: String): Boolean {
        val name = Memory.words(rules.wakeWord).firstOrNull() ?: return false
        if (name in Memory.words(saying)) return false             // "Say Jester, …": hearing it means nothing
        if (seg.size < next - WINDOW) next = 0                     // a new sentence
        if (seg.size < maxOf(next, STEP * 2)) return false
        next = seg.size + STEP
        val pcm = seg.soFar().let { it.copyOfRange(maxOf(0, it.size - WINDOW), it.size) }
        val at = try { gate.within(pcm) } catch (e: Throwable) { null } ?: return false     // it is checked at its end anyway
        seg.keep(pcm.size / 2 / LocalEars.RATE - at + 0.25)
        return true
    }

    /** kind: as in [HandsFreeRules.hear], or "private" (it stayed on the phone) or "broken" (stop listening). */
    fun hear(pcm: ByteArray, began: PrivateGate.Began?, yours: (String) -> String = { it }): HandsFreeRules.Heard {
        val go = when (val a = gate.check(pcm, began)) {
            PrivateGate.Answer.Stop -> return HandsFreeRules.Heard("stop", "stop")
            PrivateGate.Answer.Stay -> return HandsFreeRules.Heard("private")
            PrivateGate.Answer.Broken -> return HandsFreeRules.Heard("broken")
            is PrivateGate.Answer.Send -> a
        }
        onSending(go.pcm)
        val text = speech.transcribe(go.pcm)
        val mine = yours(text)
        val heard = if (mine.isEmpty() && text.isNotBlank()) HandsFreeRules.Heard("echo", text)
            else rules.hear(mine, go.pcm.size / 2 / LocalEars.RATE, called = go.named, free = !go.asked)
        gate.answered(go, heard.kind)
        return heard
    }

    override fun close() = gate.close()

    private companion object {
        /** When to look, in bytes from the start of the sentence: a few times, at the first seconds. */
        val LOOKS = listOf(0.9, 1.4, 2.0).map { (it * LocalEars.RATE).toInt() * 2 }
        /** While Jester speaks: the last seconds, again and again. */
        val WINDOW = (1.3 * LocalEars.RATE).toInt() * 2
        val STEP = (0.36 * LocalEars.RATE).toInt() * 2
    }
}

/** "Test my voice": which word is next, and how many of each were heard. No sound and no screen. */
class VoiceCount(wakeWord: String = "jester", val times: Int = 5) {
    class Word(val say: String, val kind: String) { var tries = 0; var heard = 0 }

    val words = listOf(Word(wakeWord.ifBlank { "jester" }.replaceFirstChar { it.uppercase() }, "wake")) + LocalEars.TRY_WORDS.map { Word(it, "stop") }
    var at = 0; private set
    val now: Word? get() = words.getOrNull(at)

    /** One try at the word that is up; [kind] is what the detector heard ("" for nothing). True when it was right. */
    fun add(kind: String): Boolean {
        val w = now ?: return false
        w.tries++
        if (kind == w.kind) w.heard++
        if (w.tries >= times) at++
        return kind == w.kind
    }

    fun skip() { if (now != null) at++ }
}
