package dev.jester.app

import android.app.KeyguardManager
import android.os.SystemClock
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.compose.ui.platform.LocalContext
import dev.jester.agent.str
import java.util.UUID
import kotlinx.coroutines.delay

/** Only open while the review dialog is visible. Main thread. Nothing queued for reconnect. */
internal class SharedConversation(private val send: (Map<String, Any?>) -> Boolean) {
    private val key = UUID.randomUUID().toString().replace("-", "")
    private var other = ""
    private var received = 0L
    private val end = SystemClock.elapsedRealtime() + 900_000L
    var open by mutableStateOf(true); private set
    var ready by mutableStateOf(false); private set
    var sent by mutableStateOf(0L); private set
    var entries by mutableStateOf(emptyList<String>()); private set

    private fun emit(op: String, vararg extra: Pair<String, Any?>) =
        send(mapOf("t" to "conversation", "op" to op, "key" to key, "to" to other, *extra))

    fun begin() { if (open && !emit("hello")) close(false) }

    fun close(tell: Boolean = true) {
        if (open && ready && tell) emit("close")
        open = false
        ready = false
        other = ""
        entries = emptyList()
        sent = 0
        received = 0
    }

    fun active(): Boolean {
        if (SystemClock.elapsedRealtime() >= end) close()
        return open
    }

    fun share(text: String): Boolean {
        if (!active() || !ready || sent >= 5 || !valid(text)) return false
        if (!emit("entry", "n" to sent + 1, "text" to text)) { close(false); return false }
        sent++
        entries = entries + "Phone\n$text"
        return true
    }

    fun receive(msg: Map<String, Any?>) {
        val from = msg.str("key")
        if (!active() || !KEY.matches(from) || (ready && from != other)) return
        if (msg["op"] == "hello") {
            other = from
            ready = true
            if (!emit("ready")) close(false)
            return
        }
        if (msg["to"] != key) return
        when (msg["op"]) {
            "ready" -> { other = from; ready = true }
            "close" -> if (from == other) close(false)
            "entry" -> if (from == other && received < 5 && msg["n"] == received + 1) {
                val text = msg["text"] as? String ?: return
                if (valid(text)) {
                    entries = entries + "Computer\n$text"
                    received++
                }
            }
        }
    }

    companion object {
        private val KEY = Regex("[0-9a-f]{32}")
        private val hidden = Regex("[\\p{C}\\p{Z}&&[^ \\n]]")
        fun valid(text: String) = text.length <= 4000 && text.isNotBlank() && !hidden.containsMatchIn(text)
            && text.toByteArray().size <= 4000
    }
}

@Composable
internal fun ConversationButton(connected: Boolean) {
    var session by remember { mutableStateOf<SharedConversation?>(null) }
    TextButton(enabled = connected && session == null, onClick = { session = Together.openConversation() }) {
        Text("Shared conversation")
    }
    val current = session ?: return
    fun clear() { Together.clearConversation(current); session = null }
    val activity = LocalContext.current as MainActivity
    val lock = remember { activity.getSystemService(KeyguardManager::class.java) }
    fun available() = connected && lock != null && !lock.isKeyguardLocked && !TaskRunner.isRunning
    DisposableEffect(current) {
        val observer = LifecycleEventObserver { _, e -> if (e == Lifecycle.Event.ON_STOP) clear() }
        activity.lifecycle.addObserver(observer)
        onDispose {
            activity.lifecycle.removeObserver(observer)
            Together.clearConversation(current)
        }
    }
    LaunchedEffect(current, connected, current.open) {
        while (available() && current.active()) delay(500)
        clear()
    }
    if (!current.open || !available()) return
    Dialog(onDismissRequest = { clear() }, properties = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn)) {
        var draft by remember(current) { mutableStateOf("") }
        androidx.compose.material3.Surface {
            Column(Modifier.verticalScroll(rememberScrollState()).padding(16.dp)) {
                TextButton(onClick = { clear() }) { Text("Close and clear") }
                Section("Shared conversation")
                Note(if (current.ready) "Connected · ${current.sent}/5 sent"
                     else "Open Tools → Phone → Shared conversation on the paired computer.")
                Note("Review the text before sending. Nothing runs automatically. Select text to copy. Both views clear on close, disconnect or after 15 minutes. Copies and original task logs are separate.")
                SelectionContainer { Text(current.entries.joinToString("\n\n")) }
                OutlinedTextField(draft, { draft = it.take(4000) }, Modifier.fillMaxWidth(),
                    label = { Text("Review before sharing") })
                if (draft.isNotEmpty() && !SharedConversation.valid(draft)) Note("Use up to 4,000 UTF-8 bytes of printable text.")
                TextButton(enabled = draft.isEmpty() && TaskRunner.reviewable,
                    onClick = { draft = TaskRunner.reviewExchange() }) { Text("Load last exchange") }
                Button(enabled = current.ready && current.sent < 5 && SharedConversation.valid(draft),
                    onClick = { if (available() && current.share(draft)) draft = "" }) { Text("Send to computer") }
            }
        }
    }
}
