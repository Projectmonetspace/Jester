package dev.jester.app

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.AgentConfig
import dev.jester.agent.JesterSettings
import dev.jester.agent.Prompts
import dev.jester.agent.SettingError
import dev.jester.agent.asList
import dev.jester.agent.asMap
import dev.jester.agent.num
import dev.jester.agent.str
import java.io.File
import kotlinx.coroutines.delay

/**
 * Settings: the same pages as on the desktop. The rows come from spec/settings.json (JesterSettings), with the phone's own
 * words and ranges. A change is saved when you make it, as in Android's settings; what can't be used says why and isn't.
 */
@Composable
internal fun SettingsScreen(start: String = "", onBack: () -> Unit) {
    var page by rememberSaveable { mutableStateOf(start) }
    var search by rememberSaveable { mutableStateOf("") }
    BackHandler(page.isNotEmpty()) { page = "" }
    val info = JesterSettings.pages.filter { it.str("id") != "shortcuts" } + mapOf("id" to "about", "title" to "About Jester", "line" to "")
    Column(Modifier.fillMaxSize().verticalScroll(key(page) { rememberScrollState() }).padding(20.dp)) {
        val here = info.firstOrNull { it.str("id") == page }
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { if (page.isEmpty()) onBack() else page = "" }) { Text("← Back") }
            Text(here?.str("title") ?: "Settings", fontSize = 22.sp, fontWeight = FontWeight.Medium)
        }
        if (here == null) {
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(search, { search = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                placeholder = { Text("Search settings") }, leadingIcon = { Sign(Icons.search, JColors.nav, 18.dp) })
            Spacer(Modifier.height(12.dp))
            if (search.isNotBlank()) Found(search, info) else info.forEach { p -> PageRow(p) { page = p.str("id") } }
        } else {
            here.str("line").takeIf { it.isNotEmpty() && page !in setOf("models", "providers") }?.let { Note(it) }
            when (page) {
                "models" -> ModelsSettings()
                "providers" -> ProvidersSettings()
                "voice" -> { VoiceSettings(); Rows(page) }
                "behaviour" -> { Rows(page); SkillsAndSchedules() }
                "privacy" -> { WhereItGoes(); Rows(page); RemoveSettings() }
                "safety" -> { AlwaysOn(); Rows(page) }
                "about" -> About()
                else -> Rows(page)
            }
        }
        Spacer(Modifier.height(40.dp))
    }
}

@Composable
private fun PageRow(p: Map<String, Any?>, open: () -> Unit) {
    val icon = when (p.str("id")) { "models" -> Icons.brain; "providers" -> Icons.key; "voice" -> Icons.mic; "behaviour" -> Icons.sliders
        "appearance" -> Icons.palette; "privacy" -> Icons.eye; "safety" -> Icons.shield; "advanced" -> Icons.tune; else -> Icons.info }
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).clickable(role = Role.Button, onClick = open).heightIn(min = 60.dp).padding(horizontal = 8.dp, vertical = 8.dp),
        Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Sign(icon, JColors.nav, 20.dp)
        Column(Modifier.weight(1f)) {
            Text(p.str("title"), fontSize = 16.sp, fontWeight = FontWeight.Medium)
            p.str("line").takeIf { it.isNotEmpty() }?.let { Text(it, fontSize = 13.sp, color = JColors.support) }
        }
        Sign(Icons.next, JColors.muted, 18.dp)
    }
}

/** Settings with all these words, wherever they are: they can be changed right here. */
@Composable
private fun Found(search: String, info: List<Map<String, Any?>>) {
    val words = search.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }
    val titles = info.associate { it.str("id") to it.str("title") }
    val hits = JesterSettings.all.filter { s -> "${s.str("label")} ${s.str("help")} ${s.str("group")} ${titles[s.str("page")]}".lowercase().let { t -> words.all { it in t } } }
    if (hits.isEmpty()) Note("No setting has these words. Models and keys are on their own pages.")
    hits.forEach { key(it.str("key")) { SettingRow(it, titles[it.str("page")]) } }
}

@Composable
private fun Rows(page: String) {
    var more by rememberSaveable { mutableStateOf(false) }
    val mine = JesterSettings.all.filter { it.str("page") == page }
    @Composable fun groups(items: List<Map<String, Any?>>) = items.groupBy { it.str("group") }.forEach { (g, rows) ->
        if (g.isNotEmpty()) Section(g)
        rows.forEach { key(it.str("key")) { SettingRow(it) } }
    }
    groups(mine.filter { it["advanced"] != true })
    val adv = mine.filter { it["advanced"] == true }
    if (adv.isNotEmpty()) {
        TextButton(onClick = { more = !more }) { Text(if (more) "Hide advanced settings" else "Show advanced settings") }
        if (more) groups(adv)
    }
}

// ---------------------------------------------------------------- one setting

@Composable
internal fun SettingRow(s: Map<String, Any?>, page: String? = null) {
    val prefs = JesterApp.instance.prefs
    val context = LocalContext.current
    val name = s.str("key")
    var v by remember { mutableStateOf(prefs.value(name)) }
    var wrong by remember { mutableStateOf("") }
    var again by remember { mutableIntStateOf(0) }           // the fields start over after a reset
    fun put(x: Any?) {
        try {
            prefs.put(name, x); wrong = ""; v = prefs.value(name)
            if (name.startsWith("voice.")) ListenService.restartSoon(context)
        } catch (e: SettingError) { wrong = e.message ?: "" }
    }
    fun same(a: Any?, b: Any?) = if (a is Number && b is Number) a.toDouble() == b.toDouble() else a == b
    val changed = !same(v, s["default"])
    val type = s.str("type")
    val beside = type == "bool"
    Column(Modifier.fillMaxWidth().padding(vertical = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(if (beside) Modifier.weight(1f).toggleable(v == true, role = Role.Switch) { put(it) } else Modifier.weight(1f)) {
                Text(s.str("label"), fontSize = 16.sp, fontWeight = FontWeight.Medium)
                val help = listOfNotNull(page, s.str("help").ifEmpty { null }).joinToString("  ·  ")
                if (help.isNotEmpty()) Text(help, Modifier.padding(end = 12.dp), fontSize = 13.sp, lineHeight = 18.sp, color = JColors.support)
                if (changed) Text("●  Changed", fontSize = 12.sp, color = JColors.support, modifier = Modifier.padding(top = 2.dp))
            }
            if (changed) IconButton(Icons.reset, "${s.str("label")}: back to the default") { put(s["default"]); again++ }
            if (beside) Switch(v == true, { put(it) }, Modifier.semantics { contentDescription = s.str("label") })
        }
        key(again) {
            when (type) {
                "bool" -> {}
                "int", "number" -> { Spacer(Modifier.height(8.dp)); NumberField(s, v, ::put) }
                "choice" -> { Spacer(Modifier.height(8.dp)); Chips(s["options"], { it == v }) { put(it) } }
                "multi" -> { Spacer(Modifier.height(8.dp)); Chips(s["options"], { it in v.asList().orEmpty() }, many = true) { x ->
                    val now = v.asList().orEmpty(); put(if (x in now) now - x else now + x) } }
                "map" -> s["options"].asList().orEmpty().mapNotNull { it.asList() }.forEach { (k, label) ->
                    Row(Modifier.fillMaxWidth().padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(label.toString(), Modifier.weight(1f), fontSize = 14.sp)
                        val now = v.asMap().orEmpty()
                        Chips(s["values"], { it == now[k.toString()] }, name = label.toString()) { put(now + (k.toString() to it)) }
                    }
                }
                else -> WordsField(s, v, ::put)
            }
        }
        if (wrong.isNotEmpty()) Text(wrong, Modifier.padding(top = 4.dp), color = JColors.bad, fontSize = 13.sp)
    }
    HorizontalDivider(color = JColors.line)
}

@Composable
internal fun IconButton(icon: androidx.compose.ui.graphics.vector.ImageVector, label: String, onClick: () -> Unit) =
    Box(Modifier.size(48.dp).clip(RoundedCornerShape(24.dp)).clickable(role = Role.Button, onClick = onClick), Alignment.Center) { Sign(icon, JColors.nav, 18.dp, label) }

/** Choices side by side: the chosen one brighter, with a white border and a tick. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Chips(options: Any?, on: (Any?) -> Boolean, many: Boolean = false, name: String = "", pick: (Any?) -> Unit) =
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        options.asList().orEmpty().mapNotNull { it.asList() }.forEach { (x, label) ->
            val yes = on(x)
            val shape = RoundedCornerShape(24.dp)
            Row(Modifier.clip(shape).background(if (yes) JColors.selected else Color.Transparent).border(1.dp, if (yes) JColors.white else JColors.border, shape)
                .then(if (many) Modifier.toggleable(yes, role = Role.Checkbox) { pick(x) } else Modifier.selectable(yes, role = Role.RadioButton) { pick(x) })
                .heightIn(min = 48.dp).padding(horizontal = 16.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
                if (yes) Sign(Icons.check, JColors.text)
                Text(label.toString(), fontSize = 14.sp, fontWeight = FontWeight.Medium, color = if (yes) JColors.text else JColors.nav,
                    modifier = if (name.isEmpty()) Modifier else Modifier.semantics { contentDescription = "$name: $label" })
            }
        }
    }

/** A number: type it, or take a step with − and +. A limit also has "No limit". */
@Composable
private fun NumberField(s: Map<String, Any?>, v: Any?, put: (Any?) -> Unit) {
    val k = s.num("scale") ?: 1.0
    val step = s.num("step") ?: 1.0
    fun text(x: Any?) = JesterSettings.show(s, x ?: s["default"])
    fun raw(t: String) = t.replace(s.str("unit"), "").replace("$", "").trim().replace(',', '.').let { n ->
        if (k == 1.0) n else n.toDoubleOrNull()?.let { (it * k).toString() } ?: n }
    var shown by remember { mutableStateOf(text(v)) }
    var typing by remember { mutableStateOf(false) }
    LaunchedEffect(shown, typing) { if (typing) { delay(600); typing = false; put(raw(shown)) } }        // when you pause, not after every digit
    DisposableEffect(Unit) { onDispose { if (typing) put(raw(shown)) } }                    // or when you leave the page
    fun go(way: Int) {
        val now = raw(shown).toDoubleOrNull() ?: (s["default"] as Number).toDouble()
        val n = Math.round(now / step)
        val on = kotlin.math.abs(n * step - now) < 1e-6
        val x = (if (on) n + way else Math.floor(now / step).toLong() + (if (way > 0) 1 else 0)) * step
        val y = Math.round(x.coerceIn(s.num("min")!!, s.num("max")!!) * 1e6) / 1e6
        typing = false; shown = text(y); put(y)
    }
    Column {
        if (s["no_limit"] != null) Row(Modifier.toggleable(v == null, role = Role.Switch) { put(if (it) null else raw(shown)) }.heightIn(min = 48.dp),
            Arrangement.spacedBy(12.dp), Alignment.CenterVertically) { Text("No limit", fontSize = 14.sp); Switch(v == null, null) }
        if (v != null) Row(Modifier.clip(RoundedCornerShape(10.dp)).background(JColors.surface).border(1.dp, JColors.border, RoundedCornerShape(10.dp)),
            verticalAlignment = Alignment.CenterVertically) {
            IconButton(Icons.minus, "Less: ${s.str("label")}") { go(-1) }
            BasicTextField(shown, { shown = it; typing = true }, Modifier.width(110.dp).semantics { contentDescription = s.str("label") }, singleLine = true,
                textStyle = LocalTextStyle.current.copy(color = JColors.text, fontSize = 15.sp, textAlign = TextAlign.Center), cursorBrush = SolidColor(JColors.white),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
            IconButton(Icons.plus, "More: ${s.str("label")}") { go(1) }
        }
    }
}

@Composable
private fun WordsField(s: Map<String, Any?>, v: Any?, put: (Any?) -> Unit) {
    val type = s.str("type")
    val many = type in setOf("multiline", "lines", "prompt")
    var text by remember { mutableStateOf(if (v is List<*>) v.joinToString(if (type == "lines") "\n" else ", ") else v.toString()) }
    var typing by remember { mutableStateOf(false) }
    LaunchedEffect(text, typing) { if (typing) { delay(600); typing = false; put(text) } }
    DisposableEffect(Unit) { onDispose { if (typing) put(text) } }
    Spacer(Modifier.height(8.dp))
    OutlinedTextField(text, { text = it; typing = true }, Modifier.fillMaxWidth().semantics { contentDescription = s.str("label") }, singleLine = !many, minLines = if (many) 3 else 1,
        maxLines = if (many) 10 else 1, placeholder = { Text(when (type) { "list" -> "Add your own, with commas"; "prompt" -> "Jester's own prompt is used"; else -> "" }) })
    if (s.str("key") == "prompts.planner") TextButton(onClick = { text = Prompts.plannerText(); put(text) }) { Text("Start from Jester's own text") }
}

// ---------------------------------------------------------------- the parts of a page that aren't rows

@Composable
private fun ModelsSettings() {
    val app = JesterApp.instance
    val prefs = app.prefs
    var profile by remember { mutableStateOf(prefs.profile) }
    var refresh by remember { mutableIntStateOf(0) }
    val listening by ListenService.active.collectAsState()
    val roles = remember(refresh, profile, listening, prefs.voiceEngine, prefs.handsFreeEngine) { rolesLine(app) }
    Text(roles, fontSize = 14.sp, fontWeight = FontWeight.Medium)
    Note("Paste a key and Jester loads OpenRouter's models and picks a planner. Tap another to switch.")
    KeyAndModels { refresh++ }

    Section("Profile")
    AgentConfig.profiles().forEach { (name, p) ->
        val use = { prefs.useProfile(name); profile = name; refresh++; Unit }
        Row(Modifier.fillMaxWidth().clickable(onClick = use).padding(vertical = 4.dp)) {
            RadioButton(selected = profile == name, onClick = use)
            Column { Text(p.asMap()?.str("title").orEmpty().ifEmpty { name }, fontWeight = FontWeight.Medium); Text(p.asMap()?.str("description") ?: "", fontSize = 13.sp, color = JColors.support) }
        }
    }

    Section("Custom planner chain")
    var chain by remember(prefs.plannerChain) { mutableStateOf(prefs.plannerChain) }
    OutlinedTextField(chain, { chain = it; prefs.plannerChain = it }, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text("openrouter:deepseek/deepseek-v4.1-flash-1214, gemini:@free-flash") })
    Note("Optional. provider:model, comma separated, tried in order. Empty uses the profile.")
}

@Composable
private fun ProvidersSettings() {
    val prefs = JesterApp.instance.prefs
    Note("One key per provider. Encrypted with the Android Keystore, kept out of backups, never logged.")
    Providers {}
    Section("Local model server")
    var local by remember { mutableStateOf(prefs.localServer) }
    OutlinedTextField(local, { local = it; prefs.localServer = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text("http://192.168.1.20:11434/v1") })
    Note("Ollama or LM Studio on your computer (same Wi-Fi). Used by the local-free profile.")
}

@Composable
private fun VoiceSettings() {
    val context = LocalContext.current
    val prefs = JesterApp.instance.prefs
    Section("Microphone button")
    var engine by remember { mutableStateOf(prefs.voiceEngine) }
    listOf("system" to "Phone's speech recogniser (on-device when available)", "groq" to "Groq Whisper (needs GROQ_API_KEY)").forEach { (v, label) ->
        Row(Modifier.fillMaxWidth().clickable { engine = v; prefs.voiceEngine = v }, verticalAlignment = Alignment.CenterVertically) {
            RadioButton(engine == v, { engine = v; prefs.voiceEngine = v }); Text(label, fontSize = 14.sp)
        }
    }

    Section("Hands-free")
    var wake by remember { mutableStateOf(prefs.wakeWord.isNotEmpty()) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text("Start with “Jester” when the pill isn't waiting for me (recommended)", Modifier.weight(1f), fontSize = 14.sp)
        Switch(wake, { on ->
            wake = on; prefs.wakeWord = if (on) "jester" else ""
            if (ListenService.active.value) { ListenService.stop(context); ListenService.start(context) }
        })
    }
    HandsFreeEngine()
    Note("A short “stop” always works, “thanks” puts the pill away, and “stop listening” turns the microphone off. " +
        "Approvals still need a tap, so a video or a call can't approve anything.")
}

@Composable
private fun SkillsAndSchedules() {
    Section("Your skills")
    Note("When a task went well, say “save this as a skill called morning music”. Then just say “morning music”. " +
        "Sending, buying and deleting still ask you every time.")
    var skills by remember { mutableStateOf(TaskRunner.skills.items) }
    skills.forEach { s ->
        val name = s["name"].toString()
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(name, fontSize = 14.sp)
                Text(s["task"].toString(), fontSize = 12.sp, maxLines = 2)
            }
            TextButton(onClick = { TaskRunner.skills.forget(name); skills = TaskRunner.skills.items }) { Text("Delete") }
        }
    }
    Section("Your schedules")
    SchedulesList()
}

/** The safety rules nobody can switch off: shown with a lock, without a control. */
@Composable
private fun AlwaysOn() {
    Section("Always on")
    Note("These protect you from mistakes and from pages that try to give Jester orders")
    Spacer(Modifier.height(4.dp))
    Card {
        JesterSettings.locked.forEachIndexed { i, r ->
            if (i > 0) HorizontalDivider(color = JColors.line)
            Row(Modifier.padding(vertical = 12.dp), Arrangement.spacedBy(14.dp), Alignment.CenterVertically) {
                Sign(Icons.lock, JColors.nav, 18.dp, "Always on")
                Column { Text(r.str("label"), fontSize = 15.sp, fontWeight = FontWeight.Medium); Text(r.str("help"), fontSize = 13.sp, color = JColors.support) }
            }
        }
    }
}

/** Who gets what, from the settings in force. */
@Composable
private fun WhereItGoes() {
    val app = JesterApp.instance
    val context = LocalContext.current
    val who = remember {
        try {
            val cfg = app.prefs.agentConfig(app.keys)
            listOf("planner", "chooser", "grounder").mapNotNull { cfg.chain(it).firstOrNull()?.first }.distinct()
                .joinToString(" and ") { if (it == "ollama") "your computer" else dev.jester.agent.KeyCheck.name(it) }.ifEmpty { "nobody: no model is chosen" }
        } catch (e: Exception) { "nobody: no model is chosen" }
    }
    Spacer(Modifier.height(8.dp))
    Card {
        for ((what, to) in listOf("Your task, and the words on your screen" to who, "What you say, hands-free" to ListenService.hearsWhere(context).long)) {
            Text(what, fontSize = 14.sp, fontWeight = FontWeight.Medium)
            Text(to, Modifier.padding(bottom = 8.dp), fontSize = 13.sp, color = JColors.support)
        }
        Text("Screenshots", fontSize = 14.sp, fontWeight = FontWeight.Medium)
        Text("To the same models, as chosen below", Modifier.padding(bottom = 8.dp), fontSize = 13.sp, color = JColors.support)
        Text("What stays on this phone", fontSize = 14.sp, fontWeight = FontWeight.Medium)
        Text("Memory, tasks, schedules, skills and logs are encrypted and never backed up", fontSize = 13.sp, color = JColors.support)
    }
}

@Composable
private fun RemoveSettings() {
    val app = JesterApp.instance
    Section("Remove")
    Note("From this phone, for good. Your settings and keys stay")
    var told by remember { mutableStateOf("") }
    for ((label, go) in listOf<Pair<String, () -> String>>(
        "Tasks in the list" to { app.prefs.forgetHistory(); "The list is empty now." },
        "Logs" to { File(app.filesDir, "logs").deleteRecursively(); "The logs are removed." },
        "Everything it remembers" to { val n = TaskRunner.memory.facts.size; TaskRunner.memory.clear(); "Jester forgot $n ${if (n == 1) "thing" else "things"}." })) {
        var asked by remember { mutableStateOf(false) }
        LaunchedEffect(asked) { if (asked) { delay(5000); asked = false } }
        Row(Modifier.padding(vertical = 4.dp).clip(RoundedCornerShape(24.dp)).border(1.dp, JColors.border, RoundedCornerShape(24.dp))
            .clickable(role = Role.Button) { if (asked) { told = go(); asked = false } else asked = true }.heightIn(min = 48.dp).padding(horizontal = 16.dp),
            Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
            Sign(Icons.trash, JColors.nav)
            Text(if (asked) "Tap again to remove" else label, fontSize = 14.sp, fontWeight = FontWeight.Medium)
        }
    }
    if (told.isNotEmpty()) Note(told)
}

@Composable
private fun About() {
    Row(Modifier.padding(vertical = 8.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
        Image(painterResource(R.drawable.project_monet_mark_white), null, Modifier.size(40.dp))
        Text("Project Monet", fontWeight = FontWeight.Medium)
    }
    Note("Jester ${BuildConfig.VERSION_NAME} · Apache-2.0 · open source. Distributed as an APK on GitHub Releases: Google Play restricts apps that use Accessibility this way, so Jester is not on the Play Store.")
    UpdateCheck()
}
