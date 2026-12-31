package dev.jester.app

import android.Manifest
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Intent
import android.content.IntentFilter
import android.os.Looper
import android.speech.RecognitionService
import android.speech.SpeechRecognizer
import dev.jester.agent.CloudSpeech
import dev.jester.agent.Ears
import dev.jester.agent.HearsWhere.Where
import dev.jester.agent.LocalEars
import dev.jester.agent.Segmenter
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowAudioRecord
import org.robolectric.shadows.ShadowSpeechRecognizer
import java.io.File

/** Hands-free is your choice, and Jester says when what you say can leave the phone. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class VoicePrivacyTest {
    private val app get() = RuntimeEnvironment.getApplication() as JesterApp
    private val raw get() = app.getSharedPreferences("jester_settings", 0)
    private val note get() = shadowOf(app.getSystemService(NotificationManager::class.java)).allNotifications
        .first { it.extras.getCharSequence("android.title").toString() == "Jester is listening" }.extras.getCharSequence("android.text").toString()

    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Before fun setUp() {
        shadowOf(app).grantPermissions(Manifest.permission.RECORD_AUDIO)
    }

    private fun recogniser(onDevice: Boolean) {
        val pm = shadowOf(app.packageManager)
        val c = ComponentName("com.example.recogniser", "com.example.recogniser.Ears")
        pm.addServiceIfNotPresent(c)
        pm.addIntentFilterForService(c, IntentFilter(RecognitionService.SERVICE_INTERFACE))
        ShadowSpeechRecognizer.setIsOnDeviceRecognitionAvailable(onDevice)
    }

    private fun listen() = Robolectric.buildService(ListenService::class.java, Intent(app, ListenService::class.java)).create().startCommand(0, 1)
        .also { shadowOf(Looper.getMainLooper()).idle() }

    @Test fun `hands-free is off on a new phone and stays on after an upgrade`() {
        raw.edit().clear().commit()
        app.prefs.settleHandsFree()
        assertFalse(app.prefs.handsFree)
        app.prefs.onboarded = true              // set up later: still off
        app.prefs.settleHandsFree()
        assertFalse(app.prefs.handsFree)
        raw.edit().clear().putBoolean("onboarded", true).commit()   // 0.6.2, never touched the switch: it was on
        app.prefs.settleHandsFree()
        assertTrue(app.prefs.handsFree)
        raw.edit().clear().putBoolean("onboarded", true).putBoolean("hands_free", false).commit()
        app.prefs.settleHandsFree()
        assertFalse(app.prefs.handsFree)
    }

    @Test fun `without a recogniser hands-free stays off and says why, also with a key`() {
        raw.edit().clear().putBoolean("hands_free", true).commit()           // on in an older version, which went to the cloud by itself
        assertEquals(Where.NOBODY, ListenService.hearsWhere(app).where)
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        val off = ListenService.hearsWhere(app)
        assertEquals(Where.NOBODY, off.where)
        assertTrue(off.long, "Hands-free is off" in off.long && "no speech recogniser" in off.long && "Jester's own detector" in off.long)
        assertEquals(off.long, ListenService.start(app))
        listen()
        assertFalse(ListenService.active.value)
        assertEquals("", app.prefs.handsFreeEngine)
        assertTrue(app.prefs.handsFree)                                       // your switch is kept, for when it can listen
    }

    @Test fun `the cloud alone needs a yes for that provider`() {
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        raw.edit().clear().putString("hands_free_engine", "cloud").commit()   // chosen in an older version, without the question
        val ask = ListenService.hearsWhere(app)
        assertEquals(Where.NOBODY, ask.where)
        assertTrue(ask.long, "Everything you say near the phone will be sent to OpenRouter" in ask.long)
        listen()
        assertFalse(ListenService.active.value)
        app.prefs.cloudYes = "openrouter"
        assertEquals(Where.CLOUD, ListenService.hearsWhere(app).where)
        app.prefs.cloudYes = "groq"                                           // the yes was for another one
        assertEquals(Where.NOBODY, ListenService.hearsWhere(app).where)
    }

    @Test fun `Jester's own detector is offered and never fetched by itself`() {
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        raw.edit().clear().putString("hands_free_engine", "jester").commit()
        assertTrue(ListenService.hearsWhere(app).long.contains("isn't on this phone"))
        assertEquals(55, app.wakeFiles.megabytes(false))
        assertEquals(44, app.wakeFiles.megabytes(true))
        assertNull(WakeDownload.state.value.progress)
        assertFalse(File(app.noBackupFilesDir, "wake").exists())
    }

    /** The real service with a pretend microphone and detector: every web request it makes lands in [asked]. */
    private val asked = java.util.concurrent.CopyOnWriteArrayList<String>()
    private val sounds = java.util.concurrent.LinkedBlockingQueue<ByteArray>()

    private fun service(vararg heard: Any): org.robolectric.android.controller.ServiceController<ListenService> {
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        raw.edit().clear().putString("hands_free_engine", "jester").commit()
        pretendDetector(app)
        val todo = java.util.concurrent.LinkedBlockingQueue(heard.toList())
        ListenService.openEars = { object : Ears {
            override fun hear(pcm: ByteArray) = todo.poll().let { if (it is Throwable) throw it else it as LocalEars.Heard? ?: LocalEars.Heard("") }
            override fun close() {}
        } }
        ListenService.makeSpeech = { cfg -> CloudSpeech(cfg, OkHttpClient.Builder().addInterceptor { c ->
            asked += c.request().method
            Response.Builder().request(c.request()).protocol(Protocol.HTTP_1_1).code(200).message("OK")
                .body("""{"choices":[{"message":{"content":"Jester"}}]}""".toResponseBody("application/json".toMediaType())).build()
        }.build()) }
        ShadowAudioRecord.setSourceProvider { object : ShadowAudioRecord.AudioRecordSource {
            override fun readInByteArray(audioData: ByteArray, offset: Int, size: Int, isBlocking: Boolean): Int {
                val b = sounds.poll(5, java.util.concurrent.TimeUnit.MILLISECONDS) ?: Segmenter.tone(0.03, 40)
                b.copyInto(audioData, offset); return b.size
            }
        } }
        return listen()
    }

    private fun say() { (Segmenter.tone(0.6, 40) + Segmenter.tone(0.8, 4000) + Segmenter.tone(1.0, 40)).toList().chunked(960).forEach { sounds.put(it.toByteArray()) } }

    private fun stayed() = ListenService.log.value.count { "stayed on this phone" in it }

    @Test fun `with Jester's own detector the service sends nothing before the wake word`() {
        val before = stayed()
        val s = service(LocalEars.Heard(""), LocalEars.Heard(""), LocalEars.Heard("wake", 0.0, true))
        assertEquals(Where.JESTER, ListenService.where.value?.where)
        assertFalse(note, "goes to" in note)
        say(); say()
        until("two private sentences") { stayed() >= before + 2 }
        assertEquals(emptyList<String>(), asked.toList())
        say()
        until("the call") { "POST" in asked }
        until("the notification") { "OpenRouter" in note }                      // while a follow-up would go there
        s.destroy()
    }

    @Test fun `when the detector breaks twice the service stops and nothing was sent`() {
        val s = service(RuntimeException("boom"), UnsatisfiedLinkError("boom"))
        say(); say()
        until("the end") { ListenService.log.value.any { "can't listen for the wake word any more" in it } }
        assertEquals(emptyList<String>(), asked.toList())
        until("the service stops") { shadowOf(s.get()).isStoppedBySelf }        // posted after the line in the log
        s.destroy()
    }

    @Test fun `it says who gets your speech before you turn it on`() {
        raw.edit().clear().commit()
        recogniser(onDevice = false)
        assertTrue(ListenService.hearsWhere(app).long.contains("may send that over the internet"))
        recogniser(onDevice = true)
        assertEquals(Where.UNTRIED, ListenService.hearsWhere(app).where)
    }

    @Test fun `the notification changes when the phone's recogniser goes online`() {
        recogniser(onDevice = true)
        val service = listen()
        assertEquals(Where.PHONE, ListenService.where.value?.where)
        assertFalse(note, "internet" in note)
        shadowOf(ShadowSpeechRecognizer.getLatestSpeechRecognizer()).triggerOnError(SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE)
        shadowOf(Looper.getMainLooper()).idleFor(java.time.Duration.ofSeconds(1))
        assertEquals(Where.ONLINE, ListenService.where.value?.where)
        assertTrue(note, "over the internet" in note)
        service.destroy()
        assertNull(ListenService.where.value)
    }

    @Test fun `the choice in setup on the pretend phone`() {
        raw.edit().clear().putString("hands_free_engine", "phone").commit()
        recogniser(onDevice = false)
        val screen = Screen { VoiceChoice() }
        assertFalse(app.prefs.handsFree)
        screen.picture("voice-choice")
        screen.close()
    }
}
