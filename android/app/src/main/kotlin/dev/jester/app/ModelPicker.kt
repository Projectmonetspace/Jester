package dev.jester.app

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.Picks
import dev.jester.agent.Redact
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.Locale
import java.util.concurrent.TimeUnit

private val http: OkHttpClient by lazy { OkHttpClient.Builder().callTimeout(25, TimeUnit.SECONDS).build() }

/** Which key a pasted value is, from its prefix. */
fun detectKey(v: String): String? = when {
    v.startsWith("sk-or-") -> "OPENROUTER_API_KEY"
    v.startsWith("AIza") -> "GEMINI_API_KEY"
    v.startsWith("gsk_") -> "GROQ_API_KEY"
    else -> null
}

/** Save a chosen OpenRouter model. Choosing the profile's own default clears the override. */
fun applyModel(prefs: Prefs, id: String, hasCredits: Boolean) {
    val roles = Picks.rolesFor(id, hasCredits = hasCredits)
    val profile = Picks.profileChain().firstOrNull()?.let { Picks.rolesFor(it).getValue("planner") }
    val planner = roles.getValue("planner")
    prefs.plannerChain = if (planner == profile) "" else planner.joinToString(", ")
    prefs.grounderChain = roles["grounder"]?.joinToString(", ") ?: ""
}

/** The OpenRouter model at the front of the planner chain now (custom chain or the profile's). */
fun modelInUse(prefs: Prefs): String? {
    val custom = prefs.plannerChain.split(",").map { it.trim() }.firstOrNull { ":" in it }
    val ref = custom ?: Picks.profileChain().firstOrNull()?.let { "openrouter:$it" }
    return ref?.takeIf { it.startsWith("openrouter:") }?.substringAfter(":")
}

/**
 * Paste a key. An OpenRouter key is checked first and saved only if OpenRouter accepts it; the model list then
 * appears below. A Gemini key sets Gemini's free tier for everything.
 */
@Composable
fun KeyAndModels() {
    val app = JesterApp.instance
    val keys = app.keys
    val prefs = app.prefs
    val scope = rememberCoroutineScope()
    var value by rememberSaveable { mutableStateOf("") }
    var message by remember { mutableStateOf<Pair<String, Boolean>?>(null) }   // text, isError
    var busy by remember { mutableStateOf(false) }
    var keyVersion by remember { mutableIntStateOf(0) }

    Spacer(Modifier.height(8.dp))
    OutlinedTextField(value, { value = it.trim() }, singleLine = true, visualTransformation = PasswordVisualTransformation(),
        label = { Text(keys.hint("OPENROUTER_API_KEY")?.let { "OpenRouter key saved ($it)" } ?: "OpenRouter (sk-or-…) or Gemini (AIza…) key") },
        modifier = Modifier.fillMaxWidth())
    Row(verticalAlignment = Alignment.CenterVertically) {
        Button(enabled = value.isNotBlank() && !busy, onClick = {
            val v = value
            when (val name = detectKey(v)) {
                "OPENROUTER_API_KEY" -> {
                    busy = true; message = "Checking the key…" to false
                    scope.launch {
                        val info = withContext(Dispatchers.IO) { Picks.keyInfo(v, http) }
                        busy = false
                        if (!info.ok) { message = info.error to true; return@launch }
                        keys.set(name, v); value = ""; keyVersion++
                        message = "Key saved. Loading models…" to false
                    }
                }
                "GEMINI_API_KEY" -> {
                    busy = true; message = "Checking the key…" to false
                    scope.launch {
                        val ok = withContext(Dispatchers.IO) { geminiKeyWorks(v) }
                        busy = false
                        if (ok != null) { message = ok to true; return@launch }
                        keys.set(name, v); value = ""
                        if (!keys.has("OPENROUTER_API_KEY")) {
                            prefs.plannerChain = "gemini:@free-flash"; prefs.grounderChain = "gemini:@free-flash"
                            message = "Saved. Jester will use Gemini Flash on the free tier for everything." to false
                        } else message = "Gemini key saved, as the last fallback." to false
                    }
                }
                null -> message = "That doesn't look like an OpenRouter key (sk-or-…) or a Gemini key (AIza…)." to true
                else -> { keys.set(name, v); value = ""; message = "Saved $name." to false }
            }
        }) { Text("Save key") }
        Spacer(Modifier.width(12.dp))
        message?.let { (t, err) -> Text(t, fontSize = 13.sp, color = if (err) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.secondary) }
    }
    if (keys.has("OPENROUTER_API_KEY")) ModelPicker(keyVersion) { message = null }
}

private fun geminiKeyWorks(key: String): String? = try {
    http.newCall(Request.Builder().url("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1")
        .header("x-goog-api-key", key).build()).execute().use { r ->
        if (r.code in listOf(400, 401, 403)) "Google rejected this key. Copy it again from aistudio.google.com/apikey." else null
    }
} catch (e: Exception) { "Couldn't reach Google (${e.javaClass.simpleName})." }

/** Suggestions from OpenRouter's live list; Jester picks one, the user can choose another. */
@Composable
fun ModelPicker(keyVersion: Int = 0, onLoaded: () -> Unit = {}) {
    val app = JesterApp.instance
    val prefs = app.prefs
    val key = app.keys.get("OPENROUTER_API_KEY") ?: return
    var models by remember { mutableStateOf<List<Map<String, Any?>>>(emptyList()) }
    var suggestions by remember { mutableStateOf<List<Picks.Suggestion>>(emptyList()) }
    var latency by remember { mutableStateOf<Map<String, Double?>>(emptyMap()) }
    var hasCredits by remember { mutableStateOf(true) }
    var status by remember { mutableStateOf("Loading models…") }
    var inUse by remember { mutableStateOf(modelInUse(prefs)) }
    val scope = rememberCoroutineScope()

    suspend fun time(list: List<Map<String, Any?>>) {
        val ids = Picks.candidates(Picks.suggest(list), models = list)
        status = "Measuring speed: one tiny request to each of ${ids.size} models…"
        latency = withContext(Dispatchers.IO) { Picks.measure(key, ids, http) }
        suggestions = Picks.suggest(list, latency = latency)
        val fast = suggestions.firstOrNull { "fastest" in it.labels }
        status = fast?.let { "Fastest on your connection: ${it.name} (" + String.format(Locale.US, "%.2f", it.latencyS) + " s). Tap a model to use it." }
            ?: "No model answered the speed test. Check your OpenRouter credits."
    }

    LaunchedEffect(keyVersion) {
        try {
            val info = withContext(Dispatchers.IO) { Picks.keyInfo(key, http) }
            if (!info.ok) { status = info.error; return@LaunchedEffect }
            hasCredits = info.hasCredits
            val list = withContext(Dispatchers.IO) { Picks.fetchModels(http) }
            models = list
            suggestions = Picks.suggest(list)
            onLoaded()
            val current = if (prefs.plannerChain.isEmpty()) null else modelInUse(prefs)  // null: never chosen
            val keep = current != null && current in suggestions.map { it.id } && (hasCredits || current.endsWith(":free"))
            if (!keep) Picks.defaultChoice(suggestions, hasCredits)?.let { applyModel(prefs, it, hasCredits) }
            inUse = modelInUse(prefs)
            if (!hasCredits) status = "This OpenRouter account has no credits, so Jester chose a free model (daily request limit). Add credits at openrouter.ai/credits for the others."
            time(list)
        } catch (e: Exception) {
            status = Redact.apply("Couldn't load models: ${e.message ?: e.javaClass.simpleName}")
        }
    }

    Spacer(Modifier.height(10.dp))
    Text(status, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    suggestions.forEach { s ->
        val selected = s.id == inUse
        Row(Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(12.dp))
            .background(if (selected) MaterialTheme.colorScheme.primary.copy(alpha = 0.14f) else MaterialTheme.colorScheme.surfaceVariant)
            .clickable { applyModel(prefs, s.id, hasCredits); inUse = modelInUse(prefs); status = "Jester will use ${s.name}." }
            .padding(horizontal = 6.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            RadioButton(selected, { applyModel(prefs, s.id, hasCredits); inUse = modelInUse(prefs); status = "Jester will use ${s.name}." })
            Column(Modifier.weight(1f)) {
                Text(s.labels.joinToString(" · ") { it.replaceFirstChar(Char::uppercase) } + if (selected) "  ✓ in use" else "",
                    fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Text(s.name, fontSize = 14.sp)
                val cost = if (s.free) "free (daily limit)" else s.costTask?.let { "from $" + String.format(Locale.US, "%.4f", it) + " per 20-step task" } ?: "price unknown"
                val speed = s.latencyS?.let { " · " + String.format(Locale.US, "%.2f", it) + " s reply" } ?: if (s.id in latency) " · no answer" else ""
                Text(cost + speed, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    if (suggestions.isNotEmpty()) {
        TextButton(onClick = { scope.launch { time(models) } }) { Text("Measure speed again") }
        Text("Cost is an estimate at OpenRouter's lowest listed price; speed is measured on your key (a tiny request to each model, well under a cent in total).",
            fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
