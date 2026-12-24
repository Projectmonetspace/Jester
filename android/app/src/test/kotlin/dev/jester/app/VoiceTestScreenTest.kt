package dev.jester.app

import android.Manifest
import dev.jester.agent.Ears
import dev.jester.agent.LocalEars
import dev.jester.agent.Segmenter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowAudioRecord
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/** "Test my voice": counts what the detector hears; no speech model is ever made, so nothing can be sent. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class VoiceTestScreenTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Test fun `it counts each word and sends nothing`() {
        val app = RuntimeEnvironment.getApplication() as JesterApp
        shadowOf(app).grantPermissions(Manifest.permission.RECORD_AUDIO)
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        app.getSharedPreferences("jester_settings", 0).edit().clear().putString("hands_free_engine", "jester").commit()
        pretendDetector(app)
        val heard = LinkedBlockingQueue(listOf(LocalEars.Heard("wake", 0.0, true), LocalEars.Heard(""), LocalEars.Heard("wake", 0.0, true)))
        var closed = false
        ListenService.openEars = { object : Ears {
            override fun hear(pcm: ByteArray) = heard.poll() ?: LocalEars.Heard("")
            override fun close() { closed = true }
        } }
        var sending = 0
        val make = ListenService.makeSpeech
        ListenService.makeSpeech = { sending++; make(it) }
        val sounds = LinkedBlockingQueue<ByteArray>()
        ShadowAudioRecord.setSourceProvider { object : ShadowAudioRecord.AudioRecordSource {
            override fun readInByteArray(audioData: ByteArray, offset: Int, size: Int, isBlocking: Boolean): Int {
                val b = sounds.poll(5, TimeUnit.MILLISECONDS) ?: Segmenter.tone(0.03, 40)
                b.copyInto(audioData, offset); return b.size
            }
        } }
        fun say() = (Segmenter.tone(0.6, 40) + Segmenter.tone(0.8, 4000) + Segmenter.tone(1.0, 40)).toList().chunked(960).forEach { sounds.put(it.toByteArray()) }

        val screen = Screen { HandsFreeEngine() }
        screen.sees("Do you also speak Hindi?")
        screen.picture("detector")
        screen.tap("Test my voice")
        screen.sees("Say “Jester” (1 of 5)")
        assertTrue(ListenService.muted)                              // hands-free lets go of the microphone
        say(); screen.sees("1 of 1")
        say(); screen.sees("1 of 2")
        say(); screen.sees("2 of 3")
        screen.tap("It didn't react"); screen.sees("2 of 4")
        screen.picture("voice-test")
        screen.tap("Skip"); screen.sees("Say “Stop” (1 of 5)")
        repeat(7) { screen.tap("Skip"); shadowOf(android.os.Looper.getMainLooper()).idle() }
        until("the result") { screen.texts().any { it.startsWith("Heard 2 of 4") } }
        screen.tap("Close")
        until("the microphone is let go") { closed && !ListenService.muted }
        assertEquals(0, sending)
        assertFalse(app.filesDir.walk().any { it.extension in setOf("wav", "pcm") })
        screen.close()
    }
}
