package dev.jester.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import dev.jester.agent.TaskHistory
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
internal fun TaskLogs() {
    var show by remember { mutableStateOf(false) }
    TextButton(onClick = { show = true }) { Text("Task logs") }
    if (!show) return
    val root = remember { File(JesterApp.instance.filesDir, "logs") }
    val recent by produceState<List<File>?>(null) { value = withContext(Dispatchers.IO) { TaskHistory.recent(root) } }
    var selected by remember { mutableStateOf<File?>(null) }
    AlertDialog(onDismissRequest = { show = false }, title = { Text("Recent task logs") },
        text = {
            val file = selected
            key(file) {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    if (file != null) {
                        val details by produceState("Reading task…", file) {
                            value = withContext(Dispatchers.IO) { TaskHistory.summary(file) }
                        }
                        SelectionContainer { Text(details) }
                    } else if (recent == null) Note("Loading…")
                    else if (recent.orEmpty().isEmpty()) Note("No saved tasks. Check task logging in Settings.")
                    else {
                        Note("Newest first. Select a task to see its steps and models on this phone.")
                        recent.orEmpty().forEach { item ->
                            TextButton(onClick = { selected = item }) { Text(item.name) }
                        }
                    }
                }
            }
        }, dismissButton = {
            if (selected != null) TextButton(onClick = { selected = null }) { Text("Back") }
        }, confirmButton = { TextButton(onClick = { show = false }) { Text("Done") } })
}
