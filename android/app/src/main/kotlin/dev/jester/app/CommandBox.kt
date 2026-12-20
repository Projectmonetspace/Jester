package dev.jester.app

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat

/** Task entry: text, Do it / Show me, and push-to-talk. Shared by the home screen and the quick sheet. */
@Composable
fun CommandBox(
    placeholder: String = "What should I do?",
    showModeToggle: Boolean = true,
    initial: String = "",
    focus: FocusRequester? = null,
    onSubmit: (text: String, mode: String) -> Unit,
) {
    val context = LocalContext.current
    val prefs = JesterApp.instance.prefs
    var text by rememberSaveable { mutableStateOf(initial) }
    var showMe by rememberSaveable { mutableStateOf(prefs.showMode) }
    var listening by remember { mutableStateOf(false) }
    var voiceNote by remember { mutableStateOf("") }
    val voice = remember { mutableStateOf<Voice?>(null) }
    DisposableEffect(Unit) { onDispose { voice.value?.cancel(); ListenService.muted = false } }

    fun submit() {
        val t = text.trim()
        if (t.isEmpty()) return
        prefs.showMode = showMe
        onSubmit(t, if (showMe) "point" else "act")
        text = ""
    }

    fun startVoice() {
        val v = Voice.create(context)
        voice.value = v
        ListenService.muted = true  // push-to-talk has the microphone
        listening = true
        voiceNote = "Listening…"
        v.start(onPartial = { voiceNote = it; if (it != "Listening…" && it != "Transcribing…") text = it },
            onFinal = { listening = false; ListenService.muted = false; voiceNote = ""; if (it.isNotEmpty()) { text = it; submit() } },
            onError = { listening = false; ListenService.muted = false; voiceNote = it })
    }

    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) startVoice() else voiceNote = "Voice needs the microphone permission"
    }

    Column(Modifier.fillMaxWidth()) {
        OutlinedTextField(
            value = text, onValueChange = { text = it },
            placeholder = { Text(placeholder) },
            modifier = Modifier.fillMaxWidth().let { m -> focus?.let { m.focusRequester(it) } ?: m },
            shape = RoundedCornerShape(20.dp), maxLines = 4,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
            keyboardActions = KeyboardActions(onGo = { submit() }),
        )
        Spacer(Modifier.height(10.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (showModeToggle) {
                Segmented(listOf("Do it", "Show me"), if (showMe) 1 else 0) { showMe = it == 1 }
                Spacer(Modifier.width(8.dp))
            }
            Spacer(Modifier.weight(1f))
            val micColor = if (listening) JColors.stateColor("listening") else MaterialTheme.colorScheme.surfaceVariant
            Box(Modifier.size(48.dp).clip(CircleShape).background(micColor).clickable {
                when {
                    listening -> { voice.value?.stop() }
                    ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED -> startVoice()
                    else -> askMic.launch(Manifest.permission.RECORD_AUDIO)
                }
            }, contentAlignment = Alignment.Center) {
                Text(if (listening) "■" else "🎙", fontSize = 18.sp, color = if (listening) Color.White else MaterialTheme.colorScheme.onSurface)
            }
            Spacer(Modifier.width(8.dp))
            Button(onClick = { submit() }, enabled = text.isNotBlank(), shape = RoundedCornerShape(24.dp)) {
                Text("Go", fontWeight = FontWeight.SemiBold)
            }
        }
        if (voiceNote.isNotEmpty()) Text(voiceNote, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
    }
}

@Composable
fun Segmented(options: List<String>, selected: Int, onSelect: (Int) -> Unit) {
    Row(Modifier.clip(RoundedCornerShape(22.dp)).background(MaterialTheme.colorScheme.surfaceVariant).padding(3.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp)) {
        options.forEachIndexed { i, label ->
            val on = i == selected
            Box(Modifier.clip(RoundedCornerShape(19.dp)).background(if (on) MaterialTheme.colorScheme.primary else Color.Transparent)
                .clickable { onSelect(i) }.padding(horizontal = 14.dp, vertical = 8.dp)) {
                Text(label, fontSize = 14.sp, fontWeight = FontWeight.Medium,
                    color = if (on) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

/** Jester's mark: three juggling balls. */
@Composable
fun Mark(size: Int = 44) {
    Row(horizontalArrangement = Arrangement.spacedBy((size / 10).dp), verticalAlignment = Alignment.Bottom) {
        JColors.balls.forEachIndexed { i, c ->
            Box(Modifier.padding(bottom = if (i == 1) (size / 3).dp else 0.dp).size((size / 3).dp).background(c, CircleShape))
        }
    }
}
