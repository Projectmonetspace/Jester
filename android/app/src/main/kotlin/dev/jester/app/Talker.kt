package dev.jester.app

import android.content.Context
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import dev.jester.agent.Speech
import java.util.Locale

/**
 * Jester's voice on the phone: replies read aloud with Android's own text-to-speech (free, on the phone, no key).
 * Hindi text uses a Hindi voice when the phone has one, else it is only shown. Talking over it stops it; what the
 * microphone hears is checked against what it just said, so its own voice is never taken for you.
 */
object Talker : TextToSpeech.OnInitListener {
    private var tts: TextToSpeech? = null
    @Volatile private var ready = false
    private var pending: String? = null
    @Volatile private var said = ""
    @Volatile private var until = 0L

    private fun engine(ctx: Context): TextToSpeech = tts ?: TextToSpeech(ctx.applicationContext, this).also { tts = it }

    override fun onInit(status: Int) {
        ready = status == TextToSpeech.SUCCESS
        val p = pending
        pending = null
        if (ready && p != null) say(p)
    }

    val speaking: Boolean get() = tts?.isSpeaking == true

    /** Start saying [text] (cleaned and shortened). False if the phone has no voice for its language. */
    fun say(text: String): Boolean {
        val t = Speech.clean(text, JesterApp.instance.prefs.num("voice.speak_chars").toInt())
        if (t.isEmpty()) return false
        val e = engine(JesterApp.instance)
        if (!ready) { pending = text; return true }  // the engine is still starting: say it when it's up
        val hindi = Speech.language(t) == "hi"
        val want = if (hindi) Locale.forLanguageTag("hi-IN") else Locale.getDefault().takeIf { it.language == "en" } ?: Locale.US
        val r = e.setLanguage(want)
        if (r == TextToSpeech.LANG_MISSING_DATA || r == TextToSpeech.LANG_NOT_SUPPORTED) {
            if (hindi) return false
            e.setLanguage(Locale.US)
        }
        if (JesterApp.instance.prefs.onlyOne.isNotEmpty() && e.voice?.isNetworkConnectionRequired == true) {     // that voice is made online, by another company
            e.voice = e.voices.orEmpty().firstOrNull { it.locale.language == want.language && !it.isNetworkConnectionRequired } ?: return false
        }
        e.setSpeechRate(1.0f + JesterApp.instance.prefs.speakRate / 20f)
        said = t
        until = SystemClock.elapsedRealtime() + (t.length * 1000L / 12) + echoMs()
        e.speak(t, TextToSpeech.QUEUE_FLUSH, null, "jester")
        return true
    }

    /** How long after it spoke the microphone may still give its words. */
    private fun echoMs() = ((Speech.rules()["echo_after_s"] as? Number)?.toDouble() ?: 2.5).times(1000).toLong()

    /** Stop talking now (you started speaking, a new task began, or Stop). */
    fun stop() {
        pending = null
        tts?.stop()
        until = minOf(until, SystemClock.elapsedRealtime() + echoMs())      // a moment later all that is heard is you
    }

    /** What it is saying or has just said ("": nothing that the microphone could still have in it). */
    val saying: String get() = if (SystemClock.elapsedRealtime() < until) said else ""

    /** Is this transcript Jester's own voice, heard while (or just after) it spoke? */
    fun isEcho(heard: String): Boolean = saying.let { it.isNotEmpty() && Speech.isEcho(heard, it) }
}
