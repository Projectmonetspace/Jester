package dev.jester.app

import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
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
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/**
 * The quick sheet over whatever app is open: start a task, tell a running task something new (steering), or
 * answer a question Jester asked. Frosted with cross-window blur where the phone supports it (Android 12+).
 */
class CommandActivity : ComponentActivity() {
    private var answered = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 31 && windowManager.isCrossWindowBlurEnabled) {
            window.addFlags(WindowManager.LayoutParams.FLAG_BLUR_BEHIND)
            window.attributes = window.attributes.apply { blurBehindRadius = 48 }
            window.setDimAmount(0.25f)
        }
        val question = intent.getStringExtra(EXTRA_QUESTION)
        setContent {
            // Answered by voice (hands-free): the question is gone, so close the sheet.
            val pending by TaskRunner.pending.collectAsState()
            var seen by remember { mutableStateOf(false) }
            LaunchedEffect(pending) {
                if (pending is Pending.Question) seen = true
                else if (question != null && seen) { answered = true; finish() }
            }
            JesterTheme {
                Sheet(question, onDismiss = { finish() }) { text, mode ->
                    when {
                        question != null -> { answered = true; TaskRunner.reply(text) }
                        TaskRunner.isRunning -> TaskRunner.submit(this, text)      // also "continue this on my computer"
                        else -> TaskRunner.start(this, text, mode)?.let { err -> android.widget.Toast.makeText(this, err, android.widget.Toast.LENGTH_LONG).show() }
                    }
                    finish()
                }
            }
        }
    }

    override fun onDestroy() {
        // Closing the sheet without answering a question means "no answer": the task stops waiting.
        if (intent.getStringExtra(EXTRA_QUESTION) != null && !answered && isFinishing) TaskRunner.reply(null)
        super.onDestroy()
    }

    companion object { const val EXTRA_QUESTION = "question" }
}

@androidx.compose.runtime.Composable
private fun Sheet(question: String?, onDismiss: () -> Unit, onSubmit: (String, String) -> Unit) {
    val focus = remember { FocusRequester() }
    var ready by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() }; ready = true }
    val running = TaskRunner.isRunning && question == null
    Box(Modifier.fillMaxSize().clickable(remember { MutableInteractionSource() }, null) { onDismiss() }, contentAlignment = Alignment.BottomCenter) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 28.dp, topEnd = 28.dp))
            .background(JColors.surface)
            .clickable(remember { MutableInteractionSource() }, null) {}
            .navigationBarsPadding().imePadding().padding(20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Mark(28)
                Spacer(Modifier.width(10.dp))
                Text(when { question != null -> "Jester asks"; running -> "Tell Jester"; else -> "Jester" }, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
            }
            Spacer(Modifier.height(10.dp))
            if (question != null) {
                Text(question, fontSize = 16.sp, modifier = Modifier.padding(bottom = 10.dp))
            } else if (running) {
                Text("Jester is working. Anything you add here reaches it on its next step.", fontSize = 13.sp,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(bottom = 10.dp))
            }
            CommandBox(placeholder = when { question != null -> "Your answer"; running -> "e.g. use my work account"; else -> "What should I do?" },
                showModeToggle = question == null && !running, focus = focus, onSubmit = onSubmit)
            if (running) Row(Modifier.padding(top = 8.dp).clip(RoundedCornerShape(24.dp)).clickable(role = Role.Button) { TaskRunner.stop(); onDismiss() }
                .heightIn(min = 48.dp).padding(horizontal = 12.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                Box(Modifier.size(10.dp).background(JColors.bad, RoundedCornerShape(2.dp)))
                Text("Stop the task", fontWeight = FontWeight.Medium)
            }
        }
    }
}
