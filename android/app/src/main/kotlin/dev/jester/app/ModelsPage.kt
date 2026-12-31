package dev.jester.app

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.AgentConfig
import dev.jester.agent.Budget
import dev.jester.agent.BudgetExceeded
import dev.jester.agent.CatList
import dev.jester.agent.CatModel
import dev.jester.agent.CatShown
import dev.jester.agent.CatView
import dev.jester.agent.Catalogue
import dev.jester.agent.KeyCheck
import dev.jester.agent.Picks
import dev.jester.agent.Pointing
import dev.jester.agent.Router
import dev.jester.agent.Slots
import dev.jester.agent.asMap
import dev.jester.agent.str
import java.io.File
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient

/** Every model you could use, kept on the phone and loaded again when a day old. Only lists are asked for: it costs nothing. */
internal object ModelLists {
    val list = MutableStateFlow(CatList())
    val loading = MutableStateFlow(false)
    private val client by lazy { OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).callTimeout(60, TimeUnit.SECONDS).build() }
    internal val file get() = File(JesterApp.instance.filesDir, "models.json")

    suspend fun load(again: Boolean = false) {
        if (!loading.compareAndSet(false, true)) return
        try {
            withContext(Dispatchers.IO) {
                val app = JesterApp.instance
                if (list.value.models.isEmpty()) list.value = Catalogue.read(file)
                val cfg = app.prefs.agentConfig(app.keys)
                val server = app.prefs.localServer.isNotEmpty()
                if (again || list.value.stale() || list.value.lacks(cfg, server)) {
                    val new = Catalogue.load(cfg, client, list.value, server)
                    list.value = new
                    if (new.models.isNotEmpty()) runCatching { Catalogue.save(new, file) }
                }
            }
        } finally { loading.value = false }
    }

    /** "" when a model can be asked now, else what is missing. */
    fun missing(cfg: AgentConfig, ref: String): String = ref.substringBefore(":").let { pid -> when {
        pid == "ollama" && JesterApp.instance.prefs.localServer.isEmpty() -> "no server of your own is set up"
        Slots.keySaved(cfg, ref) -> ""
        else -> "no ${KeyCheck.name(pid)} key" } }

    fun name(cfg: AgentConfig, ref: String): String = Slots.resolved(cfg, ref).let { r -> list.value[r]?.name ?: Slots.display(r) }
}

/** The four jobs with the model each has, presets, the key with a few suggestions, and a way to write a chain by hand. */
@Composable
internal fun ModelsSettings(open: (String) -> Unit) {
    val app = JesterApp.instance
    val prefs = app.prefs
    var refresh by remember { mutableIntStateOf(0) }
    val listening by ListenService.active.collectAsState()
    val list by ModelLists.list.collectAsState()
    val cfg = remember(refresh) { runCatching { prefs.agentConfig(app.keys) } }
    val roles = remember(refresh, listening) { rolesLine(app) }
    LaunchedEffect(Unit) { if (list.models.isEmpty()) withContext(Dispatchers.IO) { Catalogue.read(ModelLists.file) }.let { if (it.models.isNotEmpty()) ModelLists.list.value = it } }
    Text(roles, fontSize = 14.sp, fontWeight = FontWeight.Medium)
    Note("Each job can have its own model. Change one to see every model you can use.")
    cfg.getOrNull()?.let { c ->
        Note("Task and screen data can go to the configured providers, including backups. " + remember(c) { Slots.screenDestinations(c) })
        Note(remember(c) { Slots.spendingLimits(c) })
        Slots.TITLES.forEach { (slot, title) ->
            val chain = Slots.chain(c, slot)
            val ready = chain.filter { ModelLists.missing(c, it).isEmpty() }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(JColors.surface).border(1.dp, JColors.line, RoundedCornerShape(16.dp))
                .clickable(role = Role.Button, onClickLabel = "Change the ${title.lowercase()}") { open(slot) }.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(title, fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
                    Text(if (chain.isEmpty()) "Off: the planner picks" else (ready.firstOrNull() ?: chain.first()).let { ModelLists.name(c, it) }, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                    if (ready.isEmpty() && chain.isNotEmpty()) Text("Not ready: ${ModelLists.missing(c, chain.first())}", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.warn)
                    else if (ready.size > 1) Text("Then ${ready.drop(1).joinToString(", ") { ModelLists.name(c, it) }}", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
                    if (slot == "stt" && prefs.handsFreeEngine == "phone") Text("Not used now: Android's own recogniser listens", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
                    Text(Slots.WHAT.getValue(slot).replaceFirstChar(Char::uppercase), fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
                }
                Sign(Icons.next, JColors.muted, 18.dp)
            }
        }
    } ?: Note("These settings can't be read: ${cfg.exceptionOrNull()?.message}")

    Section("Key and suggestions")
    KeyAndModels { refresh++ }

    Section("On this phone")
    PhoneModelSettings()

    Section("Presets")
    Note("A preset sets the clicker, the planner and the pixel finder in one tap.")
    val mix = remember(refresh) { listOf("clicker", "planner", "grounder").any { prefs.chainOf(it).isNotEmpty() } }
    AgentConfig.profiles().forEach { (name, p) ->
        val mine = prefs.profile == name
        Row(Modifier.fillMaxWidth().selectable(mine && !mix, role = Role.RadioButton) { prefs.usePreset(name); refresh++; restartHearing(app) }.padding(vertical = 8.dp)) {
            RadioButton(mine && !mix, null, Modifier.padding(end = 12.dp))
            Column {
                Text(p.asMap()?.str("title").orEmpty().ifEmpty { name } + if (mine && mix) " (with your own changes)" else "", fontWeight = FontWeight.Medium)
                Text(p.asMap()?.str("description") ?: "", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
            }
        }
    }

    Section("Custom planner chain")
    var chain by remember(refresh) { mutableStateOf(prefs.plannerChain) }
    OutlinedTextField(chain, { chain = it; prefs.plannerChain = it }, modifier = Modifier.fillMaxWidth(),
        placeholder = { Text("openrouter:deepseek/deepseek-v4.1-flash-1214, gemini:@free-flash") })
    Note("Optional. provider:model, comma separated, tried in order. Empty uses the preset.")
}

/** Another speech model can mean another provider: hands-free starts again, and asks its own question before it sends anything there. */
private fun restartHearing(app: JesterApp) = ListenService.restartSoon(app)

/** The first look at each job's list. */
private fun firstView(slot: String) = when (slot) {
    "clicker" -> CatView(tab = "decision", chips = emptySet())
    "stt" -> CatView(chips = emptySet(), sort = "cost")
    else -> CatView()
}

/** Every model for one job: search, tabs, filters and sorting as on the computer. [voice]: opens the Voice page. */
@Composable
internal fun ModelList(slot: String, voice: () -> Unit = {}, back: () -> Unit) {
    val app = JesterApp.instance
    val prefs = app.prefs
    val scope = rememberCoroutineScope()
    val list by ModelLists.list.collectAsState()
    val loading by ModelLists.loading.collectAsState()
    val first = remember { firstView(slot) }
    var tab by rememberSaveable { mutableStateOf(first.tab) }
    var chips by rememberSaveable { mutableStateOf(first.chips.toList()) }
    var query by rememberSaveable { mutableStateOf("") }
    var sort by rememberSaveable { mutableStateOf(first.sort) }
    var reverse by rememberSaveable { mutableStateOf(false) }
    var open by rememberSaveable { mutableStateOf("") }
    var stars by remember { mutableStateOf(prefs.favourites) }
    var speeds by remember { mutableStateOf(prefs.speeds) }
    var testing by remember { mutableStateOf("") }
    var told by remember { mutableStateOf("") }
    var refresh by remember { mutableIntStateOf(0) }
    val cfg = remember(refresh) { runCatching { prefs.agentConfig(app.keys) }.getOrElse { AgentConfig.load(emptyMap(), keys = app.keys::get) } }
    val chain = remember(refresh) { Slots.chain(cfg, slot) }
    val used = remember(chain) { chain.map { Slots.resolved(cfg, it) } }
    var shown by remember { mutableStateOf<CatShown?>(null) }

    LaunchedEffect(Unit) { ModelLists.load() }
    LaunchedEffect(list, tab, chips, query, sort, reverse, stars) {
        shown = withContext(Dispatchers.Default) {
            Catalogue.show(Slots.offers(slot, list), CatView(tab, chips.toSet(), query, sort, reverse), Slots.KINDS.getValue(slot), stars, Catalogue.recommended(cfg)) }
    }

    fun set(refs: List<String>, say: String) {
        prefs.choose(slot, refs, list); refresh++; told = say
        if (slot == "stt") restartHearing(app)
    }
    fun point(m: CatModel) {
        val budget = Budget(cfg.limits, app.ledger)
        try { budget.check(Pointing.cost(m) ?: 0.0, 0.0, "the test") } catch (e: BudgetExceeded) { told = e.message ?: ""; return }
        testing = m.ref; told = "Asking ${m.name} to point at three things…"
        scope.launch {
            val r = withContext(Dispatchers.IO) { Pointing.run(Router(cfg, budget = budget), m.ref) }
            if (r.coords.isNotEmpty()) prefs.points = prefs.points + (m.ref to r.coords)
            testing = ""; refresh++
            told = if (r.coords.isNotEmpty()) "${m.name} hit ${r.hits} of 3 spots. You can use it as the pixel finder now." else "${m.name}: ${r.why}"
        }
    }
    fun test(m: CatModel) {
        val budget = Budget(cfg.limits, app.ledger)
        try { budget.check(Slots.testCost(m) ?: 0.0, 0.0, "the test") } catch (e: BudgetExceeded) { told = e.message ?: ""; return }
        testing = m.ref; told = ""
        scope.launch {
            val s = withContext(Dispatchers.IO) { Slots.test(Router(cfg, budget = budget), m.ref) }
            prefs.speeds = prefs.speeds + (m.ref.removePrefix("openrouter:") to (s?.modelS to System.currentTimeMillis()))
            speeds = prefs.speeds; testing = ""; told = s?.let { Slots.connection(it.connectS) }.orEmpty()
        }
    }

    Column(Modifier.fillMaxSize().padding(start = 20.dp, end = 20.dp, top = 20.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = back) { Text("← Back") }
            Text(Slots.TITLES.getValue(slot), Modifier.weight(1f), fontSize = 22.sp, fontWeight = FontWeight.Medium)
            TextButton(enabled = !loading, onClick = { scope.launch { ModelLists.load(again = true) } }) { Text(if (loading) "Loading…" else "Refresh") }
        }
        OutlinedTextField(query, { query = it }, singleLine = true, modifier = Modifier.fillMaxWidth(), placeholder = { Text("Search models") },
            leadingIcon = { Sign(Icons.search, JColors.nav, 18.dp) })
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(vertical = 12.dp)) {
            item("order") {
                Order(slot, chain, { ModelLists.name(cfg, it) }, { ModelLists.missing(cfg, it) }, prefs.chainOf(slot).isNotEmpty(), voice, ::set)
                if (told.isNotEmpty()) Text(told, Modifier.padding(top = 6.dp), fontSize = 14.sp, color = JColors.ok)
            }
            item("filters") {
                Spacer(Modifier.height(14.dp))
                val s = shown
                Sideways { Catalogue.TABS.forEach { (id, label) ->
                    val n = s?.counts?.get(id) ?: 0
                    if (n > 0 || id == tab || id == "all") Pill("$label $n", tab == id) { tab = id } } }
                if (slot != "stt") Sideways { Catalogue.CHIPS.forEach { (id, label) -> Pill(label, id in chips, many = true) { chips = if (id in chips) chips - id else chips + id } } }
                Sideways {
                    Text("Sort", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
                    Catalogue.SORTS.filterKeys { slot != "stt" || it in setOf("cost", "popularity", "newest", "name") }.forEach { (id, label) ->
                        Pill(label + if (sort == id) (if (reverse) " ↑" else " ↓") else "", sort == id) { if (sort == id) reverse = !reverse else { sort = id; reverse = false } } }
                }
                if (s != null) Counted(s, list, loading) { chips = chips - it }
            }
            items(shown?.models.orEmpty(), key = { it.ref }) { m ->
                Column(Modifier.fillMaxWidth()) {
                    val at = used.indexOf(m.ref)
                    Row(Modifier.fillMaxWidth().clickable(onClickLabel = if (open == m.ref) "Close" else "Details") { open = if (open == m.ref) "" else m.ref }.padding(vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(m.name, fontSize = 16.sp, fontWeight = FontWeight.Medium)
                            if (at >= 0) Text(if (at == 0) "✓ ${Slots.TITLES[slot]}" else "✓ Fallback $at", fontSize = 13.sp, color = JColors.ok)
                            Text((listOf(m.maker.ifEmpty { m.provider } + if (m.provider == "openrouter" || m.local) "" else " (your key)") + Catalogue.badges(m)).joinToString(" · "), fontSize = 12.sp, lineHeight = 16.sp, color = JColors.support)
                            Text(if (slot == "stt") Catalogue.costText(m) else listOf(Catalogue.costText(m), "intelligence ${Catalogue.intelligenceText(m)}",
                                Catalogue.speedText(m, speeds[m.ref.removePrefix("openrouter:")])).joinToString(" · "), fontSize = 13.sp, lineHeight = 17.sp, color = JColors.nav)
                        }
                        val star = m.ref in stars
                        Box(Modifier.size(48.dp).clip(RoundedCornerShape(24.dp)).toggleable(star, role = Role.Checkbox) { on ->
                            stars = if (on) stars + m.ref else stars - m.ref; prefs.favourites = stars }.semantics { contentDescription = "Favourite: ${m.name}" }, Alignment.Center) {
                            Text(if (star) "★" else "☆", fontSize = 20.sp, color = if (star) JColors.white else JColors.muted) }
                    }
                    if (open == m.ref) Details(slot, cfg, m, chain, m.ref in used, testing, ::test, ::point, ::set)
                    HorizontalDivider(color = JColors.line)
                }
            }
        }
    }
}

/** The models of a job in the order they are asked: one line, until you want to change them. */
@Composable
private fun Order(slot: String, chain: List<String>, name: (String) -> String, skipped: (String) -> String, own: Boolean, voice: () -> Unit, set: (List<String>, String) -> Unit) = Card {
    var edit by rememberSaveable { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(Slots.WHAT.getValue(slot).replaceFirstChar(Char::uppercase), fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
            if (!edit) {
                val ready = chain.filter { skipped(it).isEmpty() }
                Text(if (chain.isEmpty()) "Off: the planner picks" else "Now: " + name((ready.ifEmpty { chain }).first()), fontSize = 15.sp, lineHeight = 20.sp, fontWeight = FontWeight.Medium)
                if (chain.isNotEmpty() && ready.isEmpty()) Text("Not ready: " + skipped(chain[0]), fontSize = 13.sp, lineHeight = 17.sp, color = JColors.warn)
                if (ready.size > 1) Text("Then " + ready.drop(1).joinToString(", ") { name(it) }, fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
            }
        }
        TextButton(onClick = { edit = !edit }) { Text(if (edit) "Done" else "Order") }
    }
    if (!edit) return@Card
    if (chain.isEmpty()) Text("Off: the planner picks", fontSize = 15.sp, fontWeight = FontWeight.Medium)
    chain.forEachIndexed { i, ref ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("${i + 1}. ${name(ref)}", fontSize = 15.sp, lineHeight = 20.sp, fontWeight = if (i == 0) FontWeight.Medium else FontWeight.Normal)
                skipped(ref).let { if (it.isNotEmpty()) Text("Skipped: $it", fontSize = 12.sp, lineHeight = 16.sp, color = JColors.warn) }
            }
            if (i > 0) TextButton(onClick = { set(chain.toMutableList().apply { add(i - 1, removeAt(i)) }, "") }, Modifier.semantics { contentDescription = "Ask ${name(ref)} earlier" }) { Text("Up") }
            if (chain.size > 1) TextButton(onClick = { set(chain - ref, "") }, Modifier.semantics { contentDescription = "Remove ${name(ref)}" }) { Text("Remove") }
        }
    }
    if (chain.size > 1) Text(if (slot == "stt") "Only the first provider you have a key for hears you. Its next model takes over when one fails."
        else "The first is asked first. The next takes over when it fails.", fontSize = 12.sp, lineHeight = 16.sp, color = JColors.support)
    Row {
        if (slot == "clicker" && chain.isNotEmpty()) TextButton(onClick = { set(listOf(Slots.OFF), "The planner picks now.") }) { Text("Turn off") }
        if (own) TextButton(onClick = { set(emptyList(), "The preset's models again.") }) { Text("Use the preset's") }
    }
    if (slot == "stt") {
        Text("These are used when hands-free runs on Jester's own detector or your key. Android's own recogniser needs none of them.", fontSize = 12.sp, lineHeight = 16.sp, color = JColors.support)
        TextButton(onClick = voice) { Text("Choose how Jester listens") }
    }
}

/** How many there are, how old the list is, and what hides the rest. */
@Composable
private fun Counted(s: CatShown, list: CatList, loading: Boolean, drop: (String) -> Unit) {
    val n = s.models.size
    Text(when { list.models.isEmpty() -> if (loading) "Loading the models…" else "The list couldn't be loaded. Check your connection, then tap Refresh."
        n == 0 -> "No model matches."
        else -> "$n model${if (n == 1) "" else "s"} · list of ${Catalogue.day(list.fetchedAt)}" }, Modifier.padding(top = 8.dp), fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
    list.problems.forEach { (pid, why) -> Text("${if (pid == "ollama") "Your own server" else KeyCheck.name(pid)}: $why", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.warn) }
    if (s.note.isNotEmpty()) Text(s.note, fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
    if (n > 0 && s.hidden > 0) TextButton(onClick = { drop("sees") }) { Text("${s.hidden} hidden: can't see the screen. Show all") }
    else if (n == 0 && s.drop.isNotEmpty()) TextButton(onClick = { drop(s.drop) }) { Text("Turn off “${Catalogue.CHIPS[s.drop]}” to see ${s.dropGives}") }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Details(slot: String, cfg: AgentConfig, m: CatModel, chain: List<String>, have: Boolean, testing: String, test: (CatModel) -> Unit, point: (CatModel) -> Unit, set: (List<String>, String) -> Unit) =
    Column(Modifier.fillMaxWidth().padding(bottom = 12.dp).clip(RoundedCornerShape(14.dp)).background(JColors.surface).padding(14.dp), Arrangement.spacedBy(8.dp)) {
        val text = m.description.split(Regex("\\s+")).joinToString(" ").trim()
        if (text.isNotEmpty()) Text(if (text.length > 420) text.take(420).substringBeforeLast(" ") + "…" else text, fontSize = 14.sp, lineHeight = 20.sp)
        fun usd(x: Double) = "$" + String.format(Locale.US, "%.2f", x * 1e6)
        val pin = m.priceIn
        SelectionContainer { Text(listOfNotNull("Id: ${m.id}", m.context?.let { "Context: ${String.format(Locale.US, "%,d", it)} tokens" },
            if (m.kind == "stt" || m.free) null else if (m.varies) "Price varies with the model it picks" else if (pin == null) "Price unknown"
                else "Input ${usd(pin)}, output ${usd(m.priceOut ?: 0.0)} per million tokens" + if (m.priceRequest > 0) ", plus $${m.priceRequest} per request" else "",
            if (m.expires.isNotEmpty()) "Retires on ${m.expires}" else null).joinToString(" · "), fontSize = 13.sp, lineHeight = 18.sp, color = JColors.support) }
        if (m.kind == "chat" && !m.vision && slot != "stt") Text("It reads the app's list of buttons and text instead of screenshots. Apps that don't offer that list are harder for it.", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
        val key = Slots.keySaved(cfg, m.ref)
        val why = Slots.accepts(cfg, slot, m).ifEmpty { if (key) "" else "Add ${KeyCheck.name(m.provider).let { if (it.first() in "AEIOU") "an $it" else "a $it" }} key on the Providers page to use it." }
        val job = Slots.TITLES.getValue(slot).lowercase()
        val first = chain.firstOrNull()?.let { Slots.resolved(cfg, it) } == m.ref
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = why.isEmpty() && !first, onClick = { set(Slots.with(m.ref, chain, Slots.preset(cfg.profile, slot)), "${Slots.TITLES[slot]}: ${m.name}.") }) { Text(if (first) "In use as $job" else "Use as $job") }
            if (!have && chain.isNotEmpty()) OutlinedButton(enabled = why.isEmpty() && chain.size < Slots.MAX_CHAIN, onClick = { set(chain + m.ref, "${m.name} is asked when the others fail.") }) { Text("Add as fallback") }
            if (m.kind != "stt") OutlinedButton(enabled = key && testing.isEmpty(), onClick = { test(m) }) {
                Text(if (testing == m.ref) "Testing…" else "Test its speed (${Picks.testCostText(Slots.testCost(m))})") }
            if (why == Slots.POINT_FIRST) Button(enabled = key && testing.isEmpty(), onClick = { point(m) }) { Text("Test where it points (${Picks.testCostText(Pointing.cost(m))})") }
        }
        if (why.isNotEmpty()) Text(why, fontSize = 13.sp, lineHeight = 17.sp, color = JColors.warn)
        if (why == Slots.POINT_FIRST) Text("The test sends three drawn pictures, nothing of your screen.", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
        else if (why.isEmpty() && chain.size >= Slots.MAX_CHAIN && !have) Text("A job has at most ${Slots.MAX_CHAIN} models. Remove one to add this as a fallback.", fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
    }

@Composable
private fun Sideways(content: @Composable () -> Unit) =
    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 4.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) { content() }

@Composable
private fun Pill(label: String, on: Boolean, many: Boolean = false, pick: () -> Unit) {
    val shape = RoundedCornerShape(24.dp)
    Row(Modifier.clip(shape).background(if (on) JColors.selected else Color.Transparent).border(1.dp, if (on) JColors.white else JColors.border, shape)
        .then(if (many) Modifier.toggleable(on, role = Role.Checkbox) { pick() } else Modifier.selectable(on, role = Role.RadioButton, onClick = pick))
        .heightIn(min = 48.dp).padding(horizontal = 14.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
        if (on && many) Sign(Icons.check, JColors.text)
        Text(label, fontSize = 14.sp, fontWeight = FontWeight.Medium, color = if (on) JColors.text else JColors.nav)
    }
}
