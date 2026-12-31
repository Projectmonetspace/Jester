package dev.jester.app

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.History
import dev.jester.agent.JesterSettings
import dev.jester.agent.TaskResult
import java.io.File
import java.text.DateFormat
import java.util.Date
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow

/** What you asked and the answers, in filesDir/history.json (encrypted). Off until you choose how long to keep it. */
internal object Asked {
    /** Goes up with every change, whoever made it. */
    val changes = MutableStateFlow(0)

    fun history() = JesterApp.instance.run { History(File(filesDir, "history.json"), prefs.num("log.conversation_days").toInt()) }

    /** A task ended. Never a reason to fail. */
    fun keep(words: String, res: TaskResult) {
        if (JesterApp.instance.prefs.num("log.conversation_days") <= 0) return
        runCatching { history().add(words, res.summary, res.success, Together.myName()) }
        changed()
    }

    fun delete(id: String) = history().delete(setOf(id)).also { changed() }
    fun clear() = history().clear().also { changed() }

    /** You chose how long: what is older goes now. */
    fun prune() { runCatching { history().prune() }; changed() }

    /** From the computer. */
    fun merge(msg: Map<String, Any?>): Boolean =
        history().merge(msg, goneOnly = !JesterApp.instance.prefs.on("devices.share_history")).also { if (it) changes.value++ }

    private fun changed() { changes.value++; Together.historyChanged() }
}

private const val SHOWN = 100            // more are found by searching

@Composable
internal fun HistoryScreen(onBack: () -> Unit) {
    val prefs = JesterApp.instance.prefs
    val context = LocalContext.current
    val computer = Together.view.collectAsState().value.computer
    val changes by Asked.changes.collectAsState()
    var days by remember { mutableIntStateOf(prefs.num("log.conversation_days").toInt()) }
    var share by remember { mutableStateOf(prefs.on("devices.share_history")) }
    var words by remember { mutableStateOf("") }
    var open by remember { mutableStateOf("") }
    var told by remember { mutableStateOf("") }
    val all = remember(changes, days) { Asked.history() }
    val found = remember(all, words) { all.find(words) }
    val goes = if (computer == null) "" else " It goes on $computer too, as soon as it is connected."
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { uri ->
        if (uri != null) told = if (runCatching { context.contentResolver.openOutputStream(uri)!!.use { it.write(Asked.history().text().toByteArray()) } }.isSuccess)
            "Saved. That file isn't encrypted, and deleting here doesn't change it." else "Couldn't save it there."
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack) { Text("← Back") }
            Text("History", fontSize = 22.sp, fontWeight = FontWeight.Medium)
        }
        Note("What you asked and what Jester answered, for as long as you say. It stays on your devices, encrypted, and no model reads it. What looks like a password, a code or a card number is left out.")
        Section("Keep for")
        Chips(JesterSettings.find("log.conversation_days")["options"], { (it as? Number)?.toInt() == days }) {
            prefs.put("log.conversation_days", it); days = (it as Number).toInt(); told = ""
        }
        if (computer != null) Row(Modifier.padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Share it with $computer", fontSize = 14.sp)
                Note("Turn it on there too. What you delete goes on both, also when this is off.")
            }
            Switch(share, { share = it; prefs.put("devices.share_history", it) })
        }
        if (days == 0) { Note("Nothing is kept."); return@Column }
        Spacer(Modifier.height(12.dp))
        if (all.entries.isEmpty()) Note("Nothing yet. Your next task shows up here.")
        else {
            OutlinedTextField(words, { words = it }, Modifier.fillMaxWidth(), singleLine = true, label = { Text("Search") })
            Spacer(Modifier.height(8.dp))
            if (found.isEmpty()) Note("Nothing with these words.")
            found.take(SHOWN).forEach { e ->
                Column(Modifier.fillMaxWidth().clickable { open = if (open == e.id) "" else e.id }.heightIn(min = 48.dp).padding(vertical = 8.dp)) {
                    Text(e.you, fontSize = 15.sp, maxLines = if (open == e.id) Int.MAX_VALUE else 2)
                    Text(DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date((e.at * 1000).toLong())) +
                        (if (e.where.isEmpty()) "" else " · ${e.where}") + (if (e.ok) "" else " · didn't finish"),
                        fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (open == e.id) {
                        SelectionContainer { Text(e.reply.ifEmpty { "(no words)" }, Modifier.padding(top = 6.dp), fontSize = 14.sp) }
                        TextButton(onClick = { told = if (Asked.delete(e.id)) "Deleted.$goes" else "Couldn't delete it."; open = "" }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
                    }
                }
            }
            if (found.size > SHOWN) Note("The newest $SHOWN of ${found.size}. Search for older ones.")
        }
        if (told.isNotEmpty()) Note(told)
        if (all.entries.isNotEmpty()) Row {
            var sure by remember { mutableStateOf(false) }
            LaunchedEffect(sure) { if (sure) { delay(5000); sure = false } }
            TextButton(onClick = { if (sure) { told = if (Asked.clear()) "All of it is deleted.$goes" else "Couldn't delete it."; sure = false } else sure = true }) {
                Text(if (sure) "Tap again to delete all" else "Delete all", color = MaterialTheme.colorScheme.error)
            }
            TextButton(onClick = { save.launch("jester-history.txt") }) { Text("Export") }
        }
    }
}
