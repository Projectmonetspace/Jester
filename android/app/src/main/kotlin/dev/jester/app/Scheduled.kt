package dev.jester.app

import android.app.AlarmManager
import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import dev.jester.agent.Schedules
import dev.jester.agent.TaskResult
import dev.jester.agent.num
import dev.jester.agent.str
import java.io.File
import java.time.Duration
import java.time.LocalDateTime
import java.time.ZoneId

/**
 * Runs your schedules (dev.jester.agent.Schedules keeps them). Main thread only.
 *
 * - One exact alarm wakes Jester for whatever is due next, also after a restart of the phone.
 * - A reminder is a notification.
 * - A task needs the screen. With the phone unlocked it counts down on the pill (Start now / Skip); otherwise a
 *   notification waits for you to tap it. Jester never unlocks the phone.
 * - An approval in a scheduled task waits ten minutes, with a notification, as you may not be looking.
 */
object Scheduled {
    val COUNTDOWN_S get() = JesterApp.instance.prefs.num("schedules.countdown_s").toInt()
    private const val GAP_MS = 4000L                 // after another task: time to read how it went
    private const val CONNECT_MS = 8000L             // Android may need a moment to bring the service back
    private const val NOTE_TASK = 21
    private const val NOTE_REMIND = 22
    private const val NOTE_TOLD = 23
    private const val NOTE_NEEDS_YOU = 24
    private val RETRY = setOf("failed", "error")

    private class Run(val id: String, val text: String, val since: LocalDateTime) {
        val seen = SystemClock.uptimeMillis()
        var tapOnly = false                          // it asked with a notification: only your tap starts it
        var now = false                              // you tapped it: no countdown
    }

    private val app get() = JesterApp.instance
    private val main = Handler(Looper.getMainLooper())
    private val notes get() = app.getSystemService(NotificationManager::class.java)
    private var store: Schedules? = null
    val schedules: Schedules get() = store ?: Schedules(File(app.filesDir, "schedules.json")).also { store = it }

    private val waiting = mutableListOf<Run>()
    private var active: Run? = null
    private var left = 0                             // seconds of the countdown still to go; 0 = not counting
    private var first = true
    private var freeAt = 0L
    private var told = 0

    val counting: Boolean get() = left > 0

    /** "Every morning at 9 …", "remind me at 6 to …", "what is scheduled": the reply, or null if it's something to do now. */
    fun handle(text: String): String? {
        val before = schedules.items
        var reply = schedules.handle(text, Noticing::complete) ?: return null
        arm()
        if (schedules.items.size > before.size) problem()?.let { reply += " $it" }
        return reply
    }

    /** What keeps schedules from working on this phone right now, if anything. */
    fun problem(): String? = when {
        !notes.areNotificationsEnabled() -> "Allow notifications for Jester, or you won't see it."
        schedules.items.any { it.str("kind") == "task" } && JesterService.instance == null ->
            "Turn on Jester in Accessibility settings, or tasks can't run."
        !exact() -> "Allow “Alarms & reminders” for Jester, or it may be late."
        else -> Noticing.problem()
    }

    private fun exact() = Build.VERSION.SDK_INT < 31 || app.getSystemService(AlarmManager::class.java).canScheduleExactAlarms()

    /** Set the phone's alarm for whatever is due next (or none). */
    fun arm() {
        Noticing.arm()
        val am = app.getSystemService(AlarmManager::class.java)
        val pi = PendingIntent.getBroadcast(app, 5, Intent(app, ScheduleReceiver::class.java).setAction(ACTION_DUE),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val next = schedules.nextAlarm() ?: return am.cancel(pi)
        val at = next.atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()
        try {
            if (exact()) am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi) else am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        } catch (_: SecurityException) {
            am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi)
        }
    }

    /** Look what is due: called by the alarm, at start-up, when the service connects and when a task ends. */
    fun tick() {
        if (first) { first = false; recover() }
        Noticing.again()
        take(schedules.due())
    }

    /** These run now: reminders at once, tasks when the screen is free. */
    fun take(due: List<Schedules.Due>) {
        if (first) { first = false; recover(except = due.map { it.item.str("id") }.toSet()) }
        val missed = mutableListOf<String>()
        for (d in due) {
            val text = d.item.str("text")
            when {
                d.missed -> missed += text
                d.item.str("kind") == "remind" -> remind(d)
                waiting.none { it.id == d.item.str("id") } && active?.id != d.item.str("id") ->
                    waiting += Run(d.item.str("id"), text, LocalDateTime.now())
            }
        }
        if (missed.isNotEmpty()) tell("Missed while the phone was off", missed.joinToString("; "))
        arm()
        screen()
    }

    /** As after a restart of the app. For the tests. */
    internal fun restart() {
        main.removeCallbacks(step)
        store = null; waiting.clear(); active = null; left = 0; first = true; freeAt = 0
    }

    /** After Jester was closed: a task whose notification is still there still waits for your tap; one that was
     *  running is told, not repeated. */
    private fun recover(except: Set<String> = emptySet()) {
        val asked = runCatching { notes.activeNotifications.filter { it.id == NOTE_TASK }.mapNotNull { it.tag } }.getOrDefault(emptyList()).toSet()
        for (i in schedules.items) if (i.str("id") in asked && i["running"] != null)
            waiting += Run(i.str("id"), i.str("text"), LocalDateTime.parse(i.str("running"))).also { it.tapOnly = true }
        val offered = app.tasks.interrupted()?.str("text")
        val lost = schedules.cutOff(except = waiting.map { it.id }.toSet() + except).filter { it != offered }
        if (lost.isNotEmpty()) tell("Cut off when Jester closed", lost.joinToString("; ") + ". I haven't run it again.")
    }

    // ------------------------------------------------------------------ reminders

    private fun remind(d: Schedules.Due) {
        val text = d.item.str("text") + if (d.late > Duration.ofMinutes(2)) " (this was due ${ago(d.late)} ago)" else ""
        post(d.item.str("id"), NOTE_REMIND, builder("Reminder", text, JesterApp.CHANNEL_REMIND).setCategory(Notification.CATEGORY_REMINDER))
        TaskRunner.say("Reminder: $text")
        if (!notes.areNotificationsEnabled()) TaskRunner.tellOnPill("Reminder: $text")
    }

    private fun ago(late: Duration): String {
        val m = late.toMinutes()
        val h = (m + 30) / 60
        return if (m < 60) "$m minutes" else "$h hour${if (h == 1L) "" else "s"}"
    }

    // ------------------------------------------------------------------ tasks

    private val step = Runnable { screen() }
    private fun again(ms: Long) { main.removeCallbacks(step); main.postDelayed(step, ms) }

    private fun open(): Boolean = app.getSystemService(PowerManager::class.java).isInteractive &&
        !app.getSystemService(KeyguardManager::class.java).isKeyguardLocked

    /** Start the first waiting task once the screen is free and the countdown is over. */
    private fun screen() {
        val limit = Duration.ofHours(Schedules.rules().num("catch_up_hours")!!.toLong())
        waiting.filter { Duration.between(it.since, LocalDateTime.now()) > limit }.forEach {
            waiting -= it
            ended(it, null, "you didn't start it in time", false)
        }
        if (TaskRunner.isRunning) { left = 0; return }   // it ends with taskEnded()
        val run = waiting.firstOrNull { !it.tapOnly }
        if (run == null) { if (left > 0) { left = 0; TaskRunner.uncard() }; return }
        val gap = freeAt - SystemClock.uptimeMillis()
        if (gap > 0 && !run.now) return again(gap)
        if (JesterService.instance == null && open() && SystemClock.uptimeMillis() - run.seen < CONNECT_MS) return again(1000)
        if (JesterService.instance == null || !open()) {
            left = 0
            run.tapOnly = true; run.now = false
            ask(run)
            return screen()
        }
        if (run.now) return launch(run)
        if (left == 0) {
            left = COUNTDOWN_S + 1
            TaskRunner.say("In a moment I'll start: ${run.text}")
        }
        left--
        if (left == 0) return launch(run)
        TaskRunner.card("Starting in $left s: ${run.text}".take(200), "", listOf("start", "skip"))
        again(1000)
    }

    /** The phone is locked, or Jester can't see the screen: wait for a tap. */
    private fun ask(run: Run) {
        val why = if (JesterService.instance == null) "Jester is off in Accessibility. Turn it on, then tap to start." else "Tap to start."
        val b = builder("Scheduled: ${run.text}", why, JesterApp.CHANNEL_REMIND)
            .setContentIntent(PendingIntent.getActivity(app, run.id.hashCode(), Intent(app, MainActivity::class.java).putExtra(EXTRA_START, run.id)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            .setDeleteIntent(skipIntent(run.id))
            .addAction(Notification.Action.Builder(null, "Skip", skipIntent(run.id)).build())
        post(run.id, NOTE_TASK, b)
        TaskRunner.say("It's time for: ${run.text}")
    }

    private fun skipIntent(id: String) = PendingIntent.getBroadcast(app, id.hashCode(),
        Intent(app, ScheduleReceiver::class.java).setAction(ACTION_SKIP).putExtra(EXTRA_START, id), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    /** You tapped the notification. Null, or what is wrong. Only a task that is waiting can be started this way. */
    fun startTapped(id: String): String? {
        if (first) tick()
        val run = waiting.firstOrNull { it.id == id } ?: return "That scheduled task isn't waiting any more"
        if (JesterService.instance == null) { ask(run); return "Turn on Jester in Accessibility settings first" }
        run.tapOnly = false; run.now = true
        waiting -= run; waiting.add(0, run)
        notes.cancel(run.id, NOTE_TASK)
        if (TaskRunner.isRunning) return "It starts after the task that is running"
        again(600)                                       // Jester's own screen is moving out of the way
        return null
    }

    /** The countdown's Start now. */
    fun startNow() { if (left > 0) waiting.firstOrNull { !it.tapOnly }?.let { it.now = true; screen() } }

    /** The countdown's Skip (or "stop"), or the notification's. */
    fun skip(id: String? = null) {
        if (first) tick()
        val run = if (id == null) (if (left > 0) waiting.firstOrNull { !it.tapOnly } else null) else waiting.firstOrNull { it.id == id }
        if (id != null) notes.cancel(id, NOTE_TASK)
        if (run == null) return
        val shown = left > 0 && run === waiting.firstOrNull { !it.tapOnly }
        waiting -= run
        if (shown) { left = 0; main.removeCallbacks(step); TaskRunner.uncard() }
        ended(run, null, "skipped", false)
        screen()
    }

    private fun launch(run: Run) {
        left = 0
        waiting -= run
        active = run
        notes.cancel(run.id, NOTE_TASK)
        val err = TaskRunner.startScheduled(app, run.text) { res, approved ->
            active = null
            notes.cancel(NOTE_NEEDS_YOU)
            if (res == null || res.status == "stopped") ended(run, null, "stopped", false)
            else ended(run, res.success, res.summary, res.status in RETRY && !approved)
        } ?: return
        active = null
        ended(run, false, err, false)
    }

    /** Any task ended: the next scheduled one may have its turn. */
    fun taskEnded() {
        freeAt = SystemClock.uptimeMillis() + GAP_MS
        tick()
    }

    private fun ended(run: Run, ok: Boolean?, note: String, again: Boolean) {
        val next = schedules.finished(run.id, ok, note, again)
        when {
            ok == true -> tell("Done, as scheduled", note.ifEmpty { run.text })
            ok == false -> tell("A scheduled task didn't finish", "${run.text}: $note $next".trim())
            note !in setOf("stopped", "skipped") -> { notes.cancel(run.id, NOTE_TASK); tell("A scheduled task was left out", "${run.text}: $note.") }
        }
        arm()
    }

    // ------------------------------------------------------------------ notifications

    /** A scheduled task asks for an approval or an answer, and you may not be looking. */
    fun needsYou(prompt: String) = post(null, NOTE_NEEDS_YOU, builder("Jester needs you", prompt, JesterApp.CHANNEL_REMIND))
    fun needsNobody() = notes.cancel(NOTE_NEEDS_YOU)

    private fun tell(title: String, text: String) = post("told${told++ % 5}", NOTE_TOLD, builder(title, text, JesterApp.CHANNEL_REMIND))

    internal fun builder(title: String, text: String, channel: String): Notification.Builder = Notification.Builder(app, channel)
        .setSmallIcon(R.drawable.ic_notification).setContentTitle(title.take(120)).setContentText(text.take(300))
        .setStyle(Notification.BigTextStyle().bigText(text.take(600))).setAutoCancel(true)
        .setContentIntent(PendingIntent.getActivity(app, 1, Intent(app, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))

    internal fun post(tag: String?, id: Int, b: Notification.Builder) { try { notes.notify(tag, id, b.build()) } catch (_: SecurityException) {} }

    const val ACTION_DUE = "dev.jester.app.SCHEDULE_DUE"
    const val ACTION_SKIP = "dev.jester.app.SCHEDULE_SKIP"
    const val EXTRA_START = "start_scheduled"
}

/** The alarm, Skip on a notification, and everything that clears or shifts alarms: a restart, an update, a new clock or time zone. */
class ScheduleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Scheduled.ACTION_SKIP) Scheduled.skip(intent.getStringExtra(Scheduled.EXTRA_START) ?: return) else {
            Scheduled.tick()
            if (intent.action == Intent.ACTION_BOOT_COMPLETED) Noticing.restarted()
        }
    }
}
