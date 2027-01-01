package dev.jester.agent

import java.time.LocalDate

/** Per-model metadata. Same fields and lookup order as jester_core.config.ModelInfo. */
data class ModelInfo(
    val provider: String,
    val model: String,
    var vision: Boolean = false,
    var coords: String = "none",
    var promptStyle: String = "json",
    var priceIn: Double? = null,
    var priceOut: Double? = null,
    var free: Boolean = false,
    var jsonMode: Boolean = false,
    var maxImageEdge: Int? = null,
    var priceChanges: List<Map<String, Any?>> = emptyList(),
    var hosts: List<Map<String, Any?>> = emptyList(),
    var routing: Map<String, Any?>? = null,
    var cache: String = "none",
    var extraBody: Map<String, Any?>? = null,
    var alias: String? = null,
    /** A decision model: answers typed questions (OpenRouter's Decisions API), never chats. */
    var decisions: Boolean = false,
) {
    val ref: String get() = "$provider:$model"

    /** USD per 1M tokens (in, out): the serving host, else the first routed host, else the dated base price. */
    fun priceFor(servedBy: String? = null, today: LocalDate = LocalDate.now()): Pair<Double?, Double?> {
        if (free) return 0.0 to 0.0
        if (hosts.isNotEmpty()) {
            var host = matchHost(hosts, servedBy)
            if (host == null) host = (routing?.get("order") as? List<*>)?.firstOrNull()?.let { matchHost(hosts, it.toString()) }
            val hi = host?.num("price_in"); val ho = host?.num("price_out")
            if (hi != null && ho != null) return hi to ho
        }
        var pin = priceIn; var pout = priceOut
        val day = today.toString()
        for (ch in priceChanges.sortedBy { it.str("effective_from") }) {
            if (ch.str("effective_from") <= day) {
                if ("price_in" in ch) pin = ch.num("price_in")
                if ("price_out" in ch) pout = ch.num("price_out")
            }
        }
        return pin to pout
    }

    fun priceLabel(): String {
        val (pin, pout) = priceFor()
        if (pin == null || pout == null) return "price unknown"
        if (pin == 0.0 && pout == 0.0) return "free"
        return "\$${fmtG(pin)} / \$${fmtG(pout)} per 1M"
    }

    companion object {
        private fun normHost(s: String) = Regex("[^a-z0-9]").replace(s.lowercase().substringBefore("/"), "")

        fun matchHost(hosts: List<Map<String, Any?>>, name: String?): Map<String, Any?>? {
            if (name.isNullOrEmpty()) return null
            val n = normHost(name)
            return hosts.firstOrNull { n == normHost(it.str("slug")) || n == normHost(it.str("name")) }
        }
    }
}

/**
 * Agent configuration: the /spec catalogue, a profile, and user settings. On Android the settings come from the
 * app's preferences and keys from the Android Keystore ([keys] is the only way the agent sees a key).
 */
class AgentConfig(
    val providers: Map<String, Map<String, Any?>>,
    val roles: Map<String, List<String>>,
    val limits: Map<String, Any?> = DEFAULTS.map("limits"),
    val observation: Map<String, Any?> = DEFAULTS.map("observation"),
    val safety: Map<String, Any?> = DEFAULTS.map("safety"),
    val planner: Map<String, Any?> = DEFAULTS.map("planner"),
    /** Your wishes for every task and per app, and your own prompts. The planner reads them; the safety rules don't. */
    val instructions: Map<String, Any?> = emptyMap(),
    val prompts: Map<String, Any?> = emptyMap(),
    val mode: String = "act",
    val profile: String = DEFAULT_PROFILE,
    val modelCache: Map<String, Map<String, Any?>> = emptyMap(),
    val keys: (String) -> String? = { null },
) {
    fun chain(role: String): List<Pair<String, String>> =
        (roles[if (role == "actor") "planner" else role] ?: emptyList()).map { splitRef(it) }.map { (p, m) -> p to resolveModel(p, m) }

    /** The same settings, with a model on this phone doing all the thinking: nothing of a task is sent, and no other model is asked. */
    fun onPhone(m: PhoneModel): AgentConfig = AgentConfig(
        providers + (PhoneProvider.ID to mapOf("kind" to "phone", "local" to true, "billing" to "free", "models" to listOf(
            mapOf("id" to m.id, "vision" to false, "prompt_style" to "mini", "free" to true, "json_mode" to true)))),
        roles.filterKeys { it == "stt" } + mapOf("planner" to listOf(m.ref)),
        limits, observation, safety, planner, instructions, prompts, mode, profile, modelCache, keys)

    /** Expand aliases such as gemini:@free-flash (the newest free-tier Flash the catalogue knows). */
    fun resolveModel(provider: String, model: String): String {
        if (model != FREE_FLASH) return model
        var best: Pair<List<Int>, String>? = null
        val candidates = providers[provider]?.list("models").orEmpty().mapNotNull { it.asMap() }.filter { truthy(it["free_tier"]) } +
            modelCache.filter { (k, v) -> k.startsWith("$provider:") && (v["free_tier"] as? Boolean ?: true) }
                .map { (k, v) -> v + ("id" to k.substringAfter(":")) }
        for (m in candidates) {
            val mm = FLASH_RE.matchEntire(m.str("id")) ?: continue
            val ver = mm.groupValues[1].split(".").map { it.toInt() }
            if (best == null || compareVersions(ver, best.first) > 0) best = ver to m.str("id")
        }
        return best?.second ?: "gemini-flash-latest"
    }

    /** Metadata for a model: user config > catalogue > refreshed cache > heuristics by name. */
    fun modelInfo(provider: String, model0: String): ModelInfo {
        val alias = if (model0.startsWith("@")) model0 else null
        val model = resolveModel(provider, model0)
        val p = providers[provider] ?: emptyMap()
        var entry: MutableMap<String, Any?> = p.list("models").mapNotNull { it.asMap() }.firstOrNull { it["id"] == model }?.toMutableMap()
            ?: mutableMapOf()
        val cached = modelCache["$provider:$model"] ?: emptyMap()
        if (entry.isEmpty()) entry = cached.toMutableMap()
        else if (cached.isNotEmpty()) {
            for (k in listOf("price_in", "price_out", "free")) if (cached[k] != null) entry[k] = cached[k]
            if (cached["price_in"] != null) entry.remove("price_changes")
        }
        val info = heuristics(provider, model, p.str("kind", "openai"))
        fun has(k: String) = entry[k] != null
        if (has("vision")) info.vision = entry["vision"] as Boolean
        if (has("coords")) info.coords = entry.str("coords")
        if (has("prompt_style")) info.promptStyle = entry.str("prompt_style")
        if (has("price_in")) info.priceIn = entry.num("price_in")
        if (has("price_out")) info.priceOut = entry.num("price_out")
        if (has("free")) info.free = entry["free"] as Boolean
        if (has("json_mode")) info.jsonMode = entry["json_mode"] as Boolean
        if (has("max_image_edge")) info.maxImageEdge = entry.num("max_image_edge")?.toInt()
        if (has("price_changes")) info.priceChanges = entry.list("price_changes").mapNotNull { it.asMap() }
        if (has("hosts")) info.hosts = entry.list("hosts").mapNotNull { it.asMap() }
        if (has("routing")) info.routing = entry.map("routing")
        if (has("cache")) info.cache = entry.str("cache")
        if (has("extra_body")) info.extraBody = entry.map("extra_body")
        if (has("decisions")) info.decisions = entry["decisions"] as Boolean
        if (info.coords == "none") cached.str("points").takeIf { it in Coords.CONVENTIONS }?.let { info.coords = it }   // what its own test showed ([Pointing])
        info.alias = alias
        if (truthy(p["local"])) {
            info.priceIn = info.priceIn ?: 0.0
            info.priceOut = info.priceOut ?: 0.0
        }
        if (info.free || model.endsWith(":free") || p["billing"] == "free") {
            info.priceIn = 0.0; info.priceOut = 0.0; info.free = true
        }
        return info
    }

    /** May anything be sent there at all? With one provider chosen for everything, only it and what runs on this phone. */
    fun allows(pid: String): Boolean = allows(safety.str("only_company"), pid, providers)

    /** Build a provider client from the catalogue entry. Throws AuthError when its key is missing. */
    fun buildProvider(providerId: String, client: okhttp3.OkHttpClient? = null): Provider {
        if (!allows(providerId)) throw AuthError("$providerId: you chose one provider for everything, and this isn't it", providerId)
        val p = providers[providerId] ?: throw ProviderError("unknown provider '$providerId'", providerId)
        val keyEnv = p["key_env"] as? String
        val key = keyEnv?.let { keys(it) }?.ifEmpty { null }
        if (keyEnv != null && key == null) throw AuthError("$providerId: no key (add $keyEnv in Settings)", providerId)
        val url = expandUrl(p.str("base_url"))
        val headers = p.map("headers").mapValues { it.value.toString() }
        val timeout = (p.num("timeout_s") ?: limits.num("model_timeout_s") ?: 60.0) * if (p["local"] == true) LOCAL_WAIT else 1
        return when (val kind = p.str("kind", "openai")) {
            "openai" -> if (providerId == "ollama") OllamaProvider(providerId, url, key, headers, timeout, client) else OpenAICompatProvider(providerId, url, key, headers, timeout, client)
            "gemini" -> GeminiProvider(providerId, url, key, headers, timeout, client)
            "anthropic" -> AnthropicProvider(providerId, url, key, headers, timeout, client)
            "fake" -> FakeProvider(providerId)
            else -> throw ProviderError("unknown provider kind '$kind'", providerId)
        }
    }

    private fun expandUrl(url: String) = Regex("\\$\\{(\\w+)\\}").replace(url) { keys(it.groupValues[1]) ?: it.value }

    companion object {
        const val DEFAULT_PROFILE = "instant"
        const val LOCAL_WAIT = 5              // a model on your own computer may first have to be loaded, and reads slowly without a graphics card
        const val FREE_FLASH = "@free-flash"
        private val OFF_OK = setOf("chooser", "chooser_vision", "grounder")       // an empty list turns these jobs off
        private val DECIDERS = Regex("liquid/d1|/jev-\\d|decider|decision")
        private val FLASH_RE = Regex("^gemini-(\\d+(?:\\.\\d+)*)-flash$")

        val DEFAULTS: Map<String, Any?> = mapOf(
            "limits" to mapOf("max_steps" to 40L, "max_cost_usd" to 0.05, "cost_warn_usd" to 0.03, "max_minutes" to 15L,
                "max_consecutive_failures" to 4L, "max_daily_usd" to 1.0, "unknown_price_per_m" to listOf(5.0, 15.0)),
            "observation" to mapOf("max_edge" to 1280L, "format" to "jpeg", "quality" to 70L, "change_threshold" to 6L,
                "max_elements" to 150L, "send_image" to "auto", "hide_sensitive" to true),
            "planner" to mapOf("max_batch" to 5L, "stream" to true, "second_model" to true, "side_by_side" to true),
            "safety" to mapOf("approval_timeout_s" to 10L, "approval_default" to "cancel", "only_company" to "", "other_company" to "ask", "extra_risk_words" to emptyMap<String, Any?>()),
        )

        fun profiles(): Map<String, Any?> = Spec.catalog().map("profiles")

        /**
         * Catalogue + chosen profile + user overrides (a map shaped like config.toml: limits, observation,
         * planner, safety, roles, providers). Validated against spec/schema/model-config.schema.json.
         */
        fun load(user: Map<String, Any?> = emptyMap(), profile: String? = null, modelCache: Map<String, Map<String, Any?>> = emptyMap(),
                 keys: (String) -> String? = { null }): AgentConfig {
            if (user.isNotEmpty()) Spec.validate("model-config", user)
            val profs = profiles()
            val name = profile ?: (user["profile"] as? String) ?: DEFAULT_PROFILE
            val prof = profs[name].asMap() ?: throw IllegalArgumentException("unknown profile '$name'; choose one of: ${profs.keys.joinToString()}")
            val roles = prof.map("roles").mapValues { (_, v) -> v.asList()!!.map { it.toString() } }.toMutableMap()
            val userRoles = user.map("roles").toMutableMap()
            if (userRoles["actor"] != null && userRoles["planner"] == null) userRoles["planner"] = userRoles["actor"]
            userRoles.remove("actor")
            for ((r, refs) in userRoles) { val l = refs.asList(); if (l != null && (l.isNotEmpty() || r in OFF_OK)) roles[r] = l.map { it.toString() } }
            @Suppress("UNCHECKED_CAST")
            val providers = (deepCopy(Spec.catalog().map("providers")) as Map<String, Any?>).mapValues { it.value.asMap()!! }
                .filterValues { !truthy(it["desktop_only"]) }.toMutableMap()
            for ((pid, pover0) in user.map("providers")) {
                val pover = pover0.asMap() ?: continue
                val base = providers[pid] ?: mapOf("kind" to "openai", "base_url" to "", "key_env" to null, "models" to emptyList<Any?>())
                val models = LinkedHashMap<String, Map<String, Any?>>()
                base.list("models").mapNotNull { it.asMap() }.forEach { models[it.str("id")] = it }
                pover.list("models").mapNotNull { it.asMap() }.forEach { models[it.str("id")] = (models[it.str("id")] ?: emptyMap()) + it }
                providers[pid] = base + pover.filterKeys { it != "models" } + ("models" to models.values.toList())
            }
            fun section(k: String) = merge(DEFAULTS.map(k), user.map(k))
            val only = section("safety").str("only_company")
            if (only.isNotEmpty()) {
                roles.replaceAll { _, refs -> refs.filter { allows(only, splitRef(it).first, providers) } }
                if (roles["planner"].isNullOrEmpty()) roles["planner"] = ownPlanner(only, providers)
            }
            return AgentConfig(providers, roles, section("limits"), section("observation"), section("safety"), section("planner"),
                user.map("instructions"), user.map("prompts"), user["mode"] as? String ?: "act", name, modelCache, keys)
        }

        internal fun allows(only: String, pid: String, providers: Map<String, Map<String, Any?>>): Boolean =
            only.isEmpty() || pid in setOf(only, "local", "system", "phone") || providers[pid]?.str("kind") == "fake" ||
                runCatching { java.net.URI(providers[pid]?.str("base_url") ?: "").host }.getOrNull() in setOf("localhost", "127.0.0.1", "[::1]")

        /** What plans when your list has nothing from the one provider you chose: what Jester's own profiles use there, else its first model. */
        private fun ownPlanner(pid: String, providers: Map<String, Map<String, Any?>>): List<String> {
            for (prof in profiles().values) {
                val mine = prof.asMap()?.map("roles")?.list("planner").orEmpty().map { it.toString() }.filter { splitRef(it).first == pid }
                if (mine.isNotEmpty()) return mine
            }
            return providers[pid]?.list("models").orEmpty().mapNotNull { it.asMap() }.sortedBy { it["vision"] != true }.take(1).map { "$pid:${it.str("id")}" }
        }

        fun splitRef(ref: String): Pair<String, String> {
            require(":" in ref) { "model reference '$ref' must look like provider:model" }
            return ref.substringBefore(":").trim() to ref.substringAfter(":").trim()
        }

        private fun merge(base: Map<String, Any?>, over: Map<String, Any?>): Map<String, Any?> {
            val out = LinkedHashMap(base)
            for ((k, v) in over) {
                val b = out[k]
                out[k] = if (v is Map<*, *> && b is Map<*, *>) merge(b.asMap()!!, v.asMap()!!) else deepCopy(v)
            }
            return out
        }

        private fun compareVersions(a: List<Int>, b: List<Int>): Int {
            for (i in 0 until minOf(a.size, b.size)) if (a[i] != b[i]) return a[i].compareTo(b[i])
            return a.size.compareTo(b.size)
        }

        private val QWEN25 = Regex("qwen2\\.?5[-_]?vl")
        private val NORM1000 = Regex("qwen3[-_.]?vl|gui-owl|qwen4|mai-ui|ui-agent")
        private val VISION = Regex("vision|[-_.]vl\\b|vl[-_:]|llava|pixtral|gemma-?3|gpt-4o|gpt-4\\.1|gpt-5|gpt-6|\\bo[34]\\b|grok-.*vision|llama-4|scout|maverick|qwen3\\.\\d")

        /** Best guesses for models not in the catalogue. */
        fun heuristics(provider: String, model: String, kind: String): ModelInfo {
            val m = model.lowercase()
            val i = ModelInfo(provider, model)
            if (provider == "openrouter" && DECIDERS.containsMatchIn(m)) return i.apply { decisions = true; vision = "ultra" in m }
            when {
                "ui-tars" in m || "uitars" in m -> {
                    i.vision = true; i.promptStyle = "uitars"
                    i.coords = if ("1.5" in m || "1_5" in m) "pixels_qwen_resized" else "norm1000"
                }
                "autoglm" in m -> { i.vision = true; i.coords = "norm1000"; i.promptStyle = "autoglm" }
                kind == "anthropic" -> { i.vision = true; i.coords = "pixels_sent" }
                kind == "gemini" || m.startsWith("gemini") || m.startsWith("google/gemini") -> { i.vision = true; i.coords = "norm1000_yx" }
                kind == "fake" -> { i.vision = true; i.coords = "none" }
                QWEN25.containsMatchIn(m) -> { i.vision = true; i.coords = "pixels_qwen_resized" }
                NORM1000.containsMatchIn(m) -> { i.vision = true; i.coords = "norm1000" }
                VISION.containsMatchIn(m) -> i.vision = true
            }
            return i
        }
    }
}
