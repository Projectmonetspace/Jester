package dev.jester.app

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Handler
import android.os.Looper
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.HearsWhere
import dev.jester.agent.KeyCheck
import dev.jester.agent.Segmenter
import dev.jester.agent.VoiceCount
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlin.concurrent.thread

/** The optional download of Jester's own detector. It goes on when you leave the screen. */
object WakeDownload {
    /** progress: 0 to 1, or null when nothing is being fetched. problem: why the last one didn't work. */
    data class State(val progress: Double? = null, val problem: String = "", val done: Int = 0, val hindi: Boolean = false)

    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state

    /** You said no to Hindi after all, while its files were still to come. */
    fun noHindi() { _state.value = _state.value.copy(hindi = false) }

    /** Get the detector ([hindi] false) or its Hindi stop words, then use them. Only ever called by your tap. */
    fun start(context: Context, hindi: Boolean) {
        if (hindi) _state.value = _state.value.copy(hindi = true)      // wanted; after the detector if that is still coming
        if (_state.value.progress != null) return
        _state.value = _state.value.copy(progress = 0.0, problem = "")
        val app = JesterApp.instance
        thread(name = "jester-wake-files") {
            val problem = try { app.wakeFiles.fetch(hindi) { _state.value = _state.value.copy(progress = it) }; "" }
                catch (e: Exception) { e.message ?: e.javaClass.simpleName }
            Handler(Looper.getMainLooper()).post {
                val wanted = _state.value.hindi
                if (problem.isEmpty()) {
                    if (!hindi) app.prefs.handsFreeEngine = "jester" else if (wanted) app.prefs.hindi = true
                    ListenService.again(context.applicationContext)
                }
                _state.value = State(problem = problem, done = _state.value.done + 1)
                if (problem.isEmpty() && wanted && !hindi) start(context, true)
            }
        }
    }
}

/** Jester's own detector is chosen (or on its way), and you haven't said yet whether you speak Hindi. */
internal fun hindiOpen(): Boolean = JesterApp.instance.run {
    val load = WakeDownload.state.value
    !prefs.hindiAnswered && !load.hindi && (load.progress != null || (wakeFiles.here() && prefs.handsFreeEngine == "jester"))
}

/** Settings → Hands-free: who listens for you, and what that means for your privacy. */
@Composable
internal fun HandsFreeEngine(remind: Boolean = false, onChange: () -> Unit = {}) {
    val context = LocalContext.current
    val app = JesterApp.instance
    val prefs = app.prefs
    val files = app.wakeFiles
    val load by WakeDownload.state.collectAsState()
    var engine by remember { mutableStateOf(prefs.handsFreeEngine) }
    var hindi by remember { mutableStateOf(prefs.hindi && files.here(true)) }
    var answered by remember { mutableStateOf(prefs.hindiAnswered) }
    var here by remember { mutableStateOf(files.here()) }
    var ask by remember { mutableStateOf(false) }
    var test by remember { mutableStateOf(false) }
    val pid = ListenService.speechProvider()
    val service = pid?.let { KeyCheck.name(it) } ?: ""
    fun use(v: String) { prefs.handsFreeEngine = v; engine = v; ListenService.again(context); onChange() }
    LaunchedEffect(load.done) {
        engine = prefs.handsFreeEngine; here = files.here(); hindi = prefs.hindi && files.here(true); answered = prefs.hindiAnswered
        if (load.done > 0) onChange()
    }

    @Composable fun option(title: String, text: String, on: Boolean, enabled: Boolean, pick: () -> Unit) =
        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).selectable(on, enabled, Role.RadioButton, onClick = pick).padding(vertical = 8.dp)) {
            RadioButton(on, null, enabled = enabled)
            Spacer(Modifier.width(12.dp))
            Column {
                Text(title, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Text(text, fontSize = 13.sp, lineHeight = 18.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    val phone = ListenService.hasRecogniser(context)
    option("The phone's own speech recogniser", if (phone) "Free, no key. What you say stays on the phone if it has your language; if not, the " +
        "recogniser (Google's on most phones) may use the internet." else "This phone has none.", engine == "phone", phone) { use("phone") }
    val size = files.megabytes(false)
    option("Jester's own detector", when {
        !files.supported -> "It doesn't run on this phone's processor."
        else -> "Listens for “Jester” and “stop” on this phone: no sound leaves it before you say “Jester”. What follows goes to " +
            (service.ifEmpty { "your OpenRouter, Gemini or Groq key" }) + "." + if (here) "" else " A download of $size MB, once."
    }, engine == "jester", files.supported && load.progress == null) { if (here) use("jester") else WakeDownload.start(context, false) }
    option("${service.ifEmpty { "An online speech model" }} for every sentence", if (pid == null) "Needs an OpenRouter, Gemini or Groq key." else
        HearsWhere.consent(service) + ", also without “Jester”.", engine == "cloud" && prefs.cloudYes == pid, pid != null) { ask = true }

    load.progress?.let { LinearProgressIndicator(progress = { it.toFloat() }, modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp)) }
    if (load.problem.isNotEmpty()) Text(load.problem, fontSize = 13.sp, color = MaterialTheme.colorScheme.error)
    if (here || load.progress != null) {                  // a question of its own: a tick box was easy to miss
        Spacer(Modifier.height(12.dp))
        Text("Do you also speak Hindi?", fontWeight = FontWeight.SemiBold)
        if (remind && !answered && !load.hindi) Text("One more question before you go on.", fontSize = 13.sp, color = MaterialTheme.colorScheme.error)
        Text("Jester then hears “ruko”, “ruk jao” and “band karo” better when you stop it by voice. In our test with real voices, “ruko” " +
            "inside a sentence was heard 9 times in 10 instead of 3 in 4. It runs on this phone: no extra sound is sent. " +
            "It takes about 100 MB more memory while Jester listens.", fontSize = 13.sp, lineHeight = 18.sp,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        option("Yes, I also speak Hindi", if (files.here(true)) "Its files are on this phone." else "A download of ${files.megabytes(true)} MB, once.",
            hindi || load.hindi, true) {
            if (!files.here(true)) WakeDownload.start(context, true)
            else { prefs.hindi = true; hindi = true; answered = true; ListenService.again(context) }
        }
        option("No, only English", "You can change this in Settings.", answered && !hindi && !load.hindi, true) {
            WakeDownload.noHindi(); prefs.hindi = false; hindi = false; answered = true; ListenService.again(context)
        }
    }
    if (here) {
        Row {
            OutlinedButton(onClick = { test = true }) { Text("Test my voice") }
            Spacer(Modifier.width(8.dp))
            TextButton(onClick = {
                files.delete(); prefs.hindi = false        // hands-free is off then: it doesn't move to another way of listening by itself
                ListenService.again(context)
                here = false; hindi = false; onChange()
            }) { Text("Delete its files") }
        }
    }
    if (ask) AlertDialog(onDismissRequest = { ask = false }, title = { Text(HearsWhere.consent(service)) },
        text = { Text("That is every sentence, also the ones that aren't for Jester and those of people around you, for as long as " +
            "hands-free is on. Only silence stays on the phone." + if (files.supported) " Jester's own detector sends nothing before “Jester”." else "") },
        confirmButton = { TextButton(onClick = { ask = false; prefs.cloudYes = pid ?: ""; use("cloud") }) { Text("Yes, send it") } },
        dismissButton = { TextButton(onClick = { ask = false }) { Text("No") } })
    if (test) VoiceTestDialog { test = false }
}

/** "Test my voice": the microphone, the same cutter and detector as hands-free, and nothing else. Nothing is sent or saved. */
internal class VoiceTester(private val context: Context, private val onLevel: (Float) -> Unit, private val onHeard: (String) -> Unit,
                           private val onProblem: (String) -> Unit) {
    @Volatile private var on = true
    private val main = Handler(Looper.getMainLooper())
    private val worker = thread(name = "jester-voice-test") { try { listen() } catch (e: Throwable) {
        val why = if (e is dev.jester.agent.WakeUnavailable) e.message!! else "The test stopped (${e.javaClass.simpleName})."
        main.post { if (on) onProblem(why) }
    } }

    @SuppressLint("MissingPermission") // without it the recorder doesn't start, and the test says so
    private fun listen() = ListenService.openEars(context).use { ears ->
        val min = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val rec = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, 16000, AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT, maxOf(min * 4, 16000))
        try {
            rec.startRecording()
            check(rec.recordingState == AudioRecord.RECORDSTATE_RECORDING)
            val seg = Segmenter(pauseS = ListenService.PAUSE_S)
            val buf = ByteArray(960)
            while (on) {
                val n = rec.read(buf, 0, buf.size)
                if (n <= 0) { Thread.sleep(20); continue }
                val was = seg.speaking
                val sound = seg.feed(buf, n) ?: if (was && !seg.speaking) seg.short else null
                if (seg.speaking || was) { val l = if (seg.speaking) seg.level.toFloat() else 0f; main.post { if (on) onLevel(l) } }
                if (sound != null) { val kind = ears.hear(sound).kind; main.post { if (on) onHeard(kind) } }
            }
        } finally { runCatching { rec.stop() }; rec.release() }
    }

    fun close() { on = false; worker.join(1000) }
}

@Composable
private fun VoiceTestDialog(onClose: () -> Unit) {
    val context = LocalContext.current
    var round by remember { mutableStateOf(0) }
    val count = remember(round) { VoiceCount(JesterApp.instance.prefs.wakeWord) }
    var step by remember(round) { mutableStateOf(0) }       // the count changed: draw again
    var note by remember(round) { mutableStateOf("") }
    var level by remember(round) { mutableStateOf(0f) }
    fun heard(kind: String) {
        if (count.now == null) return
        note = if (count.add(kind)) "✓ Heard it." else "✗ Not heard as that word."
        step++
    }
    DisposableEffect(round) {
        ListenService.muted = true                            // hands-free lets go of the microphone: nothing is sent
        val t = VoiceTester(context, { level = it }, ::heard, { note = it })
        onDispose { t.close(); ListenService.muted = false }
    }
    AlertDialog(onDismissRequest = onClose, title = {
        step
        Text(count.now?.let { "Say “${it.say}” (${it.tries + 1} of ${count.times})" }
            ?: "Heard ${count.words.sumOf { it.heard }} of ${count.words.sumOf { it.tries }}")
    }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            step
            Text(note, fontSize = 14.sp)
            LinearProgressIndicator(progress = { level }, modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
            count.words.forEach { w -> Row(Modifier.fillMaxWidth()) {
                Text(w.say + if (w === count.now) "  ←" else "", Modifier.weight(1f), fontSize = 14.sp)
                Text(if (w.tries == 0) "–" else "${w.heard} of ${w.tries}", fontSize = 14.sp)
            } }
            Note("This phone listens by itself. Nothing is sent and nothing is saved.")
            if (count.now != null) Row {
                TextButton(onClick = { heard("") }) { Text("It didn't react") }
                TextButton(onClick = { count.skip(); note = "Skipped."; step++ }) { Text("Skip") }
            }
        }
    }, confirmButton = { TextButton(onClick = onClose) { Text("Close") } },
        dismissButton = { TextButton(onClick = { round++ }) { Text("Start again") } })
}
