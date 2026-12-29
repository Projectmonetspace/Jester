package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.Locale

/** One model that did one job in a task, as the replies reported it. */
class Ran(val role: String, val provider: String, val model: String, val asked: String) {
    var calls = 0
    var tokensIn = 0L
    var tokensOut = 0L
    var thinking = 0L
    var costUsd = 0.0
    var unknownCost = false
    /** Models that should have done it, and why they didn't. */
    val insteadOf = LinkedHashMap<String, String>()
}

/**
 * Which model does which job, in words made from the live settings and the replies, never from a fixed text.
 * Same wording as jester_core/slots.py.
 */
object Slots {
    val TITLES = linkedMapOf("clicker" to "Clicker", "planner" to "Planner", "grounder" to "Pixel finder", "stt" to "Voice")
    private val OF_ROLE = mapOf("chooser" to "clicker", "chooser_vision" to "clicker", "planner" to "planner", "actor" to "planner",
        "grounder" to "grounder", "stt" to "stt")
    private val ROLES = mapOf("clicker" to listOf("chooser", "chooser_vision"), "planner" to listOf("planner"), "grounder" to listOf("grounder"))

    /** All configured first hops, including backup models. Never read keys or display a custom endpoint. */
    fun screenDestinations(cfg: AgentConfig): String {
        val labels = ROLES.values.flatten().flatMap { cfg.roles[it].orEmpty() }.map { ref ->
            if (':' !in ref) return "Unable to verify all providers. Check your model choices."
            when (val provider = ref.substringBefore(':').trim()) {
                "ollama" -> "your configured server"
                else -> KeyCheck.NAMES[provider] ?: "another provider"
            }
        }.distinct()
        return labels.joinToString(", ").ifEmpty { "No screen models configured" }
    }

    fun spendingLimits(cfg: AgentConfig): String {
        fun amount(key: String) = when (val value = JesterSettings.limit(cfg.limits, key)) {
            null -> "no limit"
            0.0 -> "free models only"
            else -> "USD " + value.toBigDecimal().stripTrailingZeros().toPlainString()
        }
        return "Per task, " + amount("max_cost_usd") + ". Per day including cloud speech, " + amount("max_daily_usd") + "."
    }

    /** The jobs you can give to a model on the phone, and what each does. */
    val WHAT = mapOf("clicker" to "picks what to tap next", "planner" to "plans, types and takes the steps the clicker isn't sure of",
        "grounder" to "finds a spot on the screenshot when the app doesn't list its buttons", "stt" to "turns your speech into text")
    val KINDS = mapOf("clicker" to listOf("decision", "chat"), "planner" to listOf("chat"), "grounder" to listOf("chat"), "stt" to listOf("stt"))
    const val MAX_CHAIN = 5
    const val OFF = "off"
    const val POINT_FIRST = "Not every model writes a position the same way, and this one's way isn't known yet: its taps could land in the " +
        "wrong place. Press “Test where it points” first."

    /** "" when the model can do this job, else why not. */
    fun accepts(cfg: AgentConfig, slot: String, m: CatModel): String {
        if (m.kind !in KINDS.getValue(slot)) return if (m.kind == "decision") "A decision model only picks from a list: it can be the clicker, not the planner."
            else "This model does another kind of job."
        if (slot == "grounder") {
            if (!m.vision) return "It can't see screenshots."
            if (cfg.modelInfo(m.provider, m.id).coords == "none") return POINT_FIRST
        }
        if (slot == "stt" && m.provider !in CloudSpeech.ENGINES) return "Jester can't send speech to this provider from the phone."
        return ""
    }

    /** Every model that can be chosen for a job, with the chat models Jester already uses to hear you. */
    fun offers(slot: String, list: CatList): List<CatModel> = list.models.filter { it.kind in KINDS.getValue(slot) } +
        if (slot == "stt") CloudSpeech.OPENROUTER.mapNotNull { list["openrouter:$it"]?.copy(kind = "stt") } else emptyList()

    fun keySaved(cfg: AgentConfig, ref: String) = ref.substringBefore(":").let { it in cfg.providers && keyed(cfg, it) }

    /** A job's models in order, as you or the preset wrote them ([resolved] is what is sent). */
    fun chain(cfg: AgentConfig, slot: String): List<String> =
        if (slot == "stt") cfg.roles["stt"] ?: CloudSpeech.DEFAULTS else cfg.roles[ROLES.getValue(slot).first()].orEmpty()

    fun resolved(cfg: AgentConfig, ref: String): String = AgentConfig.splitRef(ref).let { (p, m) -> "$p:" + cfg.resolveModel(p, m) }

    /** What the preset itself gives a job. */
    fun preset(profile: String, slot: String): List<String> = if (slot == "stt") CloudSpeech.DEFAULTS
        else AgentConfig.profiles().map(profile).map("roles").strings(ROLES.getValue(slot).first())

    /** The choice first, then the fallbacks: your own if you edited them, else the preset's. */
    fun with(ref: String, old: List<String>, preset: List<String>): List<String> {
        val untouched = old.isNotEmpty() && old == (listOf(old[0]) + preset).distinct()
        return (listOf(ref) + if (untouched || old.isEmpty()) preset else old.drop(1)).distinct().take(MAX_CHAIN)
    }

    /**
     * Your own choices as config roles. [chains]: job -> models in order; empty: the preset's; [OFF] alone: nothing does the job.
     * With a screenshot in the request only clickers that can see it are asked.
     */
    fun roles(chains: Map<String, List<String>>, sees: (String) -> Boolean): Map<String, List<String>> {
        val out = linkedMapOf<String, List<String>>()
        for ((slot, refs0) in chains) {
            if (refs0.isEmpty()) continue
            val refs = if (refs0 == listOf(OFF)) emptyList() else refs0
            if (slot == "stt" && refs.isEmpty()) continue
            if (slot == "clicker") { out["chooser"] = refs; out["chooser_vision"] = refs.filter(sees) } else out[slot] = refs
        }
        return out
    }

    /** What the lists say about a model you chose, in the words of the model cache, so the agent uses it rightly. */
    fun facts(m: CatModel): Map<String, Any?> = linkedMapOf<String, Any?>("vision" to m.vision, "free" to m.free, "json_mode" to m.json,
        "decisions" to (m.kind == "decision"), "kind" to m.kind, "free_tier" to m.free).also {
        if (m.kind == "stt") Catalogue.speechPrice(m)?.let { p -> it["price_s"] = p / 60 }
        if (m.kind != "stt" && m.priceIn != null && m.priceOut != null) { it["price_in"] = m.priceIn * 1e6; it["price_out"] = m.priceOut * 1e6 }
    }

    /** Whether Setup keeps the planner you have: one you chose stays while it exists, unless the account can only run free ones. */
    fun keep(planner: List<String>, live: Set<String>, hasCredits: Boolean): Boolean {
        val first = planner.firstOrNull() ?: return false
        if (!first.startsWith("openrouter:")) return first != "gemini:" + AgentConfig.FREE_FLASH      // that one Jester chose, for want of a key
        return first.substringAfter(":") in live && (hasCredits || first.endsWith(":free"))
    }

    private val QUESTION = mapOf("next" to mapOf("type" to "choice", "instructions" to "Which element does the task need?",
        "criteria" to mapOf("e1" to "button 'Send'", "e2" to "button 'Cancel'")))

    /** The most a test of one model can cost, or null when its price isn't known. */
    fun testCost(m: CatModel): Double? = if (m.free) 0.0 else if (m.varies || m.priceIn == null || m.priceOut == null) null
        else Picks.TEST_IN * m.priceIn + (if (m.kind == "decision") 0 else Picks.TEST_OUT) * m.priceOut + m.priceRequest

    /** [modelS]: from the request to its answer. [connectS]: what it took to get the request on its way. */
    data class Took(val modelS: Double, val connectS: Double)

    /** One tiny request, thinking off, only when you press "Test". Null when there was no answer in 20 s. */
    fun test(router: Router, ref: String): Took? {
        val one = listOf(AgentConfig.splitRef(ref))
        val t0 = System.nanoTime()
        fun took() = (System.nanoTime() - t0) / 1e9
        return try {
            if (router.cfg.modelInfo(one[0].first, one[0].second).decisions) router.decide("speed test", "Task: send the message.", QUESTION, { took() > 20 }, one, 20.0)
            else router.complete("speed test", listOf(Message("user", "Reply with the single word OK.")), Picks.TEST_OUT, cancel = { took() > 20 }, temperature = 0.0, chain = one)
            val all = took()
            val ready = Net.last?.readyS?.coerceIn(0.0, all) ?: 0.0
            Took(all - ready, ready)
        } catch (_: Cancelled) { null } catch (_: ProviderError) { null }
    }

    /** Said after a test when the connection, not the model, was what took long. */
    fun connection(s: Double): String = if (s < 1.0) "" else String.format(Locale.US, "Connecting took another %.1f s. That is your network, not the model.", s)

    /** "Qwen4 35B A3B" for openrouter:qwen/qwen4-35b-a3b once the list is loaded, else the id itself. */
    fun display(ref: String): String {
        val id = ref.substringAfter(":")
        val name = if (ref.startsWith("openrouter:")) Reasoning.nameOf(id) else null
        return name?.substringAfter(": ")?.trim()?.ifEmpty { null } ?: id
    }

    private fun keyed(cfg: AgentConfig, pid: String): Boolean {
        val env = cfg.providers[pid]?.get("key_env") as? String ?: return true
        return !cfg.keys(env).isNullOrEmpty()
    }

    /** The model a job's next request goes to: the first in its chain whose key is saved. Null when there is none. */
    fun now(cfg: AgentConfig, slot: String): String? =
        cfg.chain(ROLES.getValue(slot).first()).firstOrNull { (p, _) -> keyed(cfg, p) }?.let { (p, m) -> "$p:$m" }

    /** "Clicker: X · Planner: Y · Voice: Z", from the settings in force. [voice]: what turns speech into text. */
    fun line(cfg: AgentConfig, voice: String): String {
        val planner = now(cfg, "planner")
        val clicker = now(cfg, "clicker")
        return listOf("Clicker: " + (clicker?.let { display(it) } ?: if (planner != null) "the planner" else "no key"),
            "Planner: " + (planner?.let { display(it) } ?: "no key"), "Voice: $voice").joinToString(" · ")
    }

    /** What stops working when a provider's key goes: one line per job that uses it now, with what takes over. */
    fun affected(cfg: AgentConfig, pid: String): List<String> = ROLES.mapNotNull { (slot, roles) ->
        val first = now(cfg, slot)?.takeIf { it.startsWith("$pid:") } ?: return@mapNotNull null
        val next = cfg.chain(roles.first()).firstOrNull { (p, _) -> p != pid && keyed(cfg, p) }
        TITLES[slot] + " uses it (${display(first)}). " + (next?.let { (p, m) -> "Next in line: ${display("$p:$m")}." }
            ?: if (slot == "clicker") "The planner would pick instead." else "Nothing else is set up for this job.")
    }

    private fun why(outcome: String): String {
        val low = outcome.lowercase(Locale.ROOT)
        for ((words, text) in listOf(listOf("no key") to "no key", listOf("rate limit", "cooling") to "busy (rate limit)",
            listOf("timed out", "timeout") to "timed out", listOf("authentication", "401", "403") to "key refused",
            listOf("402", "credit") to "no credits", listOf("connection failed") to "not reachable"))
            if (words.any { it in low }) return text
        return outcome.split(Regex("\\s+")).joinToString(" ").take(60)
    }

    /** One line per model that ran: "Planner: Qwen4 35B A3B · 3 calls · 9.1k tokens · $0.0004". */
    fun ranLines(usage: UsageTracker, voice: List<Ran> = emptyList()): List<String> {
        val order = TITLES.keys.toList()
        val rows = (usage.ran.values + voice).sortedWith(compareBy({ order.indexOf(OF_ROLE[it.role]).let { i -> if (i < 0) 99 else i } }, { -it.calls }))
        // Each pixel finder is asked on its own, so its misses are kept apart.
        rows.filter { it.role == "grounder" }.forEach { r ->
            usage.failed["grounder"]?.forEach { (ref, w) -> if (rows.none { "${it.provider}:${it.model}" == ref }) r.insteadOf[ref] = w } }
        val out = rows.map { r ->
            val title = TITLES[OF_ROLE[r.role]] ?: r.role
            val n = r.tokensIn + r.tokensOut
            val tokens = if (n >= 1000) " · " + String.format(Locale.ROOT, "%.1f", n / 1000.0) + "k tokens" else if (n > 0) " · $n tokens" else ""
            val cost = if (r.unknownCost && r.costUsd == 0.0) "cost unknown" else "$" + String.format(Locale.ROOT, "%.4f", r.costUsd)
            var t = "$title: ${display("${r.provider}:${r.model}")} · ${r.calls} call${if (r.calls != 1) "s" else ""}$tokens · $cost"
            if (r.thinking > 0) t += " · ${r.thinking} thinking tokens"
            if (r.insteadOf.isNotEmpty()) t += " · fallback, because " + missed(r.insteadOf)
            t
        }
        val answered = usage.ran.values.map { it.role }.toSet()
        return out + usage.failed.filterKeys { it !in answered && it in OF_ROLE }.map { (role, whys) ->
            "${TITLES[OF_ROLE[role]]}: didn't answer (${missed(whys)})" + if (OF_ROLE[role] == "clicker") ", so the planner picked" else ""
        }
    }

    private fun missed(m: Map<String, String>) = m.entries.joinToString(", ") { (ref, w) -> "${display(ref)}: ${why(w)}" }
}

/** A provider's key: which one a pasted key looks like, and whether it works. */
object KeyCheck {
    val NAMES = linkedMapOf("openrouter" to "OpenRouter", "sarvam" to "Sarvam", "gemini" to "Google Gemini", "groq" to "Groq",
        "openai" to "OpenAI", "anthropic" to "Anthropic", "deepseek" to "DeepSeek")

    fun name(pid: String) = NAMES[pid] ?: pid.replaceFirstChar { it.uppercase() }

    /** A guess from the prefix, only where the prefix belongs to one provider. The user confirms it. */
    fun guess(v: String): String? = when {
        v.startsWith("sk-or-") -> "openrouter"
        v.startsWith("sk-ant-") -> "anthropic"
        v.startsWith("AIza") -> "gemini"
        v.startsWith("gsk_") -> "groq"
        else -> null
    }

    class Result(val ok: Boolean, val text: String)

    /** Ask the provider, and only that provider, whether a key works. Free: a list, or a request it can only refuse. */
    fun test(pid: String, key: String, client: OkHttpClient, providers: Map<String, Any?> = Spec.catalog().map("providers")): Result {
        val p = providers.map(pid)
        val base = p.str("base_url").trimEnd('/')
        if (pid == "openrouter") return Picks.keyInfo(key, client, base).let {
            Result(it.ok, if (!it.ok) it.error else if (it.hasCredits) "Key works." else "Key works. No credits: only free models will run.") }
        if (base.isEmpty() || "$" in base) return Result(false, "This provider can't be tested from the phone.")
        val b = Request.Builder()
        when {
            // Sarvam's model list is public. An empty speech request is refused either way: 403 for a bad key, 400/422 for a good one.
            pid == "sarvam" -> b.url(base.removeSuffix("/v2") + "/speech-to-text").header("api-subscription-key", key).post(ByteArray(0).toRequestBody())
            p.str("kind") == "gemini" -> b.url("$base/models?pageSize=1").header("x-goog-api-key", key)
            p.str("kind") == "anthropic" -> b.url("$base/v1/models").header("x-api-key", key).header("anthropic-version", "2023-06-01")
            else -> b.url("$base/models").header("Authorization", "Bearer $key")
        }
        return try {
            client.newCall(b.build()).execute().use { r ->
                when {
                    r.code in listOf(401, 403) || (pid == "gemini" && r.code == 400) -> Result(false, "${name(pid)} refused this key.")
                    r.isSuccessful || (pid == "sarvam" && r.code in listOf(400, 422)) -> Result(true, "Key works.")
                    r.code == 402 -> Result(true, "Key works, but the account has no credits.")
                    else -> Result(false, "${name(pid)} answered ${r.code}; try again later.")
                }
            }
        } catch (e: Exception) { Result(false, "Couldn't reach ${name(pid)} (${e.javaClass.simpleName}).") }
    }
}
