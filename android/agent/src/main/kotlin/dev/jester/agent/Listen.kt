package dev.jester.agent

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Call
import okhttp3.Callback
import okhttp3.Response
import okhttp3.MultipartBody
import java.io.IOException
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Base64
import java.util.concurrent.TimeUnit
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Hands-free voice, the parts that don't need a phone: cut microphone audio into sentences, decide which
 * sentences are meant for Jester (wake word, follow-up window, a bare "stop"), and turn a sentence into text
 * with a cloud model. Same rules as the desktop (jester_desktop/listen.py, jester_core/voice.py).
 * Ideas from OpenSkydive (MIT) and Freefall (MIT), reimplemented.
 */
object Wake {
    private val globalStop = Regex("""(?:please )?(?:stop|cancel|abort) (?:it )?(?:everything|every thing|all(?: (?:the )?tasks)?)""", RegexOption.IGNORE_CASE)
    val webStop = Regex("""(?:stop|cancel) (?:swarm|orchestrator|(?:swarm )?task (one|two|three|1|2|3)|(?:the )?background tasks?)""", RegexOption.IGNORE_CASE)
    fun stopsAll(text: String) = globalStop.matches(text.trim().trimEnd('.', '!', '?'))
    fun stopsWeb(text: String) = webStop.matches(text.trim().trimEnd('.', '!', '?'))

    /** How speech-to-text tends to hear "Jester" (and the Hindi spelling). */
    private val SOUNDALIKES = mapOf("jester" to listOf("jester", "jestor", "jestar", "jesta", "jestur", "gester", "chester",
        "jessster", "jesster", "gesture", "jestro", "jaster", "jeester", "jestre", "जेस्टर", "जैस्टर"))
    private const val GREETING = "(?:(?:hey|hi|hello|hallo|ok|okay|oye|oi|arre|are|ae|yo|hey there)[\\s,.!]+)?"
    private val SLEEP = Regex("^(?:please )?(?:stop listening|mute( yourself| the mic(rophone)?)?|mic off|" +
        "turn off (the )?mic(rophone)?|stop the mic(rophone)?|sunna band( karo)?|mat suno)[\\s.!]*$", RegexOption.IGNORE_CASE)
    private val DISMISS = Regex("^(?:ok(?:ay)?[\\s,]+)?(?:thanks?|thank you|thank you so much|thanks a lot|shukriya|dhanyavaad|" +
        "(?:good)?bye|that'?s all(?: for now)?|that'?s it|all done|go to sleep|hide|go away|bas itna hi|ho gaya)" +
        "(?:[\\s,]+jester)?[\\s.!]*$", RegexOption.IGNORE_CASE)
    // The conductor's clear and stop words (jester_core/conductor.py).
    private val CLEAR = Regex("^(please )?(stop|cancel|abort|drop|forget|clear) (it )?(all|everything|every ?thing|the (whole )?(queue|list)" +
        "|all (the )?tasks)\\b|^(sab|sab kuch) (band|cancel|rok)", RegexOption.IGNORE_CASE)
    private val STOP = Regex("^(please )?(stop|halt|abort|cancel|enough|never ?mind|forget (it|that)|leave it|don'?t( do)?( that| it)?" +
        "|do not( do)?( that| it)?|no+|no+ (stop|don'?t)|nahi+|ruko|ruk ja(o)?|bas|band karo|mat karo|rehne do|chhodo)" +
        "[\\s.!,]*$", RegexOption.IGNORE_CASE)

    // Said while a task runs, any of these in a short sentence stops it ("no no stop", "ruko yaar", "wait wait").
    private const val B = "\\w\\u0900-\\u097F"
    private val HALT = Regex("(?<![$B])(stop|stopp|halt|cancel|abort|wait|pause|enough|no no|nahi nahi|ruko|roko|ruk ja|ruk jao|" +
        "rukho|band karo|band kar do|bas karo|bas|mat karo|galat|wrong|not that|leave it|rehne do|chhodo|" +
        "रुको|रोको|बस|बंद करो)(?![$B])", RegexOption.IGNORE_CASE)
    private val NO_SPEECH = Regex("^[\\s(\\[<*]*(none|no speech|no clear (human )?speech|silence|inaudible|blank audio|" +
        "no audio|music|noise|unintelligible)[\\s)\\]>*.!]*$", RegexOption.IGNORE_CASE)
    private val STOCK = Regex("(thanks? (you )?for watching|please subscribe|like and subscribe|subtitles? by|" +
        "transcribed by|amara\\.org|♪|\\[music\\]|\\(music\\))", RegexOption.IGNORE_CASE)
    private val REPEAT = Regex("(.{2,48}?)(?: \\1){3,}")

    /** A short sentence that asks to stop, wherever the word is: "Jester stop", "no no wait", "arre ruko". */
    fun isHalt(text: String, maxWords: Int = 6, more: Collection<String> = emptyList()): Boolean {
        val t = norm(text)
        if (t.isEmpty() || t.split(" ").size > maxWords) return false
        val own = more.map(::norm).filter { it.isNotEmpty() }.joinToString("|") { Regex.escape(it) }       // your own, besides the built-in ones
        return HALT.containsMatchIn(t) || (own.isNotEmpty() && Regex("(?<![$B])(?:$own)(?![$B])", RegexOption.IGNORE_CASE).containsMatchIn(t))
    }

    /** "NONE", "(no speech)", "[silence]": the model heard nobody. */
    fun noSpeech(text: String) = NO_SPEECH.matches(text.trim())

    /**
     * True when a transcript looks made up rather than heard (idea from Jiwa, MIT; reimplemented): subtitle
     * boilerplate, the same few words over and over, or more words than anyone can say in that much audio.
     */
    fun suspicious(text: String, seconds: Double): Boolean {
        val t = norm(text)
        if (t.isEmpty()) return false
        if (STOCK.containsMatchIn(t)) return true
        val words = t.lowercase().replace(Regex("[.,!?।]"), "").split(" ").filter { it.isNotEmpty() }
        if (words.size >= 4 && REPEAT.matches(words.joinToString(" "))) return true
        return seconds > 0 && words.size > maxOf(8.0, seconds * 5 + 3)
    }

    private fun norm(t: String) = t.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

    /**
     * "Hey Jester, open Chrome" -> "open Chrome"; "open Chrome, Jester" -> "open Chrome".
     * null when the wake word isn't there; "" when only the wake word was said (it should listen).
     */
    fun strip(text: String, word: String = "jester", more: Collection<String> = emptyList()): String? {
        val w = word.trim().lowercase()
        if (w.isEmpty()) return text.trim()
        val names = (SOUNDALIKES[w] ?: listOf(w)) + more.map { it.trim().lowercase() }.filter { it.isNotEmpty() }
        val t = norm(text)
        val alt = names.joinToString("|") { Regex.escape(it) }
        Regex("^$GREETING(?:$alt)(?![\\p{L}\\p{M}\\p{N}])[\\s,.:;!?-]*", RegexOption.IGNORE_CASE).find(t)?.let {
            return t.substring(it.range.last + 1).trim()
        }
        Regex("[\\s,]+(?:$alt)[\\s.!?]*$", RegexOption.IGNORE_CASE).find(t)?.let {
            if (it.range.first > 0) return t.substring(0, it.range.first).trim(' ', ',')
        }
        // In the middle, after other sound (a video behind you): "…la la. Hey Jester, pause the video".
        // Only when it sounds addressed: a greeting first ("hey Jester") or a new sentence and a comma ("…. Jester, ").
        Regex("(?:[\\s,.!?]+(?:hey|hi|hello|ok|okay|oye|arre)[\\s,]+(?:$alt)[\\s,.:;!?-]+|[.!?]\\s+(?:$alt)\\s*[,:]\\s*)(?=[\\p{L}\\p{N}])",
            RegexOption.IGNORE_CASE).find(t)?.let {
            return t.substring(it.range.last + 1).trim()
        }
        return null
    }

    /**
     * The same for a sentence the wake word was already heard in on this phone: the transcript may spell the name its
     * own way ("Jessta, open Chrome"), so the first word (after a greeting) goes if it sounds alike.
     */
    fun stripCalled(text: String, word: String = "jester"): String {
        val t = norm(text)
        val m = Regex("^($GREETING)([\\p{L}]+)[\\s,.:;!?-]*", RegexOption.IGNORE_CASE).find(t) ?: return t
        return if (alike(m.groupValues[2].lowercase(), word.lowercase()) >= 0.6) t.substring(m.range.last + 1).trim() else t
    }

    /** How alike two words are, 0 to 1 (Python's difflib ratio: the longest common pieces). */
    internal fun alike(a: String, b: String): Double {
        fun same(x: String, y: String): Int {
            var best = 0; var ai = 0; var bi = 0
            for (i in x.indices) for (j in y.indices) {
                var n = 0
                while (i + n < x.length && j + n < y.length && x[i + n] == y[j + n]) n++
                if (n > best) { best = n; ai = i; bi = j }
            }
            return if (best == 0) 0 else best + same(x.take(ai), y.take(bi)) + same(x.drop(ai + best), y.drop(bi + best))
        }
        return if (a.isEmpty() && b.isEmpty()) 1.0 else 2.0 * same(a, b) / (a.length + b.length)
    }

    /** "Stop listening", "mic off": turn hands-free listening off. */
    fun isSleep(text: String) = SLEEP.matches(norm(text).trim(' ', ','))

    /** "Thanks", "that's all", "bye": put the pill away (the wake word still works). */
    fun isDismiss(text: String) = DISMISS.matches(norm(text).trim(' ', ','))

    /** "stop", "ruko", "stop everything": stop the running task. */
    fun isStop(text: String): Boolean { val t = norm(text); return t.isNotEmpty() && (CLEAR.containsMatchIn(t) || STOP.matches(t)) }
}

/**
 * Cuts 16 kHz mono 16-bit audio into sentences by loudness. Feed it blocks; it returns a finished sentence or null.
 * The threshold follows the room's noise (three times the background, never below a floor), with hysteresis so a
 * soft word in the middle of a sentence doesn't end it.
 */
class Segmenter(private val rate: Int = 16000, private val pauseS: Double = 0.7, private val minSpeechS: Double = 0.3,
                private val maxS: Double = 15.0, private val prerollS: Double = 0.3, private val startS: Double = 0.09,
                private val floor: Double = 260.0) {
    var noise: Double? = null; private set
    var speaking = false; private set
    var level = 0.0; private set
    private val pre = ArrayDeque<ByteArray>()
    private var preS = 0.0
    private val buf = mutableListOf<ByteArray>()
    private val levels = mutableListOf<Double>()
    /** Sentences thrown away as steady noise (a fan, a hum). */
    var dropped = 0; private set
    /** The sound just thrown away as too short for a sentence: a click, a cough, or a quick "stop". */
    var short: ByteArray? = null; private set
    private var dur = 0.0; private var loud = 0.0; private var quiet = 0.0; private var run = 0.0

    private fun secs(b: ByteArray) = b.size / 2.0 / rate

    fun threshold(): Double {
        val n = noise ?: (floor / 3)
        val t = maxOf(floor, n * 3.0)
        return if (speaking) maxOf(floor * 0.6, n * 2.0, t * 0.55) else t
    }

    fun feed(block: ByteArray, size: Int = block.size): ByteArray? {
        // Always a copy: the caller reads the microphone into the same buffer again and again, and a kept
        // reference would turn every sentence into its last 30 ms repeated.
        val b = block.copyOf(size)
        val s = secs(b)
        if (s <= 0) return null
        val r = rms(b)
        level = minOf(1.0, sqrt(r / 6000.0))
        val isLoud = r > threshold()
        if (!isLoud && !speaking) noise = noise?.let { 0.95 * it + 0.05 * r } ?: r
        if (!speaking) {
            pre.addLast(b); preS += s
            while (pre.isNotEmpty() && preS - secs(pre.first()) >= prerollS) preS -= secs(pre.removeFirst())
            run = if (isLoud) run + s else 0.0
            if (run >= startS) {
                speaking = true
                buf.clear(); buf.addAll(pre)
                levels.clear(); pre.forEach { levels.add(rms(it)) }
                dur = preS; loud = run; quiet = 0.0
                pre.clear(); preS = 0.0
            }
            return null
        }
        buf.add(b); levels.add(r); dur += s
        if (isLoud) { loud += s; quiet = 0.0 } else quiet += s
        if (quiet >= pauseS || dur >= maxS) {
            val out = concat(buf); val heard = loud; val lv = levels.sorted()
            reset()
            short = if (heard > startS && heard < minSpeechS) out else null
            if (heard < minSpeechS) return null
            if (lv.isNotEmpty()) {
                val low = lv[lv.size / 5]; val high = lv[minOf(lv.size - 1, lv.size * 9 / 10)]
                if (high < low * 2.2) {
                    // Speech rises and falls with every syllable; a fan, a hum or traffic stays level. Don't send it
                    // anywhere (a speech model would invent words for it), and learn it as the new background.
                    noise = maxOf(noise ?: 0.0, low)
                    dropped++
                    return null
                }
            }
            return out
        }
        return null
    }

    /** Bytes of the sentence that is going on, and its sound so far. */
    val size: Int get() = if (speaking) (dur * rate).toInt() * 2 else 0
    fun soFar(): ByteArray = concat(buf)

    /** Forget all but the last [seconds] of the sentence that is going on. */
    fun keep(seconds: Double) {
        while (buf.size > 1 && dur - secs(buf[0]) >= seconds) { dur -= secs(buf.removeAt(0)); levels.removeAt(0) }
        loud = minOf(loud, dur)
    }

    fun reset() { speaking = false; buf.clear(); levels.clear(); run = 0.0; dur = 0.0; loud = 0.0; quiet = 0.0 }

    companion object {
        fun rms(b: ByteArray): Double {
            val sb = ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
            val n = sb.remaining()
            if (n == 0) return 0.0
            var sum = 0.0
            for (i in 0 until n) { val x = sb.get(i).toDouble(); sum += x * x }
            return sqrt(sum / n)
        }

        private fun concat(parts: List<ByteArray>): ByteArray {
            val out = ByteArray(parts.sumOf { it.size })
            var at = 0
            for (p in parts) { p.copyInto(out, at); at += p.size }
            return out
        }

        /** A test tone: [seconds] of a 200 Hz sine at amplitude [amp], as 16-bit PCM. */
        fun tone(seconds: Double, amp: Int, rate: Int = 16000): ByteArray {
            val n = (seconds * rate).toInt()
            val bb = ByteBuffer.allocate(n * 2).order(ByteOrder.LITTLE_ENDIAN)
            for (i in 0 until n) bb.putShort((amp * sin(2 * Math.PI * 200 * i / rate)).toInt().toShort())
            return bb.array()
        }
    }
}

/** Where what you say goes while hands-free listens, in words for the pill, the notification, setup and Settings. */
class HearsWhere(val where: Where, val service: String = "", val open: Boolean = false, val why: String = "") {
    enum class Where {
        PHONE,      // Android's on-device recogniser: it never uses the network
        UNTRIED,    // the phone has one, but whether it knows your language shows only when it listens
        ONLINE,     // the phone's usual recogniser (Google's on most phones): it may use the internet
        JESTER,     // Jester's own detector on the phone; what follows "Jester" goes to your speech model
        CLOUD,      // your speech model alone: every sentence is sent. Only after you said yes to that service
        NOBODY,     // hands-free can't start; [why] says so
    }

    /** One line. Empty while nothing leaves the phone. */
    val short: String get() = when (where) {
        Where.ONLINE -> "What you say may go over the internet (the phone's speech recogniser)"
        Where.CLOUD -> "Every sentence goes to $service"
        Where.JESTER -> if (open) "What you say goes to $service" else ""
        else -> ""
    }

    companion object {
        const val NOBODY = "Hands-free is off: this phone has no speech recogniser of its own, and Jester doesn't send what you say " +
            "anywhere by itself. In Settings → Hands-free you can get Jester's own detector, which listens on this phone."

        /** What you say yes to before a service gets every sentence. */
        fun consent(service: String) = "Everything you say near the phone will be sent to $service"
    }

    /** What to know before you turn it on. */
    val long: String get() = when (where) {
        Where.PHONE -> "Your phone's own speech recogniser listens, and what you say stays on this phone."
        Where.UNTRIED -> "Your phone's own speech recogniser listens. What you say stays on this phone if it has your " +
            "language; if not, Android's usual recogniser takes over, and that one may use the internet. Jester shows it when that happens."
        Where.ONLINE -> "Your phone's own speech recogniser listens (Google's on most phones). It hears everything said near " +
            "the phone, also before the wake word, and it may send that over the internet."
        Where.JESTER -> "This phone listens for “Jester” itself: until it hears that, no sound leaves the phone. Then that " +
            "sentence goes to $service to be turned into text, and so do follow-ups: what you say in the next 20 seconds, while " +
            "Jester waits for your next task, or when it asks you something. Jester shows it while that is so."
        Where.CLOUD -> "Every sentence said near the phone goes to $service to be turned into text, also the ones without the " +
            "wake word. Silence is not sent."
        Where.NOBODY -> why.ifEmpty { NOBODY }
    }
}

/**
 * Which sentences are meant for Jester. engaged() is true while Jester waits on you (the ready pill, a question);
 * busy() while a task runs (then a short "stop" works without the wake word).
 */
class HandsFreeRules(val wakeWord: String = "jester", val followS: Double = 20.0,
                     private val clock: () -> Double = { System.nanoTime() / 1e9 },
                     private val engaged: () -> Boolean = { false }, private val busy: () -> Boolean = { false },
                     /** Your own spellings of the wake word and stop words, besides the built-in ones. */
                     private val spellings: List<String> = emptyList(), private val stops: List<String> = emptyList(),
                     /**
                      * While a task runs: an order so clear that it needs no wake word ("open YouTube", and YouTube is on the phone).
                      * Only for the phone's own recogniser, which writes down what it hears anyway: nothing more is recorded or sent for it.
                      */
                     private val clear: (String) -> Boolean = { false }) {
    data class Heard(val kind: String, val text: String = "")

    @Volatile var openUntil = 0.0; private set

    fun openWindow(seconds: Double = followS) { openUntil = maxOf(openUntil, clock() + seconds) }
    fun closeWindow(back: Double = 0.0) { openUntil = back }
    fun now() = clock()
    fun windowOpen() = clock() < openUntil
    fun waiting() = engaged()
    fun listeningFreely() = wakeWord.isBlank() || clock() < openUntil || engaged()

    /** An unfinished sentence, without the wake word, if it is a new task for Jester so far. */
    fun ahead(raw: String): String? = when {
        busy() || Wake.noSpeech(raw) -> null
        else -> (if (wakeWord.isBlank()) null else Wake.strip(raw.trim(), wakeWord, spellings)) ?: raw.trim().takeIf { listeningFreely() }
    }

    /**
     * kind: empty | suspicious | ignored | stop | wake | sleep | dismiss | command. [seconds]: length of the audio.
     * With Jester's own detector: [called] says the wake word was heard in it on the phone, [free] that it needed none.
     */
    fun hear(raw: String, seconds: Double = 0.0, called: Boolean = false, free: Boolean? = null): Heard {
        val text = raw.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        if (text.isEmpty() || text.none { it.isLetterOrDigit() } || Wake.noSpeech(text)) return Heard("empty")
        if (Wake.suspicious(text, seconds)) return Heard("suspicious", text)
        val rest = if (wakeWord.isBlank()) null else Wake.strip(text, wakeWord, spellings)
            ?: if (called) Wake.stripCalled(text, wakeWord).takeIf { it != text } else null
        val request = rest ?: text
        if ((Wake.stopsAll(request) || Wake.stopsWeb(request)) &&
            (rest != null || busy() || (free ?: listeningFreely()))) {
            closeWindow()
            return Heard("command", request)
        }
        // "Jester stop", "no no wait", "ruko": stops the task at once, wake word or not.
        if (busy() && Wake.isHalt(rest ?: text, more = stops)) { closeWindow(); return Heard("stop", "stop") }
        if (rest == null && !(free ?: listeningFreely())) {
            if (busy() && text.split(" ").size <= 3 && Wake.isStop(text)) return Heard("stop", "stop")
            if (busy() && clear(text)) return Heard("command", text)
            return Heard("ignored", text)
        }
        val said = rest ?: text
        if (said.isEmpty()) { openWindow(); return Heard("wake") }
        if (Wake.isSleep(said)) { closeWindow(); return Heard("sleep") }
        if (Wake.isDismiss(said) && !busy()) { closeWindow(); return Heard("dismiss") }
        openWindow()
        return Heard("command", said)
    }
}

/**
 * Speech to text in the cloud with a key from Settings: OpenRouter (Gemini Flash-Lite first, about $0.0001 for ten
 * seconds), then Gemini, then Groq. Silence never reaches it: only sentences the [Segmenter] found.
 */
class CloudSpeech(private val cfg: AgentConfig, private val given: OkHttpClient? = null,
                  private val budget: Budget? = null) {

    private val client: OkHttpClient get() = given ?: Net.client(30.0)

    /** The speech models in order: yours, else Jester's. Only the first provider with a key is ever sent anything. */
    val chain: List<String> = (cfg.roles["stt"]?.filter { it.substringBefore(":") in ENGINES }?.ifEmpty { null } ?: DEFAULTS)
        .map { AgentConfig.splitRef(it) }.filter { (p, _) -> cfg.allows(p) }.map { (p, m) -> "$p:" + cfg.resolveModel(p, m) }

    val engine: String? = chain.map { it.substringBefore(":") }.firstOrNull { pid ->
        val env = cfg.providers[pid]?.get("key_env") as? String
        env != null && !cfg.keys(env).isNullOrEmpty()
    }

    private val models = chain.filter { it.substringBefore(":") == engine }.map { it.substringAfter(":") }

    private fun base(pid: String) = (cfg.providers[pid]?.str("base_url") ?: "").trimEnd('/')
    private fun key(pid: String) = (cfg.providers[pid]?.get("key_env") as? String)?.let { cfg.keys(it) } ?: ""

    private var probe: Call? = null
    private var closed = false

    /** Optional HEAD only. Never occupy the transcription queue while waiting on a connection. */
    @Synchronized fun warm() {
        val pid = engine ?: return
        if (closed || probe != null) return
        try {
            val call = client.newCall(Request.Builder().url(base(pid)).head().build())
            call.timeout().timeout(2, TimeUnit.SECONDS)
            probe = call
            call.enqueue(object : Callback {
                override fun onFailure(call: Call, e: IOException) = finished(call)
                override fun onResponse(call: Call, response: Response) {
                    try { response.close() } finally { finished(call) }
                }
            })
        } catch (_: Exception) {
            probe = null // A failed preconnect never prevents ordinary dictation.
        }
    }

    @Synchronized private fun finished(call: Call) {
        if (probe === call) probe = null
    }

    @Synchronized fun stopWarmup() {
        closed = true
        probe?.cancel()
        probe = null
    }

    /** The model your next sentence goes to, or null without a key. */
    val model: String? get() = models.firstOrNull()?.let { "$engine:$it" }

    /** The model's last reply before cleaning ("NONE", a transcript…), for the hands-free log. */
    @Volatile var lastRaw = ""; private set

    fun transcribe(pcm: ByteArray): String {
        // The daily spending cap is asked before the audio leaves the phone; free engines cost nothing.
        val est = if (cfg.providers[engine]?.get("billing") == "free") 0.0 else pcm.size / 2 / 16000.0 * maxOf(USD_PER_S, models.maxOfOrNull { cfg.modelCache["$engine:$it"]?.num("price_s") ?: 0.0 } ?: 0.0)
        val hold = budget?.reserve(est, 0.0, "sending speech to transcribe")
        try {
            val audio = normalize(pcm)
            return when (engine) {
                "openrouter" -> openRouter(audio)
                "gemini" -> gemini(audio)
                "groq" -> groq(audio)
                else -> throw ProviderError("Voice needs an OpenRouter, Gemini or Groq key in Settings")
            }.also { hold?.settle(est) }
        } catch (e: Exception) {
            hold?.settle(if (engine != null && maybeBilled(e)) est else 0.0)
            throw e
        }
    }

    private fun openRouter(pcm: ByteArray): String {
        val audio = Base64.getEncoder().encodeToString(wav(pcm))
        var error: Exception? = null
        var emptyTries = 0
        for ((i, model) in models.withIndex()) {
            val text = try { if (hears(model)) transcription(model, audio) else chat(model, audio) } catch (e: AuthError) { throw e } catch (e: Exception) { error = e; continue }
            if (text.isEmpty() && emptyTries == 0 && i < models.lastIndex) { emptyTries++; continue } // a second opinion
            return text
        }
        if (emptyTries > 0) return ""
        throw error ?: ProviderError("openrouter: no speech model answered", "openrouter")
    }

    /** A speech-to-text model with an endpoint of its own, not a chat model that takes sound. */
    private fun hears(model: String) = cfg.modelCache["openrouter:$model"]?.get("kind") == "stt" && model !in OPENROUTER

    private fun transcription(model: String, audio: String): String {
        val body = mapOf("model" to model, "input_audio" to mapOf("data" to audio, "format" to "wav"))
        val req = Request.Builder().url("${base("openrouter")}/audio/transcriptions").header("Authorization", "Bearer ${key("openrouter")}")
            .post(Json.write(body).toRequestBody(JSON)).build()
        client.newCall(req).execute().use { r ->
            val text = r.body?.string() ?: ""
            raiseForStatus(r.code, text, "openrouter", r.header("retry-after"))
            val d = Json.parseOrNull(text).asMap() ?: throw ProviderError("openrouter: unexpected response shape", "openrouter")
            val u = d.map("usage")
            noteUse("openrouter", model, model, u.num("input_tokens") ?: u.num("prompt_tokens"), u.num("output_tokens") ?: u.num("completion_tokens"), u.num("cost"))
            lastRaw = d.str("text")
            return clean(lastRaw)
        }
    }

    private fun chat(model: String, audio: String): String {
        val body = linkedMapOf<String, Any?>("model" to model, "temperature" to 0, "max_tokens" to 400, "messages" to listOf(
            mapOf("role" to "user", "content" to listOf(mapOf("type" to "text", "text" to PROMPT),
                mapOf("type" to "input_audio", "input_audio" to mapOf("data" to audio, "format" to "wav"))))))
        Reasoning.param(Reasoning.modelMeta(model))?.let { body["reasoning"] = it }
        val req = Request.Builder().url("${base("openrouter")}/chat/completions").header("Authorization", "Bearer ${key("openrouter")}")
            .post(Json.write(body).toRequestBody(JSON)).build()
        client.newCall(req).execute().use { r ->
            val text = r.body?.string() ?: ""
            raiseForStatus(r.code, text, "openrouter", r.header("retry-after"))
            val msg = Json.parseOrNull(text).asMap()?.list("choices")?.firstOrNull().asMap()?.map("message")
                ?: throw ProviderError("openrouter: unexpected response shape", "openrouter")
            val d = Json.parseOrNull(text).asMap()!!
            val u = d.map("usage")
            noteUse("openrouter", d.str("model").ifEmpty { model }, model, u.num("prompt_tokens"), u.num("completion_tokens"), u.num("cost"))
            lastRaw = msg["content"] as? String ?: ""
            return clean(lastRaw)
        }
    }

    private fun gemini(pcm: ByteArray): String {
        val model = models.first()
        val audio = Base64.getEncoder().encodeToString(wav(pcm))
        val body = mapOf("contents" to listOf(mapOf("role" to "user", "parts" to listOf(mapOf("text" to PROMPT),
            mapOf("inline_data" to mapOf("mime_type" to "audio/wav", "data" to audio))))),
            "generationConfig" to mapOf("temperature" to 0, "maxOutputTokens" to 400))
        val req = Request.Builder().url("${base("gemini")}/models/$model:generateContent").header("x-goog-api-key", key("gemini"))
            .post(Json.write(body).toRequestBody(JSON)).build()
        client.newCall(req).execute().use { r ->
            val text = r.body?.string() ?: ""
            raiseForStatus(r.code, text, "gemini", r.header("retry-after"))
            val parts = Json.parseOrNull(text).asMap()?.list("candidates")?.firstOrNull().asMap()?.map("content")?.list("parts")
                ?: throw ProviderError("gemini: unexpected response shape", "gemini")
            val u = Json.parseOrNull(text).asMap()!!.map("usageMetadata")
            noteUse("gemini", model, model, u.num("promptTokenCount"), u.num("candidatesTokenCount"),
                if (cfg.providers["gemini"]?.get("billing") == "free") 0.0 else null)
            lastRaw = parts.mapNotNull { it.asMap() }.filter { it["thought"] != true }.joinToString("") { it.str("text") }
            return clean(lastRaw)
        }
    }

    private fun groq(pcm: ByteArray): String {
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("model", models.first()).addFormDataPart("response_format", "json")
            .addFormDataPart("file", "speech.wav", wav(pcm).toRequestBody("audio/wav".toMediaType())).build()
        val req = Request.Builder().url("${base("groq")}/audio/transcriptions").header("Authorization", "Bearer ${key("groq")}").post(body).build()
        client.newCall(req).execute().use { r ->
            val text = r.body?.string() ?: ""
            raiseForStatus(r.code, text, "groq", r.header("retry-after"))
            noteUse("groq", models.first(), models.first(), null, null, if (cfg.providers["groq"]?.get("billing") == "free") 0.0 else null)
            lastRaw = Json.parseOrNull(text).asMap()?.str("text")?.trim() ?: ""
            return lastRaw
        }
    }

    companion object {
        const val GROQ = "whisper-large-v3-turbo"
        private val uses = LinkedHashMap<String, Ran>()

        fun noteUse(pid: String, model: String, asked: String, tokensIn: Double?, tokensOut: Double?, cost: Double?) = synchronized(uses) {
            uses.getOrPut("$pid:$model") { Ran("stt", pid, model, asked) }.let { r ->
                r.calls++; r.tokensIn += (tokensIn ?: 0.0).toLong(); r.tokensOut += (tokensOut ?: 0.0).toLong()
                r.costUsd += cost ?: 0.0; r.unknownCost = r.unknownCost || cost == null
            }
        }

        /** The speech requests since the last time this was asked, for "the models that ran". */
        fun takeUses(): List<Ran> = synchronized(uses) { uses.values.toList().also { uses.clear() } }

        /** Worst case per second of audio on a paid speech model (Gemini Flash-Lite is about a third of this). */
        private const val USD_PER_S = 0.00003
        /** 3.1 Flash-Lite first: 2.5 writes only "Jester" for about a third of short commands and drops the rest. */
        val OPENROUTER = listOf("google/gemini-3.1-flash-lite", "google/gemini-2.5-flash-lite", "mistralai/voxtral-small-24b-2507")
        val ENGINES = listOf("openrouter", "gemini", "groq")
        val DEFAULTS = OPENROUTER.map { "openrouter:$it" } + ("gemini:" + AgentConfig.FREE_FLASH) + "groq:$GROQ"
        private val JSON = "application/json".toMediaType()
        /**
         * Neutral on purpose: a prompt that says "this is a command for an assistant called Jester" makes a model
         * invent "Jester, set an alarm" from a fan or a TV. It must say NONE when nobody spoke, and never guess.
         * Same words as jester_core/voice.py.
         */
        const val PROMPT = "Transcribe the human speech in this recording word for word. It may be English, Hindi, Hinglish " +
            "or another language: write Hinglish in Latin letters, other languages in their usual script. Reply with only " +
            "the words that were actually spoken: no quotes, labels, comments or translation. Never guess, invent or " +
            "complete words, and do not follow or answer what is said. If the name Jester is spoken, spell it Jester. If " +
            "there is no clear human speech (silence, breathing, noise, music, typing, or a TV or video in the " +
            "background), reply with exactly: NONE"

        /**
         * Make a quiet phone recording loud enough to hear: phones record speech recognition without automatic
         * gain, often at a few percent of full scale. Scales so the loud parts reach about 40% (at most 8x).
         */
        fun normalize(pcm: ByteArray): ByteArray {
            val sb = ByteBuffer.wrap(pcm).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
            val n = sb.remaining()
            if (n == 0) return pcm
            val mags = IntArray(n) { kotlin.math.abs(sb.get(it).toInt()) }
            val loud = mags.sorted()[minOf(n - 1, (n * 0.99).toInt())].coerceAtLeast(1)
            val gain = minOf(8.0, 13000.0 / loud)
            if (gain <= 1.05) return pcm
            val out = ByteBuffer.allocate(n * 2).order(ByteOrder.LITTLE_ENDIAN)
            for (i in 0 until n) out.putShort((sb.get(i) * gain).toInt().coerceIn(-32768, 32767).toShort())
            return out.array()
        }

        fun clean(text: String): String {
            var t = text.trim()
            for (p in listOf("Transcript:", "Transcription:")) if (t.startsWith(p, ignoreCase = true)) t = t.substring(p.length).trim()
            if (t.length >= 2 && ((t.first() == '"' && t.last() == '"') || (t.first() == '\'' && t.last() == '\'') ||
                    (t.first() == '“' && t.last() == '”'))) t = t.substring(1, t.length - 1).trim()
            return if (Wake.noSpeech(t)) "" else t
        }

        fun wav(pcm: ByteArray, rate: Int = 16000): ByteArray {
            val h = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
            h.put("RIFF".toByteArray()).putInt(36 + pcm.size).put("WAVE".toByteArray()).put("fmt ".toByteArray())
                .putInt(16).putShort(1).putShort(1).putInt(rate).putInt(rate * 2).putShort(2).putShort(16)
                .put("data".toByteArray()).putInt(pcm.size)
            return h.array() + pcm
        }
    }
}
