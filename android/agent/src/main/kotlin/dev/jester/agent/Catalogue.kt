package dev.jester.agent

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.Callable
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors
import kotlin.math.ceil

/** One row of the model picker. Prices are USD per token (speech to text: per second, when the unit is clear). */
data class CatModel(
    val provider: String, val id: String, val name: String = "", val maker: String = "", val kind: String = "chat",   // chat | decision | stt
    val description: String = "", val created: Long = 0, val context: Long? = null, val expires: String = "",
    val priceIn: Double? = null, val priceOut: Double? = null, val priceRequest: Double = 0.0, val varies: Boolean = false,
    val free: Boolean = false, val open: Boolean = false, val hfId: String = "", val vision: Boolean = false, val json: Boolean = false,
    val reasoning: Map<String, Any?> = emptyMap(), val intelligence: Double? = null, val ranks: Map<String, Int> = emptyMap(),
    val local: Boolean = false,
) {
    val ref get() = "$provider:$id"
    val thinks get() = reasoning["mandatory"] == true || reasoning["default_enabled"] == true
    /** It doesn't think, or thinking can be turned off. */
    val canBeQuiet get() = reasoning["mandatory"] != true
}

/** What the picker shows. Chips are combined: a model must match all of them. */
data class CatView(val tab: String = "all", val chips: Set<String> = setOf("sees"), val query: String = "", val sort: String = "value",
                   val reverse: Boolean = false)

/** [hidden]: rows only "Sees screen" hides. [drop]: when nothing is left, the chip whose removal brings [dropGives] back. */
class CatShown(val models: List<CatModel>, val counts: Map<String, Int>, val hidden: Int, val drop: String, val dropGives: Int, val note: String)

/** Every model you could use. [problems]: provider -> why its list couldn't be loaded. */
class CatList(val models: List<CatModel> = emptyList(), val fetchedAt: Long = 0, val problems: Map<String, String> = emptyMap()) {
    private val byRef by lazy { models.associateBy { it.ref } }
    operator fun get(ref: String): CatModel? = byRef[ref]
    fun stale(now: Long = System.currentTimeMillis()) = now - fetchedAt >= 24 * 3600_000L

    /** A key or a server was added since: its models aren't in the list yet. */
    fun lacks(cfg: AgentConfig, localServer: Boolean = false): Boolean =
        (Catalogue.others(cfg) + if (localServer) listOf("ollama") else emptyList()).any { pid -> pid !in problems && models.none { it.provider == pid } }
}

/**
 * The model picker's data and rules, the same as jester_core/catalogue.py (checked against spec/fixtures/catalogue.json).
 * Loading only ever asks for lists: opening, refreshing, searching and sorting never ask a model to answer, and cost nothing.
 */
object Catalogue {
    private val KINDS = linkedMapOf("chat" to "", "decision" to "decisions", "stt" to "transcription")
    private val ORDERS = linkedMapOf("speed" to "throughput-high-to-low", "latency" to "latency-low-to-high",
        "intelligence" to "intelligence-high-to-low", "popularity" to "most-popular")
    private const val VERSION = 1L
    private const val FRONTIER_TOP = 30
    private const val NEW_S = 30 * 86400L

    val TABS = linkedMapOf("all" to "All", "favourites" to "Favourites", "frontier" to "Frontier", "open" to "Open",
        "uncensored" to "Uncensored", "decision" to "Decision", "local" to "Local (Ollama)")
    val CHIPS = linkedMapOf("smartest" to "Smartest", "fastest" to "Fastest", "cheapest" to "Cheapest", "free" to "Free",
        "recommended" to "Recommended", "sees" to "Sees screen", "quiet" to "No thinking", "new" to "New (30 days)")
    val SORTS = linkedMapOf("value" to "Best value", "intelligence" to "Intelligence", "speed" to "Speed", "latency" to "Latency",
        "cost" to "Cost per task", "popularity" to "Popularity", "newest" to "Newest", "name" to "Name")

    // ------------------------------------------------------------------ reading the lists

    private fun number(v: Any?): Double? = when (v) { is Number -> v.toDouble(); is String -> v.trim().toDoubleOrNull(); else -> null }?.takeIf { it.isFinite() }
    private fun text(v: Any?) = v?.toString() ?: ""

    /** ("Qwen: Qwen4 35B A3B", "qwen/qwen4-35b-a3b") -> ("Qwen", "Qwen4 35B A3B"). */
    private fun splitName(name: String, id: String): Pair<String, String> {
        val rest = name.substringAfter(": ", "").trim()
        if (rest.isNotEmpty()) return name.substringBefore(": ").trim() to rest
        return (if ("/" in id) id.trimStart('~').substringBefore("/") else "") to name
    }

    fun fromOpenRouter(m: Map<String, Any?>, kind: String = "chat"): CatModel? {
        val id = text(m["id"]).ifEmpty { return null }
        m["endpoints"].asList()?.let { if (it.isNotEmpty() && it.all { e -> "batch" in e.toString() }) return null }   // answers hours later
        val price = m.map("pricing").filterKeys { it != "overrides" }.mapValues { number(it.value) }
        val (pin, pout) = price["prompt"] to price["completion"]
        val varies = price.values.any { it != null && it < 0 }
        val (maker, name) = splitName(text(m["name"]).ifEmpty { id }, id)
        val params = m.strings("supported_parameters")
        return CatModel("openrouter", id, name, maker, kind, text(m["description"]), number(m["created"])?.toLong() ?: 0,
            number(m["context_length"])?.toLong()?.takeIf { it > 0 }, text(m["expiration_date"]).take(10),
            if (varies) null else pin, if (varies) null else pout, maxOf(0.0, price["request"] ?: 0.0), varies,
            !varies && (id.endsWith(":free") || (pin != null && pout != null && price.values.all { it == null || it == 0.0 })),
            m["is_open_weight"] == true, text(m["hugging_face_id"]), "image" in m.map("architecture").strings("input_modalities"),
            "response_format" in params || "structured_outputs" in params, m.map("reasoning"),
            number(m.map("benchmarks").map("artificial_analysis")["intelligence_index"]))
    }

    /** Places in one of OpenRouter's sorted lists. Models it has no figure for come last in id order: they get none. */
    fun ranks(order: List<String>): Map<String, Int> {
        val by = compareBy<String>({ it.substringBefore(":") }, { it.substringAfter(":", "") })
        var end = order.size - 1
        while (end > 0 && by.compare(order[end - 1], order[end]) <= 0) end--
        return order.take(maxOf(0, end)).withIndex().associate { (i, id) -> id to i + 1 }
    }

    /** [lists]: OpenRouter's rows by kind. [orders]: ids as it sorts them. */
    fun build(lists: Map<String, List<Map<String, Any?>>>, orders: Map<String, List<String>>): List<CatModel> {
        val out = LinkedHashMap<String, CatModel>()
        for ((kind, rows) in lists) for (m in rows) fromOpenRouter(m, kind)?.let { out.putIfAbsent(it.id, it) }
        val places = HashMap<String, LinkedHashMap<String, Int>>()
        for ((name, order) in orders) for ((id, n) in ranks(order))
            if (id in out && (name != "intelligence" || out.getValue(id).intelligence != null)) places.getOrPut(id) { LinkedHashMap() }[name] = n
        return out.values.map { m -> places[m.id]?.let { m.copy(ranks = it) } ?: m }
    }

    // ------------------------------------------------------------------ loading (GET requests only; call off the main thread)

    private class Refused(val code: Int) : Exception("HTTP $code")

    private fun get(client: OkHttpClient, url: String, query: Map<String, String> = emptyMap(), headers: Map<String, String> = emptyMap()): Any? {
        val u = url.toHttpUrl().newBuilder().apply { query.forEach { (k, v) -> addQueryParameter(k, v) } }.build()
        val b = Request.Builder().url(u).apply { headers.forEach { (k, v) -> header(k, v) } }.build()
        return client.newCall(b).execute().use { r -> if (!r.isSuccessful) throw Refused(r.code); Json.parse(r.body?.string() ?: "") }
    }

    private fun rows(doc: Any?): List<Map<String, Any?>> =
        (doc.asMap()?.let { it["data"].asList() ?: it["models"].asList() } ?: doc.asList()).orEmpty().mapNotNull { it.asMap() }

    /** All of OpenRouter's lists, a few at a time (each is a megabyte). Only the main list must arrive; the key isn't sent. */
    private fun openRouter(client: OkHttpClient, base: String): List<CatModel> {
        val pool = Executors.newFixedThreadPool(3)
        try {
            val url = "$base/models"
            val lists = KINDS.mapValues { (_, v) -> pool.submit(Callable { rows(get(client, url, if (v.isEmpty()) emptyMap() else mapOf("output_modalities" to v))) }) }
            // of the sorted lists only the ids are kept, so a phone doesn't hold them all at once
            val orders = ORDERS.mapValues { (_, v) -> pool.submit(Callable { rows(get(client, url, mapOf("sort" to v))).map { text(it["id"]) } }) }
            fun <T> got(f: java.util.concurrent.Future<T>): T = try { f.get() } catch (e: ExecutionException) { throw e.cause ?: e }
            val chat = got(lists.getValue("chat")).also { Reasoning.remember(it) }
            fun <T> maybe(f: java.util.concurrent.Future<T>): T? = try { f.get() } catch (_: ExecutionException) { null }
            return build(lists.mapValues { (k, f) -> if (k == "chat") chat else maybe(f).orEmpty() }, orders.mapValues { maybe(it.value).orEmpty() })
        } finally { pool.shutdownNow() }
    }

    /** What is installed on your own server (Ollama's list, else the one every such server has). */
    private fun local(cfg: AgentConfig, client: OkHttpClient): List<CatModel> {
        val base = cfg.providers["ollama"]?.str("base_url").orEmpty().trimEnd('/')
        val found = try { rows(get(client, base.removeSuffix("/v1") + "/api/tags")) } catch (e: Refused) { rows(get(client, "$base/models")) }
        return found.mapNotNull { m ->
            val id = listOf("model", "name", "id").map { text(m[it]) }.firstOrNull { it.isNotEmpty() } ?: return@mapNotNull null
            val caps = m.strings("capabilities")
            val d = m.map("details")
            val words = listOf(d.str("parameter_size"), d.str("quantization_level")).filter { it.isNotEmpty() }
            CatModel("ollama", id, id, "On your server", description = (listOf("Installed on your own server.") + words).joinToString(" "), priceIn = 0.0, priceOut = 0.0,
                free = true, open = true, local = true, json = true, vision = if (caps.isNotEmpty()) "vision" in caps else cfg.modelInfo("ollama", id).vision)
        }
    }

    private val NOT_CHAT = Regex("embed|rerank|moderation|guard|image|dall-e|veo|imagen|sora|\\btts\\b|-tts|playai|orpheus")
    private val SPEECH = Regex("whisper|transcri|\\basr\\b|-stt")

    /** The models of another provider you saved a key for. Most lists carry only ids: what is unknown stays so. */
    private fun provider(cfg: AgentConfig, pid: String, client: OkHttpClient): List<CatModel> {
        val p = cfg.providers.getValue(pid)
        val base = p.str("base_url").trimEnd('/')
        val key = cfg.keys(p.str("key_env")) ?: ""
        val kind = p.str("kind", "openai")
        val found = when (kind) {
            "gemini" -> rows(get(client, "$base/models", mapOf("pageSize" to "200"), mapOf("x-goog-api-key" to key)))
                .filter { "generateContent" in it.strings("supportedGenerationMethods") }
                .map { it + mapOf("id" to it.str("name").removePrefix("models/"), "name" to it["displayName"]) }
            "anthropic" -> rows(get(client, "$base/v1/models", mapOf("limit" to "200"), mapOf("x-api-key" to key, "anthropic-version" to "2023-06-01")))
                .map { it + ("name" to it["display_name"]) }
            else -> rows(get(client, "$base/models", headers = mapOf("Authorization" to "Bearer $key")))
        }
        return found.mapNotNull { m ->
            val id = text(m["id"])
            val low = id.lowercase(Locale.ROOT)
            if (id.isEmpty() || NOT_CHAT.containsMatchIn(low)) return@mapNotNull null
            val stt = SPEECH.containsMatchIn(low)
            val info = cfg.modelInfo(pid, id)
            val (pin, pout) = info.priceFor()
            CatModel(pid, id, text(m["name"]).ifEmpty { id }, KeyCheck.name(pid), if (stt) "stt" else "chat", text(m["description"]), number(m["created"])?.toLong() ?: 0,
                listOf("inputTokenLimit", "context_window", "context_length").firstNotNullOfOrNull { number(m[it]) }?.toLong()?.takeIf { it > 0 },
                priceIn = if (stt) null else pin?.div(1e6), priceOut = if (stt) null else pout?.div(1e6), free = info.free, vision = info.vision,
                json = info.jsonMode || kind == "gemini")
        }
    }

    /** Providers besides OpenRouter whose models you can use: the ones with a saved key. */
    internal fun others(cfg: AgentConfig): List<String> = cfg.providers.filter { (pid, p) -> pid != "openrouter" && pid != "ollama" && pid != "sarvam" &&
        p.str("key_env").isNotEmpty() && !cfg.keys(p.str("key_env")).isNullOrEmpty() && "$" !in p.str("base_url") }.keys.toList()

    /** Load every list again. A source that fails keeps its rows from [old]. [localServer]: you gave the address of one. */
    fun load(cfg: AgentConfig, client: OkHttpClient, old: CatList = CatList(), localServer: Boolean = false, now: Long = System.currentTimeMillis()): CatList {
        val found = mutableListOf<CatModel>()
        val problems = linkedMapOf<String, String>()
        val jobs = linkedMapOf<String, () -> List<CatModel>>("openrouter" to { openRouter(client, cfg.providers["openrouter"]?.str("base_url").orEmpty().ifEmpty { Picks.BASE_URL }.trimEnd('/')) })
        if (localServer) jobs["ollama"] = { local(cfg, client) }
        for (pid in others(cfg)) jobs[pid] = { provider(cfg, pid, client) }
        for ((pid, job) in jobs) try { found += job() } catch (e: Exception) {
            problems[pid] = when { e !is Refused -> "not reachable"; e.code == 401 || e.code == 403 -> "the key was refused"; else -> "error ${e.code}" }
            found += old.models.filter { it.provider == pid }
        }
        return CatList(found, if ("openrouter" in problems) old.fetchedAt else now, problems)      // still old: try again next time
    }

    // ------------------------------------------------------------------ on the phone's disk

    fun save(list: CatList, file: File) {
        val doc = mapOf("version" to VERSION, "fetched_at" to list.fetchedAt, "models" to list.models.map { m -> linkedMapOf(
            "provider" to m.provider, "id" to m.id, "name" to m.name, "maker" to m.maker, "kind" to m.kind, "description" to m.description.take(600),
            "created" to m.created, "context" to m.context, "expires" to m.expires, "price_in" to m.priceIn, "price_out" to m.priceOut,
            "price_request" to m.priceRequest, "varies" to m.varies, "free" to m.free, "open" to m.open, "hf_id" to m.hfId, "vision" to m.vision,
            "json" to m.json, "reasoning" to m.reasoning, "intelligence" to m.intelligence, "ranks" to m.ranks, "local" to m.local) })
        val tmp = File(file.path + ".tmp")
        tmp.writeText(Json.write(doc))
        if (!tmp.renameTo(file)) { file.delete(); tmp.renameTo(file) }
    }

    /** What was saved, or an empty list. Never touches the network. */
    fun read(file: File): CatList = try {
        val doc = Json.parse(file.readText()).asMap()!!
        if (doc.num("version")?.toLong() != VERSION) CatList() else CatList(doc.list("models").mapNotNull { it.asMap() }.map { m ->
            CatModel(m.str("provider"), m.str("id"), m.str("name"), m.str("maker"), m.str("kind"), m.str("description"), m.num("created")?.toLong() ?: 0,
                m.num("context")?.toLong(), m.str("expires"), m.num("price_in"), m.num("price_out"), m.num("price_request") ?: 0.0, m.bool("varies"),
                m.bool("free"), m.bool("open"), m.str("hf_id"), m.bool("vision"), m.bool("json"), m.map("reasoning"), m.num("intelligence"),
                m.map("ranks").mapNotNull { (k, v) -> (v as? Number)?.let { k to it.toInt() } }.toMap(), m.bool("local")) }, doc.num("fetched_at")!!.toLong())
    } catch (_: Exception) { CatList() }

    // ------------------------------------------------------------------ figures

    /** Estimated USD for a 20-step task, or null when the price is unknown or varies. */
    fun taskCost(m: CatModel): Double? {
        if (m.varies || m.priceIn == null || m.priceOut == null || m.kind == "stt") return null
        val r = Picks.rules()
        val t = r.map(if (m.kind == "decision") "decision_tokens" else "step_tokens")
        return r.num("task_steps")!! * (t.num("in")!! * m.priceIn + t.num("out")!! * m.priceOut + m.priceRequest)
    }

    /** USD for a minute of speech, or null when the list's bare number could mean something else. */
    internal fun speechPrice(m: CatModel): Double? = when {
        m.free -> 0.0
        m.varies || m.priceIn == null || m.priceOut != 0.0 || m.priceIn < 1e-6 || m.priceIn > 1e-3 -> null
        else -> m.priceIn * 60
    }

    private fun money(x: Double) = "$" + String.format(Locale.US, if (x < 0.1) "%.4f" else "%.2f", x)

    fun costText(m: CatModel): String = when {
        m.varies -> "price varies"
        m.kind == "stt" -> if (m.free) "free" else speechPrice(m)?.let { "${money(it)} per minute of speech" } ?: "price unknown"
        m.local -> "free, on your own server"
        m.free -> "free (daily limit)"
        else -> taskCost(m)?.let { "${money(it)} per 20-step task" } ?: "price unknown"
    }

    fun intelligenceText(m: CatModel): String = m.intelligence?.let { fmtG(it) } ?: "not rated"

    /** One source at a time: your own measurement (seconds, or null for no answer, and when) if there is one, else OpenRouter's rank. */
    fun speedText(m: CatModel, measured: Pair<Double?, Long>? = null): String {
        if (measured != null) {
            val (s, at) = measured
            return if (s == null) "no answer when tested (${day(at)})" else String.format(Locale.US, "%.2f", s) + " s measured on your connection (${day(at)})"
        }
        return m.ranks["speed"]?.let { "Speed rank #$it on OpenRouter" } ?: "speed unknown"
    }

    fun day(at: Long): String = DateTimeFormatter.ofPattern("d MMM", Locale.ENGLISH).format(Instant.ofEpochMilli(at).atZone(ZoneId.systemDefault()))

    /** Best value: intelligence per dollar of a 20-step task. Rated, paid models only. */
    private fun value(m: CatModel): Double? = taskCost(m)?.takeIf { it > 0 && !m.free }?.let { c -> m.intelligence?.div(c) }

    fun badges(m: CatModel): List<String> = buildList {
        if (m.kind == "decision") add("Decision")
        if (m.kind != "stt") add(if (m.vision) "Sees screen" else "Can't see screen: text mode, no screenshots sent")
        if (m.local) add("Local") else if (m.open) add("Open")
        if (m.free) add("Free")
        uncensored(m).let { if (it.isNotEmpty()) add(if (it == "uncensored") "Uncensored" else "Uncensored: $it") }
        if (m.thinks) add(if (m.canBeQuiet) "Thinks" else "Always thinks")
    }

    private val uncensoredDoc by lazy { Spec.loadJson("models/uncensored.json") }
    private val listed by lazy { uncensoredDoc.list("models").mapNotNull { it.asMap() }.associate { it.str("ref") to it.str("label", "uncensored") } }

    /** "" or why it is on the Uncensored tab. */
    fun uncensored(m: CatModel): String = listed[m.ref] ?: "${m.id} ${m.name} ${m.description}".lowercase(Locale.ROOT)
        .let { t -> if (uncensoredDoc.strings("auto_words").any { it in t }) "auto-detected" else "" }

    // ------------------------------------------------------------------ tabs, chips, sorting

    private fun figure(m: CatModel, by: String): Double? = when (by) {
        "value" -> value(m)
        "intelligence" -> m.intelligence
        "cost" -> if (m.kind == "stt") speechPrice(m) else if (m.free) 0.0 else taskCost(m)
        "newest" -> m.created.takeIf { it > 0 }?.toDouble()
        else -> m.ranks[by]?.toDouble()
    }

    /** Best first, or worst first with [reverse]. Models without the figure always come last. */
    fun sort(models: List<CatModel>, by: String = "value", reverse: Boolean = false): List<CatModel> {
        val named = models.sortedBy { it.name.lowercase(Locale.ROOT) }
        if (by == "name") return if (reverse) models.sortedByDescending { it.name.lowercase(Locale.ROOT) } else named
        val (some, none) = named.map { figure(it, by) to it }.partition { it.first != null }
        val down = (by in setOf("value", "intelligence", "newest")) != reverse
        return (if (down) some.sortedByDescending { it.first!! } else some.sortedBy { it.first!! }).map { it.second } + none.map { it.second }
    }

    private fun inTab(m: CatModel, tab: String, favourites: Set<String>) = when (tab) {
        "all" -> true
        "favourites" -> m.ref in favourites
        "frontier" -> !m.open && m.intelligence != null && (m.ranks["intelligence"] ?: Int.MAX_VALUE) <= FRONTIER_TOP
        "open" -> m.open
        "uncensored" -> uncensored(m).isNotEmpty()
        "decision" -> m.kind == "decision"
        else -> m.local
    }

    /** The best quarter of the models that have the figure. */
    private fun best(models: List<CatModel>, by: String): Set<String> {
        val have = models.filter { figure(it, by) != null }
        return sort(have, by).take(ceil(have.size * 0.25).toInt()).map { it.ref }.toSet()
    }

    /** The models Jester's own presets use: the ones it is tested with. */
    fun recommended(cfg: AgentConfig): Set<String> = AgentConfig.profiles().values.flatMap { it.asMap()!!.map("roles").values }
        .flatMap { it.asList().orEmpty() }.map { AgentConfig.splitRef(it.toString()) }.map { (p, m) -> "$p:" + cfg.resolveModel(p, m) }.toSet()

    fun show(models: List<CatModel>, view: CatView, kinds: List<String> = listOf("chat", "decision"), favourites: Set<String> = emptySet(),
             recommended: Set<String> = emptySet(), now: Long = System.currentTimeMillis() / 1000): CatShown {
        val pool = models.filter { it.kind in kinds }
        val tabs = TABS.keys.associateWith { t -> pool.filter { inTab(it, t, favourites) } }
        val mine = tabs.getValue(view.tab)
        val sets = HashMap<String, Set<String>>()
        for ((chip, by) in listOf("smartest" to "intelligence", "fastest" to "speed", "cheapest" to "cost")) if (chip in view.chips) sets[chip] = best(mine, by)
        var note = ""
        if ("smartest" in sets && "cheapest" in sets && mine.isNotEmpty() && mine.none { it.ref in sets.getValue("smartest") && it.ref in sets.getValue("cheapest") }) {
            val b = best(mine, "value")       // the smartest quarter is often the dearest: fall back on value for money
            if (b.isNotEmpty()) {
                sets["smartest"] = b; sets["cheapest"] = b
                note = "No model here is in both the smartest 25% and the cheapest 25%, so these are the 25% with the most intelligence for their price."
            }
        }
        fun passes(m: CatModel, chip: String) = when (chip) {
            "free" -> m.free
            "recommended" -> m.ref in recommended
            "sees" -> m.vision
            "quiet" -> m.canBeQuiet
            "new" -> m.created > 0 && now - m.created <= NEW_S
            else -> m.ref in sets.getValue(chip)
        }
        val words = view.query.lowercase(Locale.ROOT).split(Regex("\\s+")).filter { it.isNotEmpty() }
        val found = mine.filter { m -> "${m.name} ${m.maker} ${m.ref}".lowercase(Locale.ROOT).let { t -> words.all { it in t } } }
        fun left(chips: Set<String>) = found.filter { m -> chips.all { passes(m, it) } }
        val out = left(view.chips)
        val hidden = if ("sees" in view.chips) left(view.chips - "sees").size - out.size else 0
        var drop = ""
        var gives = 0
        if (out.isEmpty()) for (c in CHIPS.keys) if (c in view.chips) left(view.chips - c).size.let { if (it > gives) { drop = c; gives = it } }
        return CatShown(sort(out, view.sort, view.reverse), tabs.mapValues { it.value.size }, hidden, drop, gives, if (out.isEmpty()) "" else note)
    }
}
