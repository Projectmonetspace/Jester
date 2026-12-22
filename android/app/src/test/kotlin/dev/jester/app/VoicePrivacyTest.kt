package dev.jester.app

import android.Manifest
import android.app.NotificationManager
import android.content.ComponentName
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.speech.RecognitionService
import android.speech.SpeechRecognizer
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.jester.agent.HearsWhere.Where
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

    @Test fun `it says who gets your speech before you turn it on`() {
        assertEquals(Where.NOBODY, ListenService.hearsWhere(app).where)      // no recogniser, no key
        app.keys.set("OPENROUTER_API_KEY", "sk-or-test")
        val cloud = ListenService.hearsWhere(app)
        assertEquals(Where.CLOUD, cloud.where)
        assertTrue(cloud.long, "OpenRouter" in cloud.long && "without the wake word" in cloud.long)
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
        val c = Robolectric.buildActivity(MainActivity::class.java).create()
        c.get().setContent { JesterTheme(false) { Surface { Column(Modifier.padding(24.dp)) { VoiceChoice() } } } }
        c.start().resume().visible()
        shadowOf(Looper.getMainLooper()).idle()
        assertFalse(app.prefs.handsFree)
        val dir = System.getenv("JESTER_PICTURES") ?: return
        val v = c.get().window.decorView
        val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
        v.draw(Canvas(b))
        File(dir, "voice-choice.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }
}
