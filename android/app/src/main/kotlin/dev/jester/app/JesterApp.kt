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
