package dev.jester.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.app.ActivityManager
import android.os.PowerManager
import android.os.BatteryManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioRecordingConfiguration
import android.media.MediaRecorder
import android.media.AudioTrack
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat
import dev.jester.agent.AgentConfig
import dev.jester.agent.CloudSpeech
import dev.jester.agent.Conductor
import dev.jester.agent.Ears
import dev.jester.agent.Clauses
import dev.jester.agent.EarlyListener
import dev.jester.agent.HandsFreeRules
import dev.jester.agent.HearsWhere
import dev.jester.agent.HearsWhere.Where
import dev.jester.agent.KeyCheck
import dev.jester.agent.Memory
import dev.jester.agent.PrivateGate
import dev.jester.agent.PrivateListener
import dev.jester.agent.Redact
import dev.jester.agent.Segmenter
import dev.jester.agent.Speech
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import kotlin.concurrent.thread

/**
 * Hands-free: the microphone stays open (a foreground service with the "microphone" type, so Android lets it
 * listen while you use other apps) and every sentence you say becomes a task, a correction or "stop".
 *
 * Who turns speech into text: the phone's own recogniser (on the phone where it has your language, otherwise maybe over
 * the internet); or Jester's own detector, an optional download, which hears "Jester" and "stop" on the phone, and your
 * OpenRouter, Gemini or Groq key for what follows; or that key alone, for every sentence, only after you said yes to it.
 * It never switches to one that sends more by itself. [hearsWhere] says which it is, everywhere it matters. Which sentences count follows the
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
    @Volatile private var reopen = false     // open the microphone afresh (after a task, or when it went quiet)
    @Volatile private var silenced = false   // Android is giving us silence (another app has the microphone)
    private var audio: AudioManager? = null
    @Volatile private var phone = false   // Android's own recogniser instead of our detector + cloud model
    private val ears = PhoneEars()
    @Volatile private var hears: PrivateListener? = null   // Jester's own detector, when you chose it
    private var recordingCallback: AudioManager.AudioRecordingCallback? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { JesterApp.instance.prefs.handsFree = false; stopSelf(); return START_NOT_STICKY }
        if (intent?.action == ACTION_STOP_TASK) { main.post { TaskRunner.stop() }; return START_NOT_STICKY }
        if (running) return START_NOT_STICKY
        val app = JesterApp.instance
        val cfg = try { app.prefs.agentConfig(app.keys) } catch (e: Exception) { stopSelf(); return START_NOT_STICKY }
        speech = makeSpeech(cfg)
        val how = hearsWhere(this)
        phone = how.where == Where.UNTRIED || how.where == Where.ONLINE
        val own = how.where == Where.JESTER
        if (how.where == Where.NOBODY ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            stopSelf(); return START_NOT_STICKY
        }
        audio = getSystemService(AudioManager::class.java)
        // While a video or music plays, the waiting pill doesn't take any sentence: the wake word is needed,
        // so lyrics or a video's voice can't become a task.
        rules = HandsFreeRules(app.prefs.wakeWord.ifEmpty { if (phone) "" else "jester" }, FOLLOW_S, engaged = { TaskRunner.engaged && audio?.isMusicActive != true },
            busy = { TaskRunner.isRunning }, spellings = app.prefs.list("voice.wake_spellings"), stops = app.prefs.list("voice.stop_words"),
            clear = { text -> phone && audio?.isMusicActive != true &&
                Clauses.first(text, JesterService.instance?.apps().orEmpty().map { it.second }) != null })
        try {
            startForeground(NOTIFICATION_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        } catch (e: Exception) { // Android refuses a microphone service started from the background
            Log.w(TAG, "can't listen: ${e.javaClass.simpleName}")
            stopSelf(); return START_NOT_STICKY
        }
        running = true
        instance = this
        _where.value = how
        _active.value = true
        if (phone) ears.open() else worker = thread(name = "jester-listen") { if (!own || openOwn()) listenForever() }
        event("Listening started (${if (phone) "phone speech recognition" else if (own) "on this phone, then ${speech.engine}" else "cloud: ${speech.engine}"}, build ${BuildConfig.GIT_SHA})")
        return START_NOT_STICKY  // Android can't give a restarted background service the microphone
    }

    override fun onDestroy() {
        running = false
        instance = null
        _active.value = false
        _where.value = null
        recordingCallback?.let { audio?.unregisterAudioRecordingCallback(it) }
        ears.close()
        event("Listening stopped")
        worker?.join(500)
        if (::speech.isInitialized) speech.stopWarmup()
        stt.shutdownNow()
        hears?.let { p -> thread(name = "jester-ears-close") { p.close() } }   // waits for the sentence it is hearing
        hears = null
        main.post { TaskRunner.onListeningStopped() }
        super.onDestroy()
    }

    // ------------------------------------------------------------------ microphone → sentences

    /** Start Jester's own detector (its files are checked first). Without it nothing listens: never a fall-back to sending more. */
    private fun openOwn(): Boolean {
        try {
            hears = PrivateListener(PrivateGate(openEars(this), rules, { TaskRunner.isRunning }) { openEars(this) }, rules, speech) { lastSentence = it }
            return true
        } catch (e: Throwable) {
            Log.w(TAG, "the detector didn't start: ${e.javaClass.simpleName}")
            giveUp(if (e is dev.jester.agent.WakeUnavailable) e.message!! else "Hands-free is off: the on-device wake word can't start on this phone.")
            return false
        }
    }

    private fun giveUp(why: String) {
        event(why)
        main.post { TaskRunner.message(why); stopSelf() }
    }

    /** One sentence with Jester's own detector. [began] null: a sound too short for a sentence (a quick "stop"). */
    private fun hearPrivately(p: PrivateListener, pcm: ByteArray, began: PrivateGate.Began?) {
        if (!running) return
        val heard = try { p.hear(pcm, began, ::yours) } catch (e: Exception) { failed(e); return }
        if (!running) return
        if (heard.kind == "broken") { release(false); giveUp("Hands-free stopped: this phone can't listen for the wake word any more."); return }
        act(heard, heard.text)
    }

    /** What you said, without Jester's own voice that the microphone heard too; "" if it was only its own. */
    private fun yours(text: String): String = Speech.yours(text, Talker.saying, rules.wakeWord, JesterApp.instance.prefs.list("voice.wake_spellings"))

    /** Is Jester's name in this, and not only because it says it itself ("Say Jester, …")? */
    private fun named(text: String): Boolean {
        val name = Memory.words(rules.wakeWord).firstOrNull() ?: return false
        return name in Memory.words(text) && name !in Memory.words(Talker.saying)
    }

    /** While it can go to a service, the pill and the notification say so. */
    private fun showOpen() {
        val now = _where.value ?: return
        val open = rules.listeningFreely()
        if (now.where != Where.JESTER || now.open == open) return
        _where.value = HearsWhere(now.where, now.service, open)
        main.post { if (running) runCatching { getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification()) } }
    }

    /**
     * Keep a microphone open for as long as hands-free is on. Android can take it away without telling us (a call,
     * another app recording, a headset plugged in, or it simply feeds silence to an app that isn't on screen), so
     * the recorder is opened afresh when it fails, when it has only given digital silence for a few seconds, and
     * after every task.
     */
    private fun listenForever() {
        var backoff = 300L
        while (running) {
            val outcome = try { listenOnce() } catch (e: Exception) { "failed (${e.javaClass.simpleName})" }
            if (!running) break
            if (outcome == "paused") { // push-to-talk has the microphone: some phones give it to one recorder only
                while (running && muted) Thread.sleep(100)
                continue
            }
            event("Microphone $outcome; opening it again")
            Thread.sleep(backoff)
            backoff = if (outcome == "reopened") 300L else minOf(backoff * 2, 5000L)
        }
    }

    /** One recorder's life. Returns why it ended. */
    @SuppressLint("MissingPermission") // checked in onStartCommand
    private fun listenOnce(): String {
        val rate = 16000
        val min = AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, rate, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(min * 4, rate))
        if (rec.state != AudioRecord.STATE_INITIALIZED) { rec.release(); return "unavailable" }
        watchSilencing(rec.audioSessionId)
        val seg = Segmenter(pauseS = PAUSE_S)
        val buf = ByteArray(960) // 30 ms
        var was = false
        var zeros = 0            // blocks in a row of pure digital silence (a real room is never exactly 0)
        var errors = 0
        val own = hears
        var began: PrivateGate.Began? = null
        reopen = false
        try {
            rec.startRecording()
            if (rec.recordingState != AudioRecord.RECORDSTATE_RECORDING) return "busy (another app has it)"
            while (running) {
                if (reopen) return "reopened"
                val n = rec.read(buf, 0, buf.size)
                if (n <= 0) {
                    if (++errors >= 10) return "stopped answering (error $n)"
                    Thread.sleep(20); continue
                }
                errors = 0
                if (isDigitalSilence(buf, n)) {
                    if (++zeros == SILENT_BLOCKS) setSilenced(true)
                    if (zeros >= SILENT_BLOCKS * 3) return "gave only silence"
                } else if (zeros > 0) { zeros = 0; setSilenced(false) }
                if (muted) return "paused"
                val sentence = seg.feed(buf, n)
                if (own != null) showOpen()
                val speaking = seg.speaking
                if (speaking != was) {
                    was = speaking
                    if (speaking) began = own?.begin()
                    if (speaking && (own == null || began!!.free)) warm()
                    if (speaking && TaskRunner.isRunning && !holding && System.currentTimeMillis() >= noHoldUntil) {
                        holding = true
                        TaskRunner.hold(true, if (rules.listeningFreely()) TaskRunner.HOLD_S else MAYBE_S)   // you may be saying "stop": no taps until we know
                    }
                    val free = rules.listeningFreely()
                    main.post { TaskRunner.onSpeech(speaking, free) }
                    val short = seg.short
                    if (!speaking && sentence == null && own != null && short != null && TaskRunner.isRunning) {
                        stt.execute { hearPrivately(own, short, null) }     // a quick "Stop!"? Only this phone listens to it
                    } else if (!speaking && sentence == null) { // a cough, a click or a hum
                        release(false)
                        main.post { TaskRunner.onHeard("ignored", "") }
                    }
                }
                if (speaking && own != null && Talker.speaking && own.calledOver(seg, Talker.saying)) {
                    if (holding) TaskRunner.hold(true)
                    began = own.begin(over = true)     // you talk over it: it stops, and what it said before that isn't part of your sentence
                    warm()
                    main.post { Talker.stop(); TaskRunner.onSpeech(true) }
                }
                if (speaking && own?.called(seg) == true) {
                    warm()
                    if (holding) TaskRunner.hold(true)
                    // "Listening…" at once, not only when you have finished
                    main.post { if (!named(rules.wakeWord)) return@post; Talker.stop(); TaskRunner.onSpeech(true) }
                }
                if (sentence != null && own != null) {
                    val b = began ?: own.begin()
                    stt.execute { hearPrivately(own, sentence, b) }
                } else if (sentence != null) {
                    lastSentence = sentence
                    event("Heard speech (${"%.1f".format(sentence.size / 32000.0)} s, loudness ${loudness(sentence)}%)")
                    stt.execute { transcribe(sentence) }
                }
            }
            return "closed"
        } finally {
            if (was) main.post { TaskRunner.onSpeech(false) }
            runCatching { rec.stop() }
            rec.release()
        }
    }

    private fun isDigitalSilence(b: ByteArray, n: Int): Boolean {
        for (i in 0 until n) if (b[i].toInt() != 0) return false
        return true
    }

    private fun setSilenced(on: Boolean) {
        if (silenced == on) return
        silenced = on
        _blocked.value = on
        event(if (on) "Android is giving Jester silence (another app may have the microphone)" else "Microphone back")
        main.post { runCatching { getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification()) } }
    }

    /** The phone's recogniser changed (this language isn't on the phone): say so at once in the notification and on the pill. */
    private fun goesTo(where: Where) {
        if (_where.value?.where == where) return
        _where.value = HearsWhere(where)
        if (where == Where.ONLINE) event(HearsWhere(where).short)
        runCatching { getSystemService(NotificationManager::class.java).notify(NOTIFICATION_ID, notification()) }
    }

    /** Android 10+ says when it silences our recording for another app. */
    private fun watchSilencing(session: Int) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return
        val am = audio ?: return
        recordingCallback?.let { am.unregisterAudioRecordingCallback(it) }
        val cb = object : AudioManager.AudioRecordingCallback() {
            override fun onRecordingConfigChanged(configs: MutableList<AudioRecordingConfiguration>) {
                val mine = configs.firstOrNull { it.clientAudioSessionId == session } ?: return
                setSilenced(mine.isClientSilenced)
            }
        }
        recordingCallback = cb
        am.registerAudioRecordingCallback(cb, main)
    }

    /** Open the microphone afresh (after each task: whatever happened to it meanwhile, it starts clean). */
    fun reopenMic() { reopen = true; if (phone) ears.refresh() }

    /** How loud a sentence was, 0-100 (speech close to the phone is usually 20-60). */
    private fun loudness(pcm: ByteArray): Int = (minOf(1.0, Math.sqrt(Segmenter.rms(pcm) / 6000.0)) * 100).toInt()

    /**
     * Hands-free with Android's own speech recogniser, the way Google's Voice Access listens: start it, take the
     * phrase it hears, start it again. Free, no key, on the phone where the phone can. Runs on the main thread.
     */
    private inner class PhoneEars {
        private var rec: SpeechRecognizer? = null
        private var turn: RecognitionTurn? = null
        private var onDevice = true
        private var closed = false
        private var speaking = false
        private var seen = 0L                    // when the recogniser last gave any sign of life
        private var failures = 0
        private val watch = object : Runnable {   // push-to-talk needs the recogniser: step aside while it talks
            override fun run() {
                if (closed) return
                if (muted && rec != null) { destroy(); paused = true }
                else if (!muted && paused) { paused = false; open() }
                else if (rec != null && SystemClock.elapsedRealtime() - seen > DEAF_MS) {
                    event("Phone speech recognition went quiet; starting it again")
                    release(false); restart(0)
                }
                main.postDelayed(this, 300)
            }
        }
        private var paused = false
        private val early by lazy {               // opens an app at "open Chrome and …"; `rules` is there once it listens
            if (!JesterApp.instance.prefs.on("voice.early")) null
            else EarlyListener(rules, { JesterService.instance?.apps().orEmpty().map { it.second } })
        }

        private var soFar = ""
        private var called = false               // its name was heard in this sentence
        private fun alive() { seen = SystemClock.elapsedRealtime() }
        /** Nothing new for a moment: "open Chrome" was all of it. */
        private val still = Runnable { if (!closed && soFar.isNotEmpty() && turn?.current(TaskRunner.voiceGeneration) == true)
            early?.partial(soFar)?.let(::openNow) }

        private fun openNow(found: EarlyListener.Found) {
            if (Talker.isEcho(soFar)) return
            event("early: opening ${found.app}")
            TaskRunner.beginEarly(found)
        }

        /** A new sentence, or the whole one is there: what was heard so far no longer counts. */
        private fun fresh() { main.removeCallbacks(still); soFar = ""; called = false; early?.begin() }

        fun open(): Boolean = main.post { begin() }

        private fun begin() {
            main.removeCallbacks(again)
            if (closed || !running) return
            if (watchStarted.compareAndSet(false, true)) main.post(watch)
            if (muted) { paused = true; return }
            destroy()
            val local = onDevice && Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(this@ListenService)
            if (!local && JesterApp.instance.prefs.onlyOne.isNotEmpty()) { event(ONLY_HERE); stopSelf(); return }
            val r = try {
                if (local) SpeechRecognizer.createOnDeviceSpeechRecognizer(this@ListenService)
                else SpeechRecognizer.createSpeechRecognizer(this@ListenService)
            } catch (e: Exception) { event("Phone speech recognition unavailable (${e.javaClass.simpleName})"); restart(2000); return }
            rec = r
            goesTo(if (local) Where.PHONE else Where.ONLINE)
            speaking = false
            val current = RecognitionTurn()
            turn = current
            r.setRecognitionListener(listener(local, current))
            seen = SystemClock.elapsedRealtime()
            try {
                r.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                    .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                    .putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                    .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                    .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
                    .putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, (PAUSE_S * 1000).toLong())
                    .putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, (PAUSE_S * 1000).toLong()))
            } catch (e: Exception) { event("Phone speech recognition failed to start (${e.javaClass.simpleName})"); restart(1000) }
        }

        private fun listener(local: Boolean, mine: RecognitionTurn) = object : RecognitionListener {
            private fun active() = !closed && !muted && mine === turn && mine.current(TaskRunner.voiceGeneration)

            override fun onBeginningOfSpeech() {
                if (!active()) return
                alive()
                speaking = true
                fresh()
                val free = rules.listeningFreely()
                if (TaskRunner.isRunning && !holding && System.currentTimeMillis() >= noHoldUntil) {
                    holding = true; TaskRunner.hold(true, if (free) TaskRunner.HOLD_S else MAYBE_S)
                }
                // Most likely Jester's own voice; if it's you, your words show it.
                if (!Talker.speaking) TaskRunner.onSpeech(true, free)
            }
            override fun onEndOfSpeech() {
                if (!active()) return
                alive()
                early?.end()?.let(::openNow)
                if (speaking) TaskRunner.onSpeech(false)
            }
            override fun onResults(b: Bundle?) {
                if (closed || mine !== turn || !mine.finish()) return
                val generation = TaskRunner.voiceGeneration
                val begun = TaskRunner.takeEarly()
                failures = 0
                val text = b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim() ?: ""
                fresh()                             // the whole sentence counts now
                if (text.isEmpty() || muted || !mine.valid(generation)) {
                    release(false)
                    if (speaking) TaskRunner.onHeard("ignored", "")
                } else stt.execute { handle(text, 0.0, begun = begun, generation = generation) }
                speaking = false
                restart(0)
            }
            override fun onError(error: Int) {
                if (closed || mine !== turn || !mine.finish()) return
                alive()
                if (speaking) { speaking = false; TaskRunner.onSpeech(false) }
                fresh()
                TaskRunner.forgetEarly()
                when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> {
                        release(false); restart(0) }                       // nobody spoke, or nothing it knew: listen again
                    12, 13, 14 -> {                                          // this language isn't on the phone: use Google's online one
                        if (local) { onDevice = false; if (JesterApp.instance.prefs.onlyOne.isEmpty()) event("On-phone recogniser can't do this language; using the online one") }
                        restart(200) }
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> { event("Phone speech recognition needs the microphone permission"); stopSelf() }
                    else -> {
                        release(false)
                        failures++
                        if (failures == 1 || failures % 10 == 0) event("Phone speech recognition error $error; trying again")
                        restart(minOf(300L * failures, 5000L))
                    }
                }
            }
            override fun onReadyForSpeech(p: Bundle?) { alive() }
            override fun onRmsChanged(v: Float) { alive() }
            override fun onBufferReceived(b: ByteArray?) {}
            /** The sentence so far, from the same recogniser: nothing more is recorded or sent for it. */
            override fun onPartialResults(b: Bundle?) {
                if (!active()) return
                val text = b?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull() ?: return
                alive()
                if (!called && named(text)) {       // you said its name: it stops talking now, not when you have finished
                    called = true
                    Talker.stop()
                    if (holding) TaskRunner.hold(true)
                    TaskRunner.onSpeech(true)
                }
                soFar = text
                main.removeCallbacks(still)
                early?.partial(text)?.let(::openNow) ?: main.postDelayed(still, (Clauses.STILL_S * 1000).toLong() + 20)
            }
            override fun onEvent(t: Int, p: Bundle?) {}
        }

        private val again = Runnable { begin() }

        /** Only one of these waits at a time: a second start would cut off what you are saying into the first. */
        fun restart(delayMs: Long) { main.removeCallbacks(again); main.postDelayed(again, delayMs) }

        /** Start afresh after a task, unless you are speaking right now: then it starts again after your sentence anyway. */
        fun refresh() { main.post { if (!speaking && !main.hasCallbacks(again)) restart(150) } }

        private fun destroy() {
            turn = null  // cancel() can call the old listener synchronously
            main.removeCallbacks(still)
            TaskRunner.forgetEarly()
            rec?.let { runCatching { it.cancel() }; runCatching { it.destroy() } }
            rec = null
        }

        fun close() { closed = true; main.post { main.removeCallbacks(watch); destroy() } }
    }
    private val watchStarted = java.util.concurrent.atomic.AtomicBoolean(false)

    private fun warm() {
        val now = SystemClock.elapsedRealtime()
        if (warmedAt != 0L && now - warmedAt < 20_000) return
        warmedAt = now
        stt.execute {
            if (!running || speech.engine == null) return@execute
            // Sample only on speech, never from an idle timer. No impact on actual transcription.
            val allow = runCatching {
                val power = getSystemService(PowerManager::class.java)
                val battery = getSystemService(BatteryManager::class.java)
                val memory = ActivityManager.MemoryInfo()
                getSystemService(ActivityManager::class.java).getMemoryInfo(memory)
                dev.jester.agent.SpeechCapacity.mayPrepare(
                    power.isPowerSaveMode, memory.lowMemory, power.currentThermalStatus >= PowerManager.THERMAL_STATUS_SEVERE,
                    battery.isCharging, battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
                )
            }.getOrDefault(false)
            if (running && allow) speech.warm()
        }
    }

    private fun transcribe(pcm: ByteArray) {
        val text = try { speech.transcribe(pcm) } catch (e: Exception) { failed(e); return }
        if (!running) return
        handle(text, pcm.size / 2.0 / 16000, "the speech model replied “${speech.lastRaw.take(40)}”")
    }

    private fun failed(e: Exception) {
        release(false)
        val msg = Redact.apply("Couldn't transcribe: ${e.message}").take(120)
        main.post { TaskRunner.onHeard("error", msg) }
    }

    /** One phrase turned into text, by either engine: decide what it means and act on it. */
    private fun handle(text: String, seconds: Double, why: String = "", begun: TaskRunner.Early? = null, generation: Long? = null) {
        if (!running || (generation != null && generation != TaskRunner.voiceGeneration)) return
        // Jester's own voice through the speaker isn't for Jester.
        val mine = yours(text)
        act(if (mine.isEmpty() && text.isNotBlank()) HandsFreeRules.Heard("echo", text) else rules.hear(mine, seconds), text, why, begun, generation)
    }

    private fun act(heard: HandsFreeRules.Heard, text: String, why: String = "", begun: TaskRunner.Early? = null, generation: Long? = null) {
        if (heard.kind in setOf("stop", "wake", "sleep", "dismiss", "command")) main.post { Talker.stop() } // you talked over it
        event(when (heard.kind) {
            "echo" -> "Ignored Jester's own voice: “${text.take(50)}”"
            "private" -> "Not for Jester: it stayed on this phone"
            "empty" -> "Heard nothing clear" + if (why.isNotEmpty()) " ($why)" else ""
            "suspicious" -> "Ignored a made-up transcript: “${text.take(50)}”"
            "ignored" -> "Ignored (no “${rules.wakeWord}” at the start): “${text.take(50)}”"
            else -> "${heard.kind}: “${(heard.text.ifEmpty { text }).take(50)}”"
        })
        if (heard.kind == "stop") { holding = false; idleHolds = 0 } // stay held: the stop is on its way
        else release(heard.kind == "command" || heard.kind == "wake")
        // It sounded like a task, but it wasn't clear that it was for Jester: say how.
        if (heard.kind == "ignored" && TaskRunner.isRunning && audio?.isMusicActive != true && Conductor.newTask(text) != null)
            main.post { TaskRunner.note("For the next task say “${rules.wakeWord.replaceFirstChar { it.uppercase() }}, …”") }
        main.post {
            if (generation != null && (!running || muted || generation != TaskRunner.voiceGeneration)) return@post
            TaskRunner.onHeard(heard.kind, heard.text, begun)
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
        val say = if (word.isEmpty()) "Just say what you want" else "Say “${word.replaceFirstChar { it.uppercase() }}, …” and what you want"
        val leaves = _where.value?.short.orEmpty()
        return Notification.Builder(this, JesterApp.CHANNEL_LISTEN)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(if (silenced) "Jester can't hear you" else "Jester is listening")
            .setContentText(when {
                silenced -> "Another app has the microphone, or Android paused it. Tap to open Jester."
                leaves.isNotEmpty() -> leaves
                else -> say
            })
            .setStyle(if (silenced || leaves.isEmpty()) null else Notification.BigTextStyle().bigText("$leaves.\n$say."))
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Stop task", stopTask).build())
            .addAction(Notification.Action.Builder(null, "Stop listening", stop).build())
            .build()
    }

    companion object {
        private const val TAG = "JesterListen"
        private const val NOTIFICATION_ID = 8
        /** How long a task waits when somebody begins to speak: long enough for "stop". With Jester's name in it, longer. */
        private const val MAYBE_S = 2.0
        /** A recogniser without any sign of life for this long hears nothing any more. */
        private const val DEAF_MS = 12_000L
        private const val ACTION_STOP = "dev.jester.app.STOP_LISTENING"
        private const val ACTION_STOP_TASK = "dev.jester.app.STOP_TASK"
        private val soon = android.os.Handler(android.os.Looper.getMainLooper())
        /** A voice setting changed: listen with it, once you stop changing it. */
        fun restartSoon(context: Context) {
            val app = context.applicationContext
            soon.removeCallbacksAndMessages(null)
            soon.postDelayed({ if (active.value) { stop(app); start(app) } }, 1500)
        }

        val FOLLOW_S get() = JesterApp.instance.prefs.num("voice.follow_s")
        val PAUSE_S get() = JesterApp.instance.prefs.num("voice.pause_s")
        private const val SILENT_BLOCKS = 100  // 3 s of exact zeros

        private val _blocked = MutableStateFlow(false)
        /** Android is feeding silence: the microphone is with another app, or paused. */
        val blocked: StateFlow<Boolean> = _blocked

        /** The last sentence sent to the cloud speech model, to play back and check what it heard. */
        @Volatile var lastSentence: ByteArray? = null; private set

        /** Play [lastSentence] through the speaker. */
        fun playLast(): Boolean {
            val pcm = lastSentence ?: return false
            thread(name = "jester-playback") {
                val t = AudioTrack.Builder()
                    .setAudioFormat(AudioFormat.Builder().setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
                    .setTransferMode(AudioTrack.MODE_STATIC).setBufferSizeInBytes(pcm.size).build()
                try {
                    t.write(pcm, 0, pcm.size); t.play()
                    Thread.sleep(pcm.size / 32L + 300)
                } finally { runCatching { t.stop() }; t.release() }
            }
            return true
        }

        private val _log = MutableStateFlow<List<String>>(emptyList())
        /** What hands-free heard and did, newest first (kept on the phone, in memory only). */
        val log: StateFlow<List<String>> = _log
        private val clock = SimpleDateFormat("HH:mm:ss", Locale.US)
        fun event(text: String) {
            val line = "${synchronized(clock) { clock.format(Date()) }}  $text"
            _log.value = (listOf(line) + _log.value).take(30)
        }

        @Volatile var instance: ListenService? = null; private set
        private val _active = MutableStateFlow(false)
        val active: StateFlow<Boolean> = _active

        private val _where = MutableStateFlow<HearsWhere?>(null)
        /** Where what you say goes right now. null: not listening. */
        val where: StateFlow<HearsWhere?> = _where

        /** The same, before it listens. */
        fun hearsWhere(context: Context): HearsWhere {
            val app = JesterApp.instance
            val how = app.prefs.handsFreeEngine
            if (how == "phone" && app.prefs.onlyOne.isNotEmpty() && !(Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(context)))
                return HearsWhere(Where.NOBODY, why = "Hands-free is off. $ONLY_HERE.")
            if (how == "phone" && SpeechRecognizer.isRecognitionAvailable(context))
                return HearsWhere(if (Build.VERSION.SDK_INT >= 31 && SpeechRecognizer.isOnDeviceRecognitionAvailable(context)) Where.UNTRIED else Where.ONLINE)
            if (how != "jester" && how != "cloud") return HearsWhere(Where.NOBODY)
            val pid = speechProvider() ?: return HearsWhere(Where.NOBODY, why = "Hands-free is off: it needs an OpenRouter, Gemini or Groq key to turn what you say into text.")
            val name = KeyCheck.name(pid)
            if (how == "jester") return if (app.wakeFiles.here()) HearsWhere(Where.JESTER, name)
                else HearsWhere(Where.NOBODY, why = "Hands-free is off: Jester's own detector isn't on this phone. Get it in Settings → Hands-free.")
            if (app.prefs.cloudYes != pid) return HearsWhere(Where.NOBODY, why = "Hands-free is off until you say yes in Settings → Hands-free. ${HearsWhere.consent(name)}.")
            return HearsWhere(Where.CLOUD, name)
        }

        /** The provider that would turn your speech into text with the keys you have, or null. */
        fun speechProvider(): String? { val app = JesterApp.instance
            return try { CloudSpeech(app.prefs.agentConfig(app.keys)).engine } catch (e: Exception) { null } }

        internal var makeSpeech: (AgentConfig) -> CloudSpeech = { CloudSpeech(it, budget = JesterApp.instance.speechBudget(it)) }

        /** Jester's own detector, from its checked files. Tests put a pretend one here. */
        internal var openEars: (Context) -> Ears = { JesterApp.instance.run { wakeFiles.open(prefs.wakeWord.ifEmpty { "jester" }, prefs.hindi, prefs.list("voice.stop_words")) } }

        fun hasRecogniser(context: Context) = SpeechRecognizer.isRecognitionAvailable(context)

        /** A setting changed: listen the new way, or stop if that can't start. */
        fun again(context: Context) { if (active.value) { stop(context); start(context) } }

        /** Push-to-talk in the command sheet or the voice test has the microphone. */
        @Volatile var muted = false

        /** Why hands-free can't start right now, or null if it can. */
        fun blocker(context: Context): String? {
            if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
                return "Hands-free needs the microphone permission"
            return hearsWhere(context).takeIf { it.where == Where.NOBODY }?.long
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
