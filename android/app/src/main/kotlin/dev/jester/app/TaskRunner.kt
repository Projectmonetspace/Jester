package dev.jester.app

import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.VibrationEffect
import android.os.Vibrator
import dev.jester.agent.Agent
import dev.jester.agent.AgentConfig
import dev.jester.agent.FakeProvider
import dev.jester.agent.Json
import dev.jester.agent.AgentControl
import dev.jester.agent.Interaction
import dev.jester.agent.Point
import dev.jester.agent.Router
import dev.jester.agent.SimDevice
import dev.jester.agent.TaskResult
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.io.File
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException

/** What the overlay is asking the user right now, if anything. */
sealed class Pending {
    data class Approve(val prompt: String, val category: String, val deadline: Long) : Pending()
    data class Handoff(val prompt: String) : Pending()
    data class Point(val point: dev.jester.agent.Point, val label: String, val shape: String) : Pending()
    data class Question(val question: String) : Pending()
}

/** Runs one task at a time on a background thread and bridges the agent to the overlay and notification. */
object TaskRunner {
    private val _hud = MutableStateFlow<Map<String, Any?>>(mapOf("state" to "hidden"))
    val hud: StateFlow<Map<String, Any?>> = _hud
    private val _pending = MutableStateFlow<Pending?>(null)
    val pending: StateFlow<Pending?> = _pending
    private val _last = MutableStateFlow<TaskResult?>(null)
    val lastResult: StateFlow<TaskResult?> = _last

    @Volatile private var control: AgentControl? = null
    @Volatile private var thread: Thread? = null
    @Volatile private var answer: CompletableFuture<Any?>? = null
    @Volatile var lastTask: Pair<String, String>? = null; private set

    val isRunning: Boolean get() = thread?.isAlive == true

    /**
     * Start a task. mode is "act" (do it) or "point" (show me). demo = true runs on the built-in pretend phone
     * instead of the real screen, so people can see how it works without giving it a real app.
     */
    fun start(context: Context, task: String, mode: String, demo: Boolean = false): String? {
        if (isRunning) return "A task is already running"
        val app = JesterApp.instance
        val service = JesterService.instance
        if (!demo && service == null) return "Turn on Jester in Accessibility settings first"
        var cfg = try { app.prefs.agentConfig(app.keys) } catch (e: Exception) { return "Settings problem: ${e.message}" }
        var router = Router(cfg)
        if (demo && router.firstAvailable("planner") == null) {
            // No key yet: the demo replays a scripted model so the approval flow can still be seen.
            router.close()
            cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
            var i = 0
            router = Router(cfg, providers = mapOf("fake" to FakeProvider("fake", responder = { Thread.sleep(700); DEMO_SCRIPT[minOf(i++, DEMO_SCRIPT.lastIndex)] })))
        }
        val ctl = AgentControl()
        control = ctl
        lastTask = task to mode
        app.prefs.remember(task)
        val device = if (demo) SimDevice("android") else service!!
        val logDir = if (app.prefs.keepLogs) File(app.filesDir, "logs") else null
        val agent = Agent(cfg, device, OverlayInteraction(context.applicationContext), router, control = ctl,
            settleS = if (demo) 0.2 else 0.4, logDir = logDir)
        service?.overlay?.taskStarted(ctl)
        notify(context, task)
        thread = Thread({
            val res = try { agent.run(task, mode) } finally {
                agent.router.close()
                _pending.value = null
                service?.overlay?.taskEnded()
                cancelNotification(context)
            }
            _last.value = res
        }, "jester-task").apply { isDaemon = true; start() }
        return null
    }

    fun stop(reason: String = "Stopped by you") {
        control?.stop()
        answer?.complete(null)
    }

    fun resume() { answer?.complete(true); control?.resume() }

    /** A new instruction while a task runs: it reaches the model on its next turn. */
    fun steer(note: String) { control?.steer(note); control?.resume() }

    /** The user's reply to whatever [pending] shows. */
    fun reply(value: Any?) { answer?.complete(value) }

    internal fun publish(state: Map<String, Any?>) { _hud.value = state }

    private fun <T> ask(p: Pending, timeoutMs: Long? = null, ctl: AgentControl, onTimeout: T): T {
        val f = CompletableFuture<Any?>()
        answer = f
        _pending.value = p
        try {
            val deadline = timeoutMs?.let { System.currentTimeMillis() + it }
            while (true) {
                if (ctl.stopped) return onTimeout
                try {
                    @Suppress("UNCHECKED_CAST")
                    return (f.get(100, TimeUnit.MILLISECONDS) ?: onTimeout) as T
                } catch (e: TimeoutException) {
                    if (deadline != null && System.currentTimeMillis() > deadline) return onTimeout
                }
            }
        } finally {
            _pending.value = null
            answer = null
        }
    }

    private class OverlayInteraction(val context: Context) : Interaction {
        override fun hud(state: Map<String, Any?>) = publish(state)

        override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean {
            buzz(context)
            val ms = (maxOf(timeoutS, 15.0) * 1000).toLong() // a phone needs longer than a desktop key press
            return ask(Pending.Approve(prompt, category, System.currentTimeMillis() + ms), ms, control, false)
        }

        override fun handoff(prompt: String, control: AgentControl): Boolean {
            buzz(context)
            return ask(Pending.Handoff(prompt), null, control, false)
        }

        override fun ask(question: String, control: AgentControl): String? {
            buzz(context)
            context.startActivity(Intent(context, CommandActivity::class.java).putExtra(CommandActivity.EXTRA_QUESTION, question)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return ask<Any?>(Pending.Question(question), null, control, null) as? String
        }

        override fun point(point: Point, label: String, shape: String, control: AgentControl): Boolean =
            ask(Pending.Point(point, label, shape), null, control, false)
    }

    private fun buzz(context: Context) {
        try { context.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createPredefined(VibrationEffect.EFFECT_DOUBLE_CLICK)) } catch (_: Exception) {}
    }

    // ------------------------------------------------------------------ notification with Stop

    private const val NOTIFICATION_ID = 7

    private val DEMO_SCRIPT = listOf(
        mapOf("action" to "tap", "target" to mapOf("element" to 1), "reason" to "Opening Mail"),
        mapOf("action" to "tap", "target" to mapOf("element" to 1), "reason" to "New message"),
        mapOf("actions" to listOf(
            mapOf("action" to "type", "target" to mapOf("element" to 1), "text" to "sam@example.com", "reason" to "To: Sam"),
            mapOf("action" to "type", "target" to mapOf("element" to 3), "text" to "Running late, there in 15!", "reason" to "Writing the message"))),
        mapOf("action" to "tap", "target" to mapOf("element" to 4), "reason" to "Sending"),
        mapOf("action" to "done", "summary" to "Sent to Sam", "success" to true),
    ).map { Json.write(it) }

    private fun notify(context: Context, task: String) {
        val stop = PendingIntent.getBroadcast(context, 0, Intent(context, StopReceiver::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val open = PendingIntent.getActivity(context, 1, Intent(context, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(context, JesterApp.CHANNEL_TASK)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Jester is working")
            .setContentText(task.take(80))
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Stop", stop).build())
            .build()
        try { context.getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, n) } catch (_: SecurityException) {}
    }

    private fun cancelNotification(context: Context) = context.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION_ID)
}

class StopReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = TaskRunner.stop("Stopped from the notification")
}
