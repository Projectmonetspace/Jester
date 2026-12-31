package dev.jester.app

import android.app.AlarmManager
import android.app.KeyguardManager
import android.app.NotificationManager
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.jester.agent.list
import dev.jester.agent.str
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.android.controller.ServiceController
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowChoreographer
import org.robolectric.shadows.ShadowSystemClock
import java.io.File
import java.time.Duration
import java.time.LocalDateTime

/** The real app on a pretend phone: it opens, its alarm is set, reminders are shown, tasks count down or wait for a tap. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class ScheduledTest {
    private val app get() = RuntimeEnvironment.getApplication() as JesterApp
    private val alarms get() = shadowOf(app.getSystemService(AlarmManager::class.java))
    private val notes get() = shadowOf(app.getSystemService(NotificationManager::class.java))
    private val titles get() = notes.allNotifications.map { it.extras.getCharSequence("android.title").toString() }
    private var service: ServiceController<JesterService>? = null

    /** Time passes, a second at a time (idleFor would draw every frame of the pill's animation). */
    private fun pass(s: Long) {
        val looper = shadowOf(Looper.getMainLooper())
        looper.idle()
        repeat(s.toInt()) { ShadowSystemClock.advanceBy(Duration.ofSeconds(1)); looper.idle() }
    }
    private fun connect() { service = Robolectric.buildService(JesterService::class.java).create().also { org.robolectric.util.ReflectionHelpers.callInstanceMethod<Any?>(it.get(), "onServiceConnected") }; pass(0) }

    /** A schedule that is due now, as if its time had just come. */
    private fun due(kind: String, text: String): String {
        val at = LocalDateTime.now().minusSeconds(1).withNano(0)
        File(app.filesDir, "schedules.json").writeText("""{"paused": false, "schedules": [{"id": "abc", "kind": "$kind", "text": "$text", "on": true,
            "next": "$at", "added": "$at", "when": {"type": "once", "at": "$at"}}]}""")
        Scheduled.restart()
        return "abc"
    }

    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Before fun unlocked() {
        ShadowChoreographer.setPaused(true)                 // frames are drawn when time passes, they don't make it pass
        ShadowChoreographer.setFrameDelay(Duration.ofMillis(16))
        Scheduled.restart()
        TaskRunner.publish(mapOf("state" to "hidden"))
        app.prefs.onboarded = true
        app.prefs.handsFree = false
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(false)
    }

    @Test fun theAppOpens() {
        val a = Robolectric.buildActivity(MainActivity::class.java).setup()
        pass(1)
        assertFalse(a.get().isFinishing)
        a.pause().stop().destroy()
    }

    @Test fun settingsOpenWithSchedulesInThem() {
        listOf("every day at 9 check my email", "remind me every monday at 6 pm to water the plants", "pause my schedules")
            .forEach { TaskRunner.handleMemory(it) }
        picture("settings") { JesterTheme { SettingsScreen {} } }
        picture("schedules") { JesterTheme { Surface { Column(Modifier.padding(16.dp)) { SchedulesList() } } } }
        TaskRunner.card("Starting in 7 s: check my email", "", listOf("start", "skip"))
        picture("pill") { JesterTheme { HudPill(TaskRunner.hud.value, null) } }
    }

    /** Show it in a window of its own; to look at when JESTER_PICTURES names a folder. */
    private fun picture(name: String, content: @Composable () -> Unit) {
        val c = Robolectric.buildActivity(MainActivity::class.java).create()
        val a = c.get()
        a.setContent(content = content)
        c.start().resume().visible()
        pass(2)
        val dir = System.getenv("JESTER_PICTURES") ?: return
        val v = a.window.decorView
        val b = Bitmap.createBitmap(v.width, v.height, Bitmap.Config.ARGB_8888)
        v.draw(Canvas(b))
        File(dir, "$name.png").outputStream().use { b.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    @Test fun placesHaveTheirOwnSection() {
        Noticing.restart()
        Noticing.places.save("home", 28.6, 77.2)
        picture("places") { JesterTheme { Surface { Column(Modifier.padding(20.dp)) { PlacesAndNotifications() } } } }
        Noticing.forget("home")
    }

    @Test fun sayingItSetsTheAlarm() {
        val reply = TaskRunner.handleMemory("remind me in 20 minutes to check the oven")!!
        assertTrue(reply, "check the oven" in reply)
        val left = alarms.nextScheduledAlarm!!.triggerAtMs - System.currentTimeMillis()
        assertTrue("$left", left in 19 * 60_000L..20 * 60_000L)
        TaskRunner.handleMemory("cancel all my schedules")
        assertNull(alarms.nextScheduledAlarm)
    }

    @Test fun aReminderIsANotification() {
        due("remind", "call Mum")
        Scheduled.tick()
        assertEquals(listOf("Reminder"), titles)
        assertEquals(emptyList<Any>(), Scheduled.schedules.items)
    }

    @Test fun lockedPhoneWaitsForYourTap() {
        connect()
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(true)
        val id = due("task", "open the news")
        Scheduled.tick()
        pass(20)
        assertFalse(TaskRunner.isRunning)
        assertEquals(listOf("Scheduled: open the news"), titles)
        assertNotNull(Scheduled.startTapped("other"))
        Scheduled.restart()                                 // the phone closed Jester: it still waits for the tap
        Scheduled.tick()
        assertEquals(listOf("Scheduled: open the news"), titles)
        app.sendBroadcast(Intent(app, ScheduleReceiver::class.java).setAction(Scheduled.ACTION_SKIP).putExtra(Scheduled.EXTRA_START, id))
        pass(1)
        assertEquals(emptyList<String>(), titles)
        assertEquals(emptyList<Any>(), Scheduled.schedules.items)
    }

    @Test fun countsDownAndCanBeSkipped() {
        connect()
        val before = TaskRunner.lastResult.value
        due("task", "open the news")
        Scheduled.tick()
        assertEquals("Starting in 10 s: open the news", TaskRunner.hud.value.str("text"))
        assertEquals(listOf<Any?>("start", "skip"), TaskRunner.hud.value.list("buttons"))
        pass(3)
        assertEquals("Starting in 7 s: open the news", TaskRunner.hud.value.str("text"))
        Scheduled.skip()
        pass(20)
        assertEquals("hidden", TaskRunner.hud.value.str("state"))
        assertEquals(before, TaskRunner.lastResult.value)
        assertEquals(emptyList<Any>(), Scheduled.schedules.items)
    }

    @Test fun aRunThatWasCutOffIsToldNotRepeated() {
        connect()
        due("task", "find the cheapest flight to Pune")
        Scheduled.tick()
        Scheduled.restart()
        Scheduled.tick()
        pass(15)
        assertEquals(listOf("Cut off when Jester closed"), titles)
        assertFalse(TaskRunner.isRunning)
        assertEquals(emptyList<Any>(), Scheduled.schedules.items)
    }

    @Test fun theTapStartsIt() {
        connect()
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(true)
        due("task", "find the cheapest flight to Pune")
        Scheduled.tick()
        val tap = shadowOf(notes.allNotifications.single().contentIntent).savedIntent
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(false)
        val a = Robolectric.buildActivity(MainActivity::class.java, tap).setup()
        finishes()
        assertNull(a.get().intent.getStringExtra(Scheduled.EXTRA_START))
    }

    @Test fun startsByItselfAndTellsHowItWent() {
        connect()
        FakeModel(mapOf("action" to "done", "summary" to "IndiGo, 3400 rupees", "success" to true)).use {
            due("task", "find the cheapest flight to Pune")
            Scheduled.tick()
            pass(11)
            finishes("Done, as scheduled")
            assertEquals("IndiGo, 3400 rupees", notes.allNotifications.last().extras.getCharSequence("android.text").toString())
        }
    }

    /** Without a model on this phone the task starts, fails, and says so. */
    private fun finishes(how: String = "A scheduled task didn't finish") {
        pass(1)
        val until = System.currentTimeMillis() + 20_000
        while (titles.none { "scheduled" in it } && System.currentTimeMillis() < until) { Thread.sleep(20); ShadowSystemClock.advanceBy(Duration.ofMillis(20)); pass(0) }  // a window that waits for its next frame holds up the rest
        assertTrue("$titles ${TaskRunner.hud.value}", how in titles)
    }
}
