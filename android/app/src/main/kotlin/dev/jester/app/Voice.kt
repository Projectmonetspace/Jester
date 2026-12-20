package dev.jester.app

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import dev.jester.agent.Json
import dev.jester.agent.Redact
import dev.jester.agent.Spec
import dev.jester.agent.asMap
import dev.jester.agent.list
import dev.jester.agent.map
import dev.jester.agent.str
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** Push-to-talk. Callbacks arrive on the main thread. */
interface Voice {
    fun start(onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit)
    /** Stop listening and transcribe what was said. */
    fun stop()
    fun cancel()

    companion object {
        fun create(context: Context): Voice {
            val app = JesterApp.instance
            return if (app.prefs.voiceEngine == "groq" && app.keys.has("GROQ_API_KEY")) GroqVoice(context) else SystemVoice(context)
        }
    }
}

/** Android's SpeechRecognizer; on-device when the phone offers it (Android 12+), so audio stays on the phone. */
class SystemVoice(private val context: Context) : Voice {
    private var rec: SpeechRecognizer? = null

    override fun start(onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit) {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) { onError("No speech recogniser on this phone. Try Groq in Settings."); return }
        val r = if (android.os.Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(context))
            SpeechRecognizer.createOnDeviceSpeechRecognizer(context) else SpeechRecognizer.createSpeechRecognizer(context)
        rec = r
        r.setRecognitionListener(object : RecognitionListener {
            override fun onPartialResults(b: Bundle?) { best(b)?.let(onPartial) }
            override fun onResults(b: Bundle?) { onFinal(best(b) ?: ""); destroy() }
            override fun onError(error: Int) {
                onError(when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "Didn't catch that"
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Jester needs the microphone permission"
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Speech recognition needs a connection"
                    else -> "Speech recognition failed ($error)"
                })
                destroy()
            }
            override fun onReadyForSpeech(p: Bundle?) {}
            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(v: Float) {}
            override fun onBufferReceived(b: ByteArray?) {}
            override fun onEndOfSpeech() {}
            override fun onEvent(t: Int, p: Bundle?) {}
        })
        r.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true))
    }

    private fun best(b: Bundle?) = b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim()?.ifEmpty { null }
    override fun stop() { rec?.stopListening() }
    override fun cancel() { rec?.cancel(); destroy() }
    private fun destroy() { rec?.destroy(); rec = null }
}

/** Records 16 kHz mono audio and sends it to Groq's Whisper endpoint (the key comes from the Keystore). */
class GroqVoice(private val context: Context) : Voice {
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var recording = false
    @Volatile private var cancelled = false
    private var worker: Thread? = null

    @SuppressLint("MissingPermission") // the caller checks RECORD_AUDIO first
    override fun start(onPartial: (String) -> Unit, onFinal: (String) -> Unit, onError: (String) -> Unit) {
        val rate = 16000
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = try { AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, min * 4) }
            catch (e: Exception) { onError("Could not open the microphone"); return }
        recording = true; cancelled = false
        onPartial("Listening…")
        worker = thread(name = "jester-voice") {
            val pcm = ByteArrayOutputStream()
            val buf = ByteArray(min)
            rec.startRecording()
            val t0 = System.currentTimeMillis()
            while (recording && System.currentTimeMillis() - t0 < 30_000) {
                val n = rec.read(buf, 0, buf.size)
                if (n > 0) pcm.write(buf, 0, n)
            }
            rec.stop(); rec.release()
            if (cancelled) return@thread
            if (pcm.size() < rate * 2 * 0.35) { main.post { onError("Too short") }; return@thread }
            main.post { onPartial("Transcribing…") }
            try {
                val text = transcribe(wav(pcm.toByteArray(), rate))
                main.post { onFinal(text) }
            } catch (e: Exception) {
                main.post { onError(Redact.apply("Transcription failed: ${e.message}").take(120)) }
            }
        }
    }

    private fun transcribe(wav: ByteArray): String {
        val key = JesterApp.instance.keys.get("GROQ_API_KEY") ?: throw IllegalStateException("no GROQ_API_KEY")
        val base = Spec.catalog().map("providers").map("groq").str("base_url", "https://api.groq.com/openai/v1").trimEnd('/')
        val model = Spec.catalog().map("voice").map("android").list("cloud").map { it.toString() }
            .firstOrNull { it.startsWith("groq:") }?.substringAfter(":") ?: "whisper-large-v3-turbo"
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("model", model).addFormDataPart("response_format", "json")
            .addFormDataPart("file", "speech.wav", wav.toRequestBody("audio/wav".toMediaType())).build()
        val client = OkHttpClient.Builder().callTimeout(30, TimeUnit.SECONDS).build()
        client.newCall(Request.Builder().url("$base/audio/transcriptions").header("Authorization", "Bearer $key").post(body).build()).execute().use { r ->
            val text = r.body?.string() ?: ""
            if (!r.isSuccessful) throw IllegalStateException("HTTP ${r.code}")
            return Json.parseOrNull(text).asMap()?.str("text")?.trim() ?: ""
        }
    }

    private fun wav(pcm: ByteArray, rate: Int): ByteArray {
        val h = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
        h.put("RIFF".toByteArray()).putInt(36 + pcm.size).put("WAVE".toByteArray()).put("fmt ".toByteArray())
            .putInt(16).putShort(1).putShort(1).putInt(rate).putInt(rate * 2).putShort(2).putShort(16)
            .put("data".toByteArray()).putInt(pcm.size)
        return h.array() + pcm
    }

    override fun stop() { recording = false }
    override fun cancel() { cancelled = true; recording = false }
}
