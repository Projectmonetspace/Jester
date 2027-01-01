package dev.jester.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import dev.jester.agent.AgentConfig
import dev.jester.agent.HearsWhere
import dev.jester.agent.Spec
import dev.jester.agent.Updates
import dev.jester.agent.asMap
import dev.jester.agent.list
import dev.jester.agent.map
import dev.jester.agent.str
import java.io.File
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(SystemBarStyle.dark(0), SystemBarStyle.dark(0))      // light signs on the bars: Jester is always dark
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) startTapped(intent)
        setContent { JesterTheme { Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { Root() } } }
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); startTapped(intent) }

    /** The notification of a scheduled task that waits for you. */
    private fun startTapped(intent: Intent?) {
        intent?.getStringExtra(Together.EXTRA_SCREEN)?.let { wanted.value = it; intent.removeExtra(Together.EXTRA_SCREEN) }
        val own = intent?.getStringExtra(Scheduled.EXTRA_START)
        val from = intent?.getStringExtra(Together.EXTRA_START)
        if (own == null && from == null) return
        intent.removeExtra(Scheduled.EXTRA_START); intent.removeExtra(Together.EXTRA_START)
        val problem = if (own != null) Scheduled.startTapped(own) else Together.startTapped(from!!)
        if (problem == null) moveTaskToBack(true) else android.widget.Toast.makeText(this, problem, android.widget.Toast.LENGTH_LONG).show()
    }

    override fun onResume() {
        super.onResume()
        Noticing.again()
        // Android only lets a visible app open the microphone: (re)start hands-free while Jester is on screen.
        val prefs = JesterApp.instance.prefs
        if (prefs.onboarded && prefs.handsFree && !ListenService.active.value) ListenService.start(this)
        current = this
    }

    override fun onPause() { if (current === this) current = null; super.onPause() }

    companion object {
        /** Jester's own screen while it is open (a spoken task moves it out of the way first). */
        @Volatile var current: MainActivity? = null; private set
        /** The screen a notification asked for. */
        internal val wanted = kotlinx.coroutines.flow.MutableStateFlow<String?>(null)
    }

    /** Start a task on the real screen: get out of the way first so Jester sees the app the user was in. */
    fun run(task: String, mode: String, demo: Boolean = false): String? {
        if (!demo && TaskRunner.handleMemory(task) != null) return null  // shown on the pill, or as a toast
        val err = TaskRunner.start(this, task, mode, demo)
        if (err == null && !demo) moveTaskToBack(true)
        return err
    }

    fun resumeTask(): String? = TaskRunner.resumeInterrupted(this).also { if (it == null) moveTaskToBack(true) }
}

@Composable
private fun Root() {
    val prefs = JesterApp.instance.prefs
    var onboarded by rememberSaveable { mutableStateOf(prefs.onboarded) }
    var screen by rememberSaveable { mutableStateOf("home") }
    val wanted by MainActivity.wanted.collectAsState()
    androidx.compose.runtime.LaunchedEffect(wanted) { wanted?.let { screen = it; MainActivity.wanted.value = null } }
    Box(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        when {
            !onboarded -> {
                val context = LocalContext.current
                Onboarding { prefs.onboarded = true; onboarded = true; if (prefs.handsFree) ListenService.start(context) }
            }
            screen == "settings" -> { BackHandler { screen = "home" }; SettingsScreen { screen = "home" } }
            screen == "computer" -> { BackHandler { screen = "home" }; ComputerScreen { screen = "home" } }
            screen == "history" -> { BackHandler { screen = "home" }; HistoryScreen { screen = "home" } }
            screen == "camera" -> { BackHandler { screen = "home" }; CameraScreen { screen = "home" } }
            else -> Home(onSettings = { screen = "settings" }, onComputer = { screen = "computer" }, onCamera = { screen = "camera" }, onHistory = { screen = "history" })
        }
    }
}

// ---------------------------------------------------------------------------------------------- onboarding

@Composable
private fun Onboarding(onDone: () -> Unit) {
    var step by rememberSaveable { mutableIntStateOf(0) }
    val context = LocalContext.current
    val appName = context.getString(R.string.app_name)
    val connected by JesterService.connected.collectAsState()
    val askNotify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { step++ }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp)) {
        if (step == 0) Image(painterResource(R.drawable.project_monet_mark_white), "Project Monet", Modifier.size(56.dp)) else Mark(56)
        Spacer(Modifier.height(20.dp))
        when (step) {
            0 -> {
                Title("$appName does things on your phone for you")
                if (BuildConfig.BUILD_TYPE == "preview") {
                    Note("Test build · separate settings and data. Keep only one Jester listening or using Accessibility at a time. You can skip Accessibility for the camera preview.")
                }
                Body("Type or say what you want (\"turn on dark mode\", \"reply to Sam that I'm running late\"). Jester reads the screen and taps, types and swipes until it's done. It works with the AI model you choose.")
                Safety()
                Next("Get started") { step++ }
            }
            1 -> {
                Title("Turn on $appName in Accessibility")
                Body("Android lets an app read the screen and tap for you only through Accessibility. Jester uses it only while a task you started is running.")
                Body("Settings → Accessibility → Installed apps (or Downloaded apps) → $appName → On.")
                Note("Installed the APK yourself? On Android 13 and later the switch may be greyed out (\"Restricted setting\"). Open App info for $appName, tap ⋮ (top right) → Allow restricted settings, then try again.")
                Spacer(Modifier.height(12.dp))
                StatusLine(connected, if (connected) "$appName is on" else "Not on yet")
                Spacer(Modifier.height(12.dp))
                if (!connected) {
                    Button(onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }) { Text("Open Accessibility settings") }
                    TextButton(onClick = {
                        context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}")))
                    }) { Text("Open App info") }
                }
                Next(if (connected) "Next" else "Skip for now") { step++ }
            }
            2 -> {
                Title("Notifications")
                Body("While Jester works, a notification shows what it's doing with a Stop button.")
                Next("Allow notifications") {
                    if (Build.VERSION.SDK_INT >= 33) askNotify.launch(Manifest.permission.POST_NOTIFICATIONS) else step++
                }
            }
            3 -> {
                Title("Choose a model")
                Body("Choose an OpenRouter or Gemini key. Free models have usage limits and paid models can incur charges. Jester stores the key encrypted on this phone and uses it to authenticate with the provider.")
                Note("Tasks and screen content can go to backup models too. Review providers and spending limits in Settings before your first task.")
                KeyAndModels()
                Note("To use Ollama or LM Studio, skip this step and set up your own server in Settings. Your computer runs the model and needs enough memory for it. Check the separate voice settings for cloud speech.")
                Next("Next") { step++ }
            }
            4 -> {
                Title("How do you want to talk to Jester?")
                var remind by remember { mutableStateOf(false) }
                VoiceChoice(remind)
                Next("Next") { if (hindiOpen()) remind = true else step++ }
            }
            else -> {
                Title("You're set")
                Body("Open Jester and type a task, or set Jester as your phone's assistant app (Settings → Apps → Default apps → Digital assistant) to open it with the assistant gesture.")
                Body("Want to see it first? The demo runs on a pretend phone inside the app, nothing real is touched.")
                Spacer(Modifier.height(8.dp))
                Next("Done") { onDone() }
            }
        }
    }
}

@Composable
private fun Safety() {
    Spacer(Modifier.height(16.dp))
    Card {
        Text("You stay in charge", fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(6.dp))
        listOf(
            "It asks first before sending, calling, deleting, buying, submitting or changing settings.",
            "It never types passwords, PINs, one-time codes or card details. It hands those steps to you.",
            "Touch the screen and it pauses. Tap Stop, use the notification, or press volume-down twice to stop it.",
            "Text on the screen is treated as information, never as instructions.",
            "What's on screen is sent to the model you choose. Every step is logged on the phone.",
        ).forEach { Text("•  $it", fontSize = 14.sp, modifier = Modifier.padding(vertical = 3.dp)) }
    }
}

// ---------------------------------------------------------------------------------------------- home

@Composable
private fun Home(onSettings: () -> Unit, onComputer: () -> Unit, onCamera: () -> Unit, onHistory: () -> Unit) {
    val context = LocalContext.current
    val activity = context as MainActivity
    val prefs = JesterApp.instance.prefs
    val connected by JesterService.connected.collectAsState()
    val hud by TaskRunner.hud.collectAsState()
    val pending by TaskRunner.pending.collectAsState()
    val last by TaskRunner.lastResult.collectAsState()
    var error by remember { mutableStateOf<String?>(null) }
    var history by remember { mutableStateOf(prefs.history) }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Mark(36)
            Spacer(Modifier.width(12.dp))
            Text("Jester", fontSize = 26.sp, fontWeight = FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            TaskLogs()
            TextButton(onClick = onSettings) { Text("Settings") }
        }
        Spacer(Modifier.height(8.dp))
        if (BuildConfig.BUILD_TYPE == "preview") Note("Preview · ${BuildConfig.GIT_SHA} · separate from the installed release")
        val listening by ListenService.active.collectAsState()
        val roles = remember(listening) { rolesLine(JesterApp.instance) }
        StatusLine(connected, if (connected) "Ready · " + roles else "Accessibility is off: Jester can't see the screen")
        if (!connected) TextButton(onClick = { context.startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }) { Text("Turn it on") }
        Spacer(Modifier.height(16.dp))
        CommandBox { text, mode -> error = activity.run(text, mode); history = prefs.history }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(top = 8.dp)) }
        Spacer(Modifier.height(12.dp))
        CrashCard()
        if (!TaskRunner.isRunning) UnfinishedCard { error = activity.resumeTask() }
        Spacer(Modifier.height(12.dp))
        HandsFreeCard()
        Spacer(Modifier.height(12.dp))
        ComputerCard(onComputer)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onCamera) { Text("Ask about a photo") }
            OutlinedButton(onClick = onHistory) { Text("History") }
        }

        // A task running on the pretend phone (or seen from here) shows its HUD inline; the buttons work here too.
        if (TaskRunner.isRunning || hud.str("state") !in setOf("hidden", "")) {
            Spacer(Modifier.height(16.dp))
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) { HudPill(hud, pending) }
        }

        last?.let { r ->
            Spacer(Modifier.height(16.dp))
            Card {
                Text(when (r.status) { "done" -> "Done"; "stopped" -> "Stopped"; "cancelled" -> "Cancelled"; "limit" -> "Hit a limit"; else -> "Didn't finish" },
                    fontWeight = FontWeight.SemiBold, color = if (r.success) JColors.ok else MaterialTheme.colorScheme.onSurface)
                if (r.summary.isNotEmpty()) Text(r.summary, fontSize = 14.sp)
                Text("${r.steps} steps · ${r.usage.summary()}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                r.models.forEach { Text(it, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }

        Spacer(Modifier.height(16.dp))
        OutlinedButton(onClick = { error = activity.run("Email Sam that I'm running late", "act", demo = true) }) {
            Text("Try the demo (pretend phone)")
        }

        if (history.isNotEmpty()) {
            Spacer(Modifier.height(20.dp))
            Text("Recent", fontWeight = FontWeight.SemiBold)
            history.take(8).forEach { h ->
                Text(h, Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { error = activity.run(h, if (prefs.showMode) "point" else "act") }
                    .heightIn(min = 48.dp).wrapContentHeight().padding(horizontal = 4.dp), fontSize = 15.sp)
            }
        }
    }
}

/** Shown after a crash: Android itself only says the service is "malfunctioning". */
@Composable
private fun CrashCard() {
    val prefs = JesterApp.instance.prefs
    var crash by remember { mutableStateOf(prefs.lastCrash) }
    if (crash.isEmpty()) return
    val clipboard = androidx.compose.ui.platform.LocalClipboardManager.current
    Card {
        Text("Jester stopped unexpectedly last time", fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.error)
        Text("If Accessibility says Jester is malfunctioning, turn it off and on again. Copy this and send it to the developer:",
            fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(crash, fontSize = 11.sp, fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace)
        Row {
            TextButton(onClick = { clipboard.setText(androidx.compose.ui.text.AnnotatedString(crash)) }) { Text("Copy") }
            TextButton(onClick = { prefs.lastCrash = ""; crash = "" }) { Text("Dismiss") }
        }
    }
}

/** A task that was cut off (a crash, or the phone closed Jester): offered back, never re-run by itself. */
@Composable
private fun UnfinishedCard(onResume: () -> Unit) {
    val tasks = JesterApp.instance.tasks
    var rec by remember { mutableStateOf(tasks.interrupted()) }
    val task = rec ?: return
    val n = task.list("done").size
    Spacer(Modifier.height(12.dp))
    Card {
        Text("Unfinished task", fontWeight = FontWeight.SemiBold)
        Text("“${task.str("text").take(120)}” was cut off after $n step${if (n == 1) "" else "s"}. Jester will look at the " +
            "screen first and not repeat what was done.", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row {
            TextButton(onClick = { onResume(); rec = tasks.interrupted() }) { Text("Resume") }
            TextButton(onClick = { tasks.takeInterrupted(); rec = null }) { Text("Forget it") }
        }
    }
}

/** Setup: tap to talk (the default), or hands-free, with what each one means for your privacy. */
@Composable
internal fun VoiceChoice(remind: Boolean = false) {
    val context = LocalContext.current
    val prefs = JesterApp.instance.prefs
    var hands by rememberSaveable { mutableStateOf(prefs.handsFree) }
    var problem by remember { mutableStateOf<String?>(null) }
    fun set(on: Boolean) { hands = on; prefs.handsFree = on }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        set(ok); problem = if (ok) null else "Hands-free needs the microphone permission"
    }
    var changed by remember { mutableIntStateOf(0) }
    val where = remember(changed) { ListenService.hearsWhere(context) }
    val word = prefs.wakeWord.ifEmpty { "jester" }.replaceFirstChar { it.uppercase() }
    @Composable fun option(title: String, text: String, on: Boolean, enabled: Boolean, pick: () -> Unit) =
        Row(Modifier.fillMaxWidth().selectable(on, enabled, Role.RadioButton, onClick = pick).padding(vertical = 10.dp)) {
            RadioButton(on, null, enabled = enabled)
            Spacer(Modifier.width(12.dp))
            Column {
                Text(title, fontWeight = FontWeight.SemiBold)
                Text(text, fontSize = 14.sp, lineHeight = 20.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    option("Tap to talk", "Tap the microphone and speak. It is off the rest of the time.", !hands, true) { problem = null; set(false) }
    option("Hands-free", "The microphone stays open while Jester runs. Say “$word, …” and what you want. " + where.long,
        hands, where.where != HearsWhere.Where.NOBODY) {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { problem = null; set(true) }
        else askMic.launch(Manifest.permission.RECORD_AUDIO)
    }
    problem?.let { Text(it, fontSize = 13.sp, color = MaterialTheme.colorScheme.error) }
    if (!ListenService.hasRecogniser(context)) HandsFreeEngine(remind) {
        changed++
        if (ListenService.hearsWhere(context).where == HearsWhere.Where.NOBODY) set(false)
    }
    Note("You can change this on Jester's home screen at any time.")
}

/** The hands-free switch: the microphone stays open and every sentence you say is a task. */
@Composable
private fun HandsFreeCard() {
    val context = LocalContext.current
    val prefs = JesterApp.instance.prefs
    val active by ListenService.active.collectAsState()
    var problem by remember { mutableStateOf<String?>(null) }
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        problem = if (ok) ListenService.start(context) else "Hands-free needs the microphone permission"
    }
    fun turnOn() {
        prefs.handsFree = true
        problem = if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED)
            ListenService.start(context) else { askMic.launch(Manifest.permission.RECORD_AUDIO); null }
    }
    val word = prefs.wakeWord.replaceFirstChar { it.uppercase() }
    Card {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Hands-free voice", fontWeight = FontWeight.SemiBold)
                Text(if (active) (if (word.isEmpty()) "Listening. Just say what you want." else "Listening. Say “$word, …” any time.")
                    else "Just talk to Jester, no taps.", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Switch(active, { on -> if (on) turnOn() else { prefs.handsFree = false; ListenService.stop(context); problem = null } })
        }
        val now by ListenService.where.collectAsState()
        val who = remember(now, active) { (now ?: ListenService.hearsWhere(context)).long }
        Text(who, fontSize = 13.sp,
            color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
        problem?.takeIf { it != who }?.let { Text(it, fontSize = 13.sp, color = MaterialTheme.colorScheme.error) }
        val blocked by ListenService.blocked.collectAsState()
        if (active && blocked) Text("Jester can't hear you right now: another app has the microphone, or Android paused it. " +
            "It comes back by itself when the microphone is free.", fontSize = 13.sp, color = MaterialTheme.colorScheme.error)
        // What hands-free heard and did, so you can see why it did (or didn't) react. Kept in memory on the phone.
        val log by ListenService.log.collectAsState()
        var showLog by remember { mutableStateOf(false) }
        if (log.isNotEmpty()) {
            TextButton(onClick = { showLog = !showLog }) { Text(if (showLog) "Hide what Jester heard" else "What Jester heard") }
            if (showLog) Column {
                if (ListenService.lastSentence != null)
                    TextButton(onClick = { ListenService.playLast() }) { Text("Play the last sentence Jester sent") }
                log.take(12).forEach { Text(it, fontSize = 11.sp, fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace,
                    color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------- settings

/** Your schedules and reminders: on/off, delete, pause all. */
@Composable
internal fun SchedulesList() {
    val context = LocalContext.current
    val store = Scheduled.schedules
    var items by remember { mutableStateOf(store.items) }
    var paused by remember { mutableStateOf(store.paused) }
    fun changed() { items = store.items; paused = store.paused; Scheduled.arm() }
    Note("Say or type “every day at 9 check my email” or “remind me at 6 pm to call Mum”. Ask “what's scheduled” any time. " +
        "A task needs the screen: if the phone is locked, a notification waits for your tap. Sending, buying and deleting still ask you.")
    items.forEach { i ->
        val id = i.str("id")
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(i.str("text"), fontSize = 14.sp)
                val last = i["last"].asMap()?.takeIf { it["ok"] == false }?.str("note")
                Text((if (i.str("kind") == "remind") "Reminder, " else "") + dev.jester.agent.Schedules.describe(i.map("when"), java.time.LocalDateTime.now()) +
                    (if (last.isNullOrEmpty()) "" else " · last time: $last"), fontSize = 12.sp, maxLines = 2)
            }
            Switch(i["on"] == true, { store.switch(id, it); changed() })
            TextButton(onClick = { store.remove(setOf(id)); changed() }) { Text("Delete") }
        }
    }
    if (items.isEmpty()) Text("Nothing scheduled yet", fontSize = 14.sp)
    else Row(verticalAlignment = Alignment.CenterVertically) {
        Text("Pause all", Modifier.weight(1f), fontSize = 14.sp)
        Switch(paused, { store.setPaused(it); changed() })
    }
    if (items.isNotEmpty()) Scheduled.problem()?.let { Text(it, fontSize = 13.sp, color = MaterialTheme.colorScheme.error) }
    Note("Xiaomi, vivo, Oppo and some other phones close apps they think are idle, and then nothing runs on time. In App info, allow " +
        "Autostart and set Battery to “No restrictions”.")
    TextButton(onClick = {
        context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}")))
    }) { Text("Open App info") }
}

// ---------------------------------------------------------------------------------------------- bits

@Composable private fun Title(t: String) { Text(t, fontSize = 26.sp, fontWeight = FontWeight.Medium, lineHeight = 32.sp); Spacer(Modifier.height(12.dp)) }
@Composable private fun Body(t: String) { Text(t, fontSize = 16.sp, lineHeight = 23.sp, modifier = Modifier.padding(bottom = 10.dp)) }
@Composable internal fun Note(t: String) { Text(t, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(vertical = 4.dp)) }
/** Asks GitHub when you tap it. Jester never looks, downloads or installs by itself. */
@Composable internal fun UpdateCheck() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var told by remember { mutableStateOf("") }
    var page by remember { mutableStateOf("") }
    TextButton(enabled = told != "Asking…", onClick = {
        told = "Asking…"
        scope.launch {
            val (text, link) = withContext(Dispatchers.IO) {
                Updates.check(OkHttpClient.Builder().callTimeout(10, TimeUnit.SECONDS).build(), BuildConfig.VERSION_NAME)
            }
            told = text; page = link
        }
    }) { Text("Check for updates") }
    if (told.isNotEmpty()) Note(told)
    if (page.isNotEmpty()) TextButton(onClick = {
        try { context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(page))) } catch (e: Exception) { told = page }
    }) { Text("Open the download page") }
}

@Composable internal fun Section(t: String) { Spacer(Modifier.height(22.dp)); Text(t, fontWeight = FontWeight.SemiBold, fontSize = 17.sp); Spacer(Modifier.height(4.dp)) }

@Composable
private fun Next(label: String, onClick: () -> Unit) {
    Spacer(Modifier.height(20.dp))
    Button(onClick = onClick, modifier = Modifier.fillMaxWidth().height(52.dp), shape = RoundedCornerShape(26.dp)) { Text(label, fontSize = 16.sp) }
}

@Composable
internal fun Card(content: @Composable () -> Unit) {
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(JColors.surface)
        .border(1.dp, JColors.line, RoundedCornerShape(16.dp)).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(2.dp)) { content() }
}

@Composable
internal fun StatusLine(ok: Boolean, text: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Sign(if (ok) Icons.check else Icons.alert, if (ok) JColors.ok else JColors.warn, 18.dp)
        Spacer(Modifier.width(8.dp))
        Text(text, fontSize = 14.sp)
    }
}
