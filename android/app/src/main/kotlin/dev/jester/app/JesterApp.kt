package dev.jester.app

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager

class JesterApp : Application() {
    lateinit var keys: Keys; private set
    lateinit var prefs: Prefs; private set

    override fun onCreate() {
        super.onCreate()
        instance = this
        keys = Keys(this)
        prefs = Prefs(this)
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL_TASK, "Running task", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while Jester is working, with a Stop button."
                setShowBadge(false)
            })
    }

    companion object {
        const val CHANNEL_TASK = "task"
        lateinit var instance: JesterApp; private set
    }
}
