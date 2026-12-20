package dev.jester.app

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import dev.jester.agent.Picks
import dev.jester.agent.Reasoning
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

class JesterApp : Application() {
    lateinit var keys: Keys; private set
    lateinit var prefs: Prefs; private set

    override fun onCreate() {
        super.onCreate()
        instance = this
        keys = Keys(this)
        prefs = Prefs(this)
        // Android only says "This service is malfunctioning" after a crash: keep what happened for the home screen.
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching {
                val frames = e.stackTrace.take(8).joinToString("\n") { "  at ${it.className.substringAfterLast('.')}.${it.methodName}:${it.lineNumber}" }
                val cause = e.cause?.let { "\ncaused by ${it.javaClass.simpleName}: ${it.message}" } ?: ""
                prefs.lastCrash = dev.jester.agent.Redact.apply("${java.util.Date()} on ${t.name}\n${e.javaClass.simpleName}: ${e.message}$cause\n$frames").take(1500)
            }
            previous?.uncaughtException(t, e)
        }
        // Which OpenRouter models can turn reasoning off: read once per run, on the first model call.
        Reasoning.loader = { Picks.fetchModels(OkHttpClient.Builder().callTimeout(8, TimeUnit.SECONDS).build()) }
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL_TASK, "Running task", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while Jester is working, with a Stop button."
                setShowBadge(false)
            })
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL_LISTEN, "Hands-free listening", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while Jester listens for you, with a Stop listening button."
                setShowBadge(false)
            })
    }

    companion object {
        const val CHANNEL_TASK = "task"
        const val CHANNEL_LISTEN = "listen"
        lateinit var instance: JesterApp; private set
    }
}
