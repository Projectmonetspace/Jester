package dev.jester.app

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.IntentCompat
import dev.jester.agent.Devices
import dev.jester.agent.Peer
import dev.jester.agent.PeerError
import kotlin.concurrent.thread
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** On the home screen: the paired computer, and what it asks you. */
@Composable
internal fun ComputerCard(onOpen: () -> Unit) {
    val v by Together.view.collectAsState()
    Card {
        Row(Modifier.fillMaxWidth().clickable(onClick = onOpen).heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(v.computer ?: "Your computer", fontWeight = FontWeight.SemiBold)
                Text(when {
                    v.computer == null -> "Connect for parallel tasks and Swarm."
                    v.there.isNotEmpty() -> v.there.last().run { doing.ifEmpty { "Sent: $text" } }
                    v.connected -> "Connected · Parallel tasks and Swarm"
                    else -> "Not connected right now"
                }, fontSize = 13.sp, maxLines = 2, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            TextButton(onClick = onOpen) { Text(if (v.computer == null) "Connect" else "Open") }
        }
        v.external?.let { ExternalRequest(it) }
        v.ask?.let { AskCard(it) }
    }
}

@Composable
private fun ExternalRequest(request: Together.External) {
    if (request.who.isNotEmpty()) return HandsRequest(request)
    var ready by remember(request.id) { mutableStateOf(false) }
    LaunchedEffect(request.id) { delay(800); ready = true }
    Column(Modifier.fillMaxWidth().padding(top = 12.dp)) {
        Text("External agent request", fontWeight = FontWeight.SemiBold)
        Note("A local MCP client on your paired computer wants this phone to run one task. " +
            "Your phone models may receive screen data and charge for calls. The result goes back to your computer for review.")
        Text(request.text, modifier = Modifier.padding(vertical = 10.dp))
        Row {
            TextButton(onClick = { Together.decideExternal(request, false) }) { Text("Decline") }
            Button(onClick = { Together.decideExternal(request, true) }, enabled = ready && !request.accepted) {
                Text(if (request.accepted) "Waiting for computer" else "Run on this phone")
            }
        }
    }
}

/** A program on your computer wants to use this phone itself. */
@Composable
internal fun HandsRequest(request: Together.External) {
    var ready by remember(request.id) { mutableStateOf(false) }
    LaunchedEffect(request.id) { delay(800); ready = true }
    Column(Modifier.fillMaxWidth().padding(top = 12.dp)) {
        Text("${request.who} wants to see and use this phone", fontWeight = FontWeight.SemiBold)
        Note("It runs on your paired computer. What is on this screen goes there, and from there to the company behind ${request.who}. " +
            "Sending, deleting, paying and the like still need your tap here. Passwords and blocked apps aren't shown. " +
            "A pill stays on the screen while it is on: Stop ends it at once, and touching the phone makes it wait.")
        Row {
            TextButton(onClick = { Together.decideHands(request, 0) }) { Text("Don't allow") }
            TextButton(onClick = { Together.decideHands(request, 60) }, enabled = ready) { Text("1 hour") }
            Button(onClick = { Together.decideHands(request, 15) }, enabled = ready) { Text("15 minutes") }
        }
    }
}

/** What a task on the computer asks. Only a tap of yours answers. */
@Composable
internal fun AskCard(a: Together.Ask) {
    var problem by remember(a.q) { mutableStateOf("") }
    var text by remember(a.q) { mutableStateOf("") }
    fun answer(kind: String, words: String = "") { problem = Together.answer(a, kind, words).orEmpty() }
    Column(Modifier.fillMaxWidth().padding(top = 10.dp)) {
        Text(a.prompt, fontWeight = FontWeight.SemiBold, fontSize = 16.sp)
        if (a.details.isNotEmpty() && a.details != a.prompt) Text(a.details, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp))
        if (a.task.isNotEmpty()) Text("For: ${a.task}", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 4.dp))
        if (a.kind == "ask") OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth().padding(top = 6.dp), placeholder = { Text("Your answer") })
        if (a.kind == "handoff") Note("Do this step on the computer yourself, then tap Resume.")
        Row(Modifier.align(Alignment.End).padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { answer(if (a.kind == "approve") "cancel" else "stop") }) { Text(if (a.kind == "approve") "Cancel" else "Stop the task") }
            Spacer(Modifier.width(8.dp))
            when (a.kind) {
                "approve" -> Button(onClick = { answer("approve") }) { Text("Approve") }
                "handoff" -> Button(onClick = { answer("resume") }) { Text("Resume") }
                else -> Button(onClick = { answer("answer", text) }, enabled = text.isNotBlank()) { Text("Answer") }
            }
        }
        if (problem.isNotEmpty()) Text(problem, fontSize = 13.sp, color = MaterialTheme.colorScheme.error)
    }
}

@Composable
internal fun ComputerScreen(onBack: () -> Unit) {
    val v by Together.view.collectAsState()
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack) { Text("← Back") }
            Text("Your computer", fontSize = 22.sp, fontWeight = FontWeight.Medium)
        }
        Spacer(Modifier.height(8.dp))
        ParallelTasks(v)
        if (v.computer == null) Connect() else Connected(v)
    }
}

@Composable
private fun ParallelTasks(v: Together.View) {
    var first by remember(v.computer) { mutableStateOf("") }
    var research by remember(v.computer) { mutableStateOf("") }
    var second by remember(v.computer) { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    LaunchedEffect(v.computer, v.connected) { if (v.connected) Together.checkWeb() }
    val pending = when {
        v.computer == null -> "Pair a computer below to run browser tasks."
        !v.connected -> "Reconnect the computer to check availability."
        else -> "Waiting for the computer. If this persists, update Jester there and check again."
    }
    val mode = if (JesterApp.instance.prefs.showMode) "Switch to Act mode first." else null
    val single = mode ?: v.web?.single ?: pending
    val pair = mode ?: v.web?.pair ?: pending
    val why = mode ?: v.web?.research ?: pending
    Section("Parallel tasks")
    Note("Say “Jester, swarm” for two tasks, or “Jester, in the background…” for one.")
    Note("Android controls one foreground app. Browser tasks run in separate tabs on the paired computer while you keep using the phone.")
    Note(if (single.isEmpty()) "One background tab available." else "Background task disabled. $single")
    Note(if (pair.isEmpty()) "Swarm available. Both tabs share sign-ins and use the computer’s model budget." else "Swarm disabled. $pair")
    if (v.connected) {
        OutlinedTextField(first, { first = it }, Modifier.fillMaxWidth(), enabled = single.isEmpty(),
            label = { Text("First web task") })
        Button(onClick = {
            error = Together.startWeb(listOf(first))
            if (error.isEmpty()) first = ""
        }, enabled = single.isEmpty() && first.isNotBlank()) { Text("Run in background") }
        OutlinedTextField(second, { second = it }, Modifier.fillMaxWidth(), enabled = pair.isEmpty(),
            label = { Text("Second web task") })
        Button(onClick = {
            error = Together.startWeb(listOf(first, second))
            if (error.isEmpty()) { first = ""; second = "" }
        }, enabled = pair.isEmpty() && first.isNotBlank() && second.isNotBlank()) { Text("Run both tasks") }
        Note(if (why.isEmpty()) "Try “Compare Chrome and Firefox”. Jester can automatically split a public comparison into up to three lookups on this computer’s model budget."
             else "Orchestrator disabled. $why")
        OutlinedTextField(research, { research = it }, Modifier.fillMaxWidth(), enabled = why.isEmpty(),
            label = { Text("Web research goal") })
        Button(onClick = {
            error = Together.startWeb(listOf(research), research = true)
            if (error.isEmpty()) research = ""
        }, enabled = why.isEmpty() && research.isNotBlank()) { Text("Start research") }
        TextButton(onClick = { error = ""; Together.checkWeb() }) { Text("Check computer again") }
        if (error.isNotEmpty()) Note(error)
    }
}

@Composable
private fun Connect() {
    val scope = rememberCoroutineScope()
    var found by remember { mutableStateOf<List<Triple<String, String, Int>>>(emptyList()) }
    var host by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf("") }
    LaunchedEffect(Unit) {
        while (true) {
            found = withContext(Dispatchers.IO) { runCatching { Peer.nearby() }.getOrDefault(emptyList()) }
            if (host.isEmpty() && found.size == 1) host = found[0].second
            delay(2000)
        }
    }
    fun go() {
        if (busy) return
        busy = true; problem = ""
        val (name, port) = host.trim().split(":").let { it[0] to (it.getOrNull(1)?.toIntOrNull() ?: found.firstOrNull { f -> f.second == it[0] }?.third ?: Devices.int("port")) }
        scope.launch {
            problem = withContext(Dispatchers.IO) { try { Together.pair(name, port, code); "" } catch (e: PeerError) { e.message.orEmpty() } }
            busy = false
        }
    }
    Text("On the computer, open Jester's tray menu → Tools → Phone → Connect a phone. It shows a code. Both need to be on the same Wi-Fi " +
        "(or the same VPN, such as Tailscale).", fontSize = 15.sp, lineHeight = 21.sp)
    Section("1. The computer")
    found.forEach { (name, at, _) ->
        Row(Modifier.fillMaxWidth().clickable { host = at }.heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
            RadioButton(host.substringBefore(":") == at, null)
            Spacer(Modifier.width(12.dp))
            Text("$name  ·  $at", fontSize = 14.sp)
        }
    }
    if (found.isEmpty()) Note("Looking for a computer that shows a code… You can also type the address it shows.")
    OutlinedTextField(host, { host = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Address") }, placeholder = { Text("192.168.1.20") })
    Section("2. The code")
    OutlinedTextField(code, { code = it.uppercase().take(14) }, Modifier.fillMaxWidth(), singleLine = true, placeholder = { Text("ABCDE-12345") },
        keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false, imeAction = ImeAction.Go),
        keyboardActions = KeyboardActions(onGo = { go() }))
    if (problem.isNotEmpty()) Text(problem, color = MaterialTheme.colorScheme.error, fontSize = 14.sp, modifier = Modifier.padding(top = 8.dp))
    Spacer(Modifier.height(14.dp))
    Button(onClick = { go() }, enabled = !busy && host.isNotBlank() && Devices.cleanCode(code).length == Devices.int("code_length"),
        modifier = Modifier.fillMaxWidth().height(50.dp)) { Text(if (busy) "Connecting…" else "Connect") }
    Note("The two talk directly with each other, encrypted. There is no account and no server in between.")
}

@Composable
private fun Connected(v: Together.View) {
    val prefs = JesterApp.instance.prefs
    var text by remember { mutableStateOf("") }
    var said by remember { mutableStateOf("") }
    StatusLine(v.connected, if (v.connected) "${v.computer} is connected" else "${v.computer} isn't connected right now")
    if (!v.connected) Note("It connects by itself when Jester is open on the computer and both are on the same network.")
    v.external?.let { Spacer(Modifier.height(10.dp)); Card { ExternalRequest(it) } }
    v.ask?.let { Spacer(Modifier.height(10.dp)); Card { AskCard(it) } }

    Section("External agents (MCP)")
    Note("A program you connected on your computer can give this phone a task, or see and use it itself. Choose this phone for it there, " +
        "in Tools → External agents → Manage. Nothing begins without your tap here, and a request ends after one minute.")
    Section("Do something on ${v.computer}")
    OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth(), placeholder = { Text("e.g. find last month's invoice and rename it") })
    Button(onClick = { said = Together.give(text.trim()); text = "" }, enabled = text.isNotBlank(), modifier = Modifier.padding(top = 8.dp)) { Text("Start there") }
    if (said.isNotEmpty() && v.there.isEmpty()) Note(said)
    v.there.forEach { t ->
        Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                val label = when (t.lane) {
                    -1 -> "Research"
                    0 -> "Background"
                    1, 2 -> "Task ${t.lane}"
                    else -> "Computer"
                }
                Text("$label · ${t.text}", fontSize = 14.sp, maxLines = 2)
                Text(t.doing.ifEmpty { if (v.connected) "Sent" else "Waiting for the computer" }, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2)
            }
            TextButton(onClick = { Together.stopThere(t.id) }) {
                Text(when (t.lane) {
                    1, 2 -> "Stop task ${t.lane}"
                    -1 -> "Stop research"
                    else -> "Stop"
                })
            }
        }
    }
    Note("Or say “on my computer, …”, “continue this on my computer”, “stop it on my computer”. To send a file, tap Share in any app and choose “Your computer”.")

    Section("Together")
    ConversationButton(v.connected)
    var mem by remember { mutableStateOf(prefs.shareMemory) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("Share what I ask Jester to remember", Modifier.weight(1f), fontSize = 14.sp)
        Switch(mem, { mem = it; prefs.shareMemory = it })
    }
    var approve by remember { mutableStateOf(prefs.approveElsewhere) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("I can approve this phone's steps with a click on the computer", Modifier.weight(1f), fontSize = 14.sp)
        Switch(approve, { approve = it; prefs.approveElsewhere = it })
    }
    TextButton(onClick = { Together.forget() }) { Text("Forget ${v.computer}", color = MaterialTheme.colorScheme.error) }
}

/** Share → Your computer. */
class ShareActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val computer = Together.view.value.computer
        if (computer == null) {
            Toast.makeText(this, "Connect your computer first", Toast.LENGTH_LONG).show()
            startActivity(Intent(this, MainActivity::class.java).putExtra(Together.EXTRA_SCREEN, "computer").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return finish()
        }
        setContent {
            JesterTheme {
                Box(Modifier.fillMaxSize().navigationBarsPadding().padding(20.dp), contentAlignment = Alignment.BottomCenter) {
                    Card { Text("Sending to $computer…", fontSize = 16.sp) }
                }
            }
        }
        if (savedInstanceState != null) return
        val uris = if (intent.action == Intent.ACTION_SEND_MULTIPLE) IntentCompat.getParcelableArrayListExtra(intent, Intent.EXTRA_STREAM, Uri::class.java).orEmpty()
            else listOfNotNull(IntentCompat.getParcelableExtra(intent, Intent.EXTRA_STREAM, Uri::class.java))
        val text = intent.getStringExtra(Intent.EXTRA_TEXT)
        thread(name = "jester-share") {
            val n = runCatching { Together.files(uris, text) }.getOrDefault(0)
            runOnUiThread {
                Toast.makeText(this, when {
                    n == 0 -> "Jester couldn't read that"
                    Together.view.value.connected -> "On its way to $computer"
                    else -> "It goes to $computer as soon as it is connected"
                }, Toast.LENGTH_LONG).show()
                finish()
            }
        }
    }
}
