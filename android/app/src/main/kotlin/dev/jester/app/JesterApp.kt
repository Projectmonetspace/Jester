package dev.jester.app

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.net.ConnectivityManager
import android.net.Network
import dev.jester.agent.AgentConfig
import dev.jester.agent.Budget
import dev.jester.agent.Ledger
import dev.jester.agent.Picks
import dev.jester.agent.Reasoning
import dev.jester.agent.TaskStore
import okhttp3.OkHttpClient
import java.io.File
import java.util.concurrent.TimeUnit

class JesterApp : Application() {
    lateinit var keys: Keys; private set
    lateinit var prefs: Prefs; private set

    /** What Jester spent per day, shared by tasks and cloud speech so the daily limit covers both. */
    val ledger by lazy { Ledger(File(filesDir, "spend.json")) }

    /** The running task on disk: one that was cut off (a crash, a killed app) is offered back, never re-run by itself. */
    val tasks by lazy { TaskStore(File(filesDir, "tasks.json")).also { it.recover() } }

    /** Jester's own wake word detector: not in the app, but a download you can choose (Settings → Hands-free). */
    val wakeFiles by lazy { dev.jester.agent.WakeFiles(File(noBackupFilesDir, "wake"), android.os.Build.SUPPORTED_ABIS.toList(),
        OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).build()) }

    /** Models that run on this phone: not in the app, but downloads you can choose (Settings → Models → On this phone). */
    val phoneModels by lazy { dev.jester.agent.PhoneModels(File(noBackupFilesDir, "models"), android.os.Build.SUPPORTED_ABIS.toList(),
        OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).build()) }
    private val phoneModel = lazy { dev.jester.agent.PhoneProvider(phoneModels, trouble = { m, loaded -> PhoneHealth.trouble(this, m, loaded) }) }
    val phoneProvider by phoneModel

    @Deprecated("Deprecated in Java")
    override fun onTrimMemory(level: Int) {
        super.onTrimMemory(level)
        // Closing it takes a moment, and it may be in use: never on the main thread.
        if (phoneModel.isInitialized()) kotlin.concurrent.thread(name = "jester-model-release") { phoneProvider.release() }
    }

    /** The spending limits for cloud speech: only the daily one applies. */
    fun speechBudget(cfg: AgentConfig) = Budget(cfg.limits, ledger, taskLimited = false)

    override fun onCreate() {
        super.onCreate()
        instance = this
        keys = Keys(this)
        dev.jester.agent.Vault.use(keys.dataKey())       // before anything reads or writes what Jester keeps
        prefs = Prefs(this)
        prefs.settleHandsFree()
        prefs.useTimes()
        if (prefs.num("log.conversation_days") > 0) kotlin.concurrent.thread(name = "jester-history") { Asked.expire() }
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
        // Which OpenRouter models can turn reasoning off: read once per run, in the background, from the first model call on.
        Reasoning.loader = { Picks.fetchModels(OkHttpClient.Builder().callTimeout(30, TimeUnit.SECONDS).build()) }
        Reasoning.background = true
        // Another network (Wi-Fi to mobile data, a new Wi-Fi): connections kept open on the old one are dead, so none is used again.
        runCatching {
            getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
                private var on: Network? = null
                override fun onAvailable(network: Network) {
                    val was = on
                    on = network
                    if (was != null && was != network) dev.jester.agent.Net.fresh()
                }
            })
        }
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL_TASK, "Running task", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while Jester is working, with a Stop button."
                setShowBadge(false)
            })
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL_REMIND, "Reminders and schedules", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Your reminders, and scheduled tasks that wait for you or have finished."
            })
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL_LISTEN, "Hands-free listening", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Shown while Jester listens for you, with a Stop listening button."
                setShowBadge(false)
            })
        android.os.Handler(mainLooper).post { runCatching { Scheduled.tick() }; runCatching { Together.start() } }  // what fell due while Jester was closed
    }

    companion object {
        const val CHANNEL_TASK = "task"
        const val CHANNEL_LISTEN = "listen"
        const val CHANNEL_REMIND = "remind"
        lateinit var instance: JesterApp; private set
    }
}
