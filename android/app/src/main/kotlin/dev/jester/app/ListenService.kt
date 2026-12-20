package dev.jester.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import androidx.core.content.ContextCompat
import dev.jester.agent.CloudSpeech
import dev.jester.agent.HandsFreeRules
import dev.jester.agent.Redact
import dev.jester.agent.Segmenter
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/**
 * Hands-free: the microphone stays open (a foreground service with the "microphone" type, so Android lets it
 * listen while you use other apps) and every sentence you say becomes a task, a correction or "stop".
 *
 * A loudness detector on the phone cuts the audio into sentences at a short pause; only those are sent to be
 * turned into text, so silence costs nothing and never leaves the phone. Which sentences count follows the
 * desktop: while the pill waits for your next task, or Jester asked you something, just say it; otherwise start
 * with "Jester, …". A short "stop" always works. Approvals stay tap-only: a voice from a video can't approve.
 */
class ListenService : Service() {
    private val main = Handler(Looper.getMainLooper())
    @Volatile private var running = false
    private var worker: Thread? = null
    private val stt = Executors.newSingleThreadExecutor()
    private lateinit var speech: CloudSpeech
    private lateinit var rules: HandsFreeRules
    @Volatile private var warmedAt = 0L
    @Volatile private var holding = false   // a task is waiting for you to finish speaking
    private var idleHolds = 0               // holds that weren't for Jester (a TV, people talking)
    @Volatile private var noHoldUntil = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { JesterApp.instance.prefs.handsFree = false; stopSelf(); return START_NOT_STICKY }
        if (intent?.action == ACTION_STOP_TASK) { main.post { TaskRunner.stop() }; return START_NOT_STICKY }
        if (running) return START_NOT_STICKY
        val app = JesterApp.instance
        val cfg = try { app.prefs.agentConfig(app.keys) } catch (e: Exception) { stopSelf(); return START_NOT_STICKY }
        speech = CloudSpeech(cfg)
        if (speech.engine == null || ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            stopSelf(); return START_NOT_STICKY
        }
        rules = HandsFreeRules(app.prefs.wakeWord, FOLLOW_S, engaged = { TaskRunner.engaged }, busy = { TaskRunner.isRunning })
        try {
            startForeground(NOTIFICATION_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } catch (e: Exception) { // Android refuses a microphone service started from the background
            Log.w(TAG, "can't listen: ${e.javaClass.simpleName}")
            stopSelf(); return START_NOT_STICKY
        }
        running = true
        instance = this
        _active.value = true
        worker = thread(name = "jester-listen") { listen() }
        return START_NOT_STICKY  // Android can't give a restarted background service the microphone
    }

    override fun onDestroy() {
        running = false
        instance = null
        _active.value = false
        worker?.join(500)
        stt.shutdownNow()
        main.post { TaskRunner.onListeningStopped() }
        super.onDestroy()
    }

    // ------------------------------------------------------------------ microphone → sentences

    @SuppressLint("MissingPermission") // checked in onStartCommand
    private fun listen() {
        val rate = 16000
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, maxOf(min * 4, rate))
        } catch (e: Exception) { main.post { stopSelf() }; return }
        val seg = Segmenter(pauseS = PAUSE_S)
        val buf = ByteArray(960) // 30 ms
        var was = false
        try {
            rec.startRecording()
            while (running) {
                val n = rec.read(buf, 0, buf.size)
                if (n <= 0) { Thread.sleep(20); continue }
                if (muted) {
                    if (was) { seg.reset(); was = false; main.post { TaskRunner.onSpeech(false) } }
                    continue
                }
                val sentence = seg.feed(buf, n)
                val speaking = seg.speaking
                if (speaking != was) {
                    was = speaking
                    if (speaking) warm()
                    if (speaking && TaskRunner.isRunning && !holding && System.currentTimeMillis() >= noHoldUntil) {
                        holding = true
                        TaskRunner.hold(true)   // you may be saying "stop": no taps until we know
                    }
                    val free = rules.listeningFreely()
                    main.post { TaskRunner.onSpeech(speaking, free) }
                    if (!speaking && sentence == null) { // a cough, a click or a hum
                        release(false)
                        main.post { TaskRunner.onHeard("ignored", "") }
                    }
                }
                if (sentence != null) stt.execute { transcribe(sentence) }
            }
        } finally {
            runCatching { rec.stop() }
            rec.release()
        }
    }

    private fun warm() {
        val now = System.currentTimeMillis()
        if (now - warmedAt < 20_000) return
        warmedAt = now
        stt.execute { speech.warm() }
    }

    private fun transcribe(pcm: ByteArray) {
        val text = try { speech.transcribe(pcm) } catch (e: Exception) {
            release(false)
            val msg = Redact.apply("Couldn't transcribe: ${e.message}").take(120)
            main.post { TaskRunner.onHeard("error", msg) }
            return
        }
        if (!running) return
        val heard = rules.hear(text, pcm.size / 2.0 / 16000)
        if (heard.kind == "stop") { holding = false; idleHolds = 0 } // stay held: the stop is on its way
        else release(heard.kind == "command" || heard.kind == "wake")
        main.post {
            TaskRunner.onHeard(heard.kind, heard.text)
            if (heard.kind == "sleep") { JesterApp.instance.prefs.handsFree = false; stopSelf() }
        }
    }

    /**
     * The sentence is over: let the task go on. Speech that wasn't for Jester three times running (a TV, people in
     * the room) means no more holding for half a minute, so a task isn't slowed down.
     */
    private fun release(forJester: Boolean) {
        if (!holding) return
        holding = false
        TaskRunner.hold(false)
        if (forJester) { idleHolds = 0; return }
        if (++idleHolds >= 3) { idleHolds = 0; noHoldUntil = System.currentTimeMillis() + 30_000 }
    }

    /** No wake word needed for the next few seconds (after Jester answers, or you spoke to it). */
    fun openWindow(seconds: Double = FOLLOW_S) { if (::rules.isInitialized) rules.openWindow(seconds) }
    fun closeWindow() { if (::rules.isInitialized) rules.closeWindow() }

    // ------------------------------------------------------------------ notification

    private fun notification(): Notification {
        val stop = PendingIntent.getService(this, 2, Intent(this, ListenService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val stopTask = PendingIntent.getService(this, 4, Intent(this, ListenService::class.java).setAction(ACTION_STOP_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val open = PendingIntent.getActivity(this, 3, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val word = JesterApp.instance.prefs.wakeWord.trim()
        return Notification.Builder(this, JesterApp.CHANNEL_LISTEN)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Jester is listening")
            .setContentText(if (word.isEmpty()) "Just say what you want" else "Say “${word.replaceFirstChar { it.uppercase() }}, …” and what you want")
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Stop task", stopTask).build())
            .addAction(Notification.Action.Builder(null, "Stop listening", stop).build())
            .build()
    }

    companion object {
        private const val TAG = "JesterListen"
        private const val NOTIFICATION_ID = 8
        private const val ACTION_STOP = "dev.jester.app.STOP_LISTENING"
        private const val ACTION_STOP_TASK = "dev.jester.app.STOP_TASK"
        const val FOLLOW_S = 20.0
        const val PAUSE_S = 0.7

        @Volatile var instance: ListenService? = null; private set
        private val _active = MutableStateFlow(false)
        val active: StateFlow<Boolean> = _active

        /** Push-to-talk in the command sheet has the microphone. */
        @Volatile var muted = false

        /** Why hands-free can't start right now, or null if it can. */
        fun blocker(context: Context): String? {
            val app = JesterApp.instance
            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
                return "Hands-free needs the microphone permission"
            val cfg = try { app.prefs.agentConfig(app.keys) } catch (e: Exception) { return "Settings problem: ${e.message}" }
            if (CloudSpeech(cfg).engine == null) return "Hands-free needs an OpenRouter, Gemini or Groq key (Settings)"
            return null
        }

        /** Start listening. Call it while Jester is on screen: Android only lets a visible app open the microphone. */
        fun start(context: Context): String? {
            blocker(context)?.let { return it }
            return try { ContextCompat.startForegroundService(context, Intent(context, ListenService::class.java)); null }
            catch (e: Exception) { "Open Jester to start listening" }
        }

        fun stop(context: Context) { context.stopService(Intent(context, ListenService::class.java)) }

        fun cancelNotification(context: Context) = context.getSystemService(NotificationManager::class.java).cancel(NOTIFICATION_ID)
    }
}
