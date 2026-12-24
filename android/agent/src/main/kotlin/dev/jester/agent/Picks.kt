package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.time.LocalDate
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * Model suggestions for the key screen, from OpenRouter's live model list: recommended (first live model of
 * the default profile's planner chain), cheapest, smartest (hand-picked in the catalogue), free, and fastest,
 * known only once the user has pressed "Measure speed". Same rules and answers as
 * jester_core/picks.py, checked against /spec/fixtures/picks.json.
 */
object Picks {
    val LABELS = listOf("recommended", "fastest", "cheapest", "smartest", "free")
    const val BASE_URL = "https://openrouter.ai/api/v1"

    data class Suggestion(val id: String, val name: String, val labels: MutableList<String>, val costTask: Double?,
                          val free: Boolean, val context: Long?, val latencyS: Double?) {
        fun describe(): String {
            val cost = if (free) "free" else costTask?.let { "from $" + String.format(java.util.Locale.US, "%.4f", it) + " per 20-step task" } ?: "price unknown"
            val speed = latencyS?.let { ", " + String.format(java.util.Locale.US, "%.1f", it) + " s reply" } ?: ""
            return labels.joinToString(" · ") { it.replaceFirstChar(Char::uppercase) } + ": $name ($cost$speed)"
        }
    }

    data class KeyInfo(val ok: Boolean, val error: String = "", val hasCredits: Boolean = true, val label: String = "")

    fun rules(catalog: Map<String, Any?> = Spec.catalog()): Map<String, Any?> = catalog.map("openrouter_picks")

    private fun price(m: Map<String, Any?>, k: String): Double? = when (val v = m.map("pricing")[k]) {
        is Number -> v.toDouble()
        is String -> v.toDoubleOrNull()
        else -> null
    }

    fun taskCost(m: Map<String, Any?>, r: Map<String, Any?>): Double? {
        val pin = price(m, "prompt") ?: return null
        val pout = price(m, "completion") ?: return null
        if (pin < 0 || pout < 0) return null
        val t = r.map("step_tokens")
        return r.num("task_steps")!! * (t.num("in")!! * pin + t.num("out")!! * pout)
    }

    fun isFree(m: Map<String, Any?>): Boolean = m.str("id").endsWith(":free") || (price(m, "prompt") == 0.0 && price(m, "completion") == 0.0)

    fun canSee(m: Map<String, Any?>): Boolean {
        val a = m.map("architecture")
        return "image" in a.strings("input_modalities") && a.strings("output_modalities") == listOf("text")
    }

    fun eligible(m: Map<String, Any?>, r: Map<String, Any?>, today: String): Boolean {
        val id = m.str("id")
        if (id.startsWith("~") || id.startsWith("openrouter/") || ":" in id.removeSuffix(":free")) return false
        val params = m.strings("supported_parameters").toSet()
        val exp = m["expiration_date"]?.toString()
        return canSee(m) && ("response_format" in params || "structured_outputs" in params) &&
            (m.num("context_length") ?: 0.0) >= r.num("min_context")!! &&
            !m.map("reasoning").bool("mandatory") &&
            !(exp != null && exp.take(10) <= today)
    }

    fun profileChain(catalog: Map<String, Any?> = Spec.catalog()): List<String> =
        catalog.map("profiles").map(rules(catalog).str("profile")).map("roles").strings("planner")
            .filter { it.startsWith("openrouter:") }.map { it.substringAfter(":") }

    fun suggest(models: List<Map<String, Any?>>, catalog: Map<String, Any?> = Spec.catalog(),
                latency: Map<String, Double?>? = null, today: String = LocalDate.now().toString()): List<Suggestion> {
        val r = rules(catalog)
        val live = LinkedHashMap<String, Map<String, Any?>>()
        models.forEach { m -> m.str("id").takeIf { it.isNotEmpty() }?.let { live[it] = m } }
        val picks = HashMap<String, String>()
        profileChain(catalog).firstOrNull { it in live }?.let { picks["recommended"] = it }
        val usable = live.values.filter { eligible(it, r, today) }.sortedBy { it.str("id") }
        usable.filter { !isFree(it) }.mapNotNull { m -> taskCost(m, r)?.let { it to m.str("id") } }
            .minWithOrNull(compareBy<Pair<Double, String>> { it.first }.thenBy { it.second })?.let { picks["cheapest"] = it.second }
        r.strings("smartest").firstOrNull { it in live }?.let { picks["smartest"] = it }
        (r.strings("free").firstOrNull { it in live } ?: usable.firstOrNull { isFree(it) }?.str("id"))?.let { picks["free"] = it }
        latency?.entries?.mapNotNull { (id, s) -> if (s != null && id in live) s to id else null }
            ?.minWithOrNull(compareBy<Pair<Double, String>> { it.first }.thenBy { it.second })?.let { picks["fastest"] = it.second }

        val out = LinkedHashMap<String, Suggestion>()
        for (label in LABELS) {
            val id = picks[label] ?: continue
            val s = out.getOrPut(id) {
                val m = live.getValue(id)
                Suggestion(id, m.str("name").ifEmpty { id }, mutableListOf(), taskCost(m, r), isFree(m),
                    m.num("context_length")?.toLong(), latency?.get(id))
            }
            s.labels += label
        }
        return out.values.toList()
    }

    fun candidates(suggestions: List<Suggestion>, catalog: Map<String, Any?> = Spec.catalog(),
                   models: List<Map<String, Any?>>? = null): List<String> {
        val ids = suggestions.map { it.id }.toMutableList()
        val live = models?.map { it.str("id") }?.toSet()
        for (id in profileChain(catalog)) if (id !in ids && (live == null || id in live)) ids += id
        return ids
    }

    fun defaultChoice(suggestions: List<Suggestion>, hasCredits: Boolean = true): String? {
        val by = HashMap<String, String>()
        suggestions.forEach { s -> s.labels.forEach { by.putIfAbsent(it, s.id) } }
        if (!hasCredits && "free" in by) return by["free"]
        return by["recommended"] ?: by["cheapest"] ?: by["free"]
    }

    /** Planner chain (and, without credits, grounder chain) for a chosen model, with the profile as fallback. */
    fun rolesFor(choice: String, catalog: Map<String, Any?> = Spec.catalog(), hasCredits: Boolean = true): Map<String, List<String>> {
        val ref = "openrouter:$choice"
        val profile = catalog.map("profiles").map(rules(catalog).str("profile")).map("roles").strings("planner")
        val roles = linkedMapOf("planner" to listOf(ref) + profile.filter { it != ref })
        if (!hasCredits) roles["grounder"] = listOf(ref)
        return roles
    }

    // ------------------------------------------------------------------ network (call off the main thread)

    fun fetchModels(client: OkHttpClient, baseUrl: String = BASE_URL): List<Map<String, Any?>> =
        client.newCall(Request.Builder().url("$baseUrl/models").build()).execute().use { r ->
            if (!r.isSuccessful) throw ProviderError("OpenRouter model list: HTTP ${r.code}", "openrouter", r.code)
            (Json.parse(r.body?.string() ?: "").asMap()?.list("data")?.mapNotNull { it.asMap() } ?: emptyList())
                .also { Reasoning.remember(it) }
        }

    fun keyInfo(key: String, client: OkHttpClient, baseUrl: String = BASE_URL): KeyInfo = try {
        client.newCall(Request.Builder().url("$baseUrl/key").header("Authorization", "Bearer $key").build()).execute().use { r ->
            when {
                r.code == 401 || r.code == 403 -> KeyInfo(false, "OpenRouter rejected this key. Copy it again from openrouter.ai/keys.")
                !r.isSuccessful -> KeyInfo(false, "OpenRouter answered HTTP ${r.code}.")
                else -> {
                    val d = Json.parse(r.body?.string() ?: "").asMap()?.map("data") ?: emptyMap()
                    val remaining = d.num("limit_remaining")
                    KeyInfo(true, "", !d.bool("is_free_tier") && (remaining == null || remaining > 0), d.str("label"))
                }
            }
        }
    } catch (e: Exception) {
        KeyInfo(false, "Couldn't reach OpenRouter (${e.javaClass.simpleName}).")
    }

    /** A speed test's answer. [seconds] is null when the model didn't answer; [costUsd] when the reply didn't say. */
    class Speed(val seconds: Double?, val costUsd: Double?)

    const val MAX_TESTS = 5
    internal const val TEST_IN = 60    // generous: the prompt is about 15 tokens
    internal const val TEST_OUT = 16

    /** The most a speed test of these models can cost, or null when a price isn't known. */
    fun testCost(ids: List<String>, models: List<Map<String, Any?>>): Double? = ids.sumOf { id ->
        val m = models.firstOrNull { it.str("id") == id } ?: return null
        if (isFree(m)) return@sumOf 0.0
        val (i, o) = (price(m, "prompt") ?: return null) to (price(m, "completion") ?: return null)
        if (i < 0 || o < 0) return null
        TEST_IN * i + TEST_OUT * o
    }

    fun testCostText(usd: Double?): String = when {
        usd == null -> "cost unknown"
        usd == 0.0 -> "free"
        usd < 0.0001 -> "under $0.0001"
        else -> "up to $" + String.format(java.util.Locale.US, "%.4f", usd)
    }

    private fun timeOne(key: String, id: String, routing: Any?, client: OkHttpClient, baseUrl: String): Speed {
        val body = linkedMapOf<String, Any?>("model" to id, "max_tokens" to TEST_OUT.toLong(), "temperature" to 0L,
            "usage" to mapOf("include" to true),
            "messages" to listOf(mapOf("role" to "user", "content" to "Reply with the single word OK.")))
        if (routing != null) body["provider"] = routing
        Reasoning.param(Reasoning.modelMeta(id))?.let { body["reasoning"] = it }  // time it the way Jester calls it
        val req = Request.Builder().url("$baseUrl/chat/completions")
            .header("Authorization", "Bearer $key").header("X-Title", "Jester setup")
            .post(Json.write(body).toRequestBody(HttpProvider.JSON)).build()
        val t0 = System.nanoTime()
        return try {
            client.newCall(req).execute().use { r ->
                val d = Json.parseOrNull(r.body?.string() ?: "").asMap()
                val ok = r.isSuccessful && d?.list("choices")?.isNotEmpty() == true
                Speed(if (ok) (System.nanoTime() - t0) / 1e9 else null, d?.map("usage")?.num("cost"))
            }
        } catch (e: Exception) { Speed(null, null) }
    }

    /**
     * One tiny request, thinking off, to each model (at most [MAX_TESTS]). It costs money, so it runs only when the
     * user presses "Measure speed" or "Test": opening, loading and choosing never come here.
     */
    fun measure(key: String, ids: List<String>, client: OkHttpClient, catalog: Map<String, Any?> = Spec.catalog(),
                baseUrl: String = BASE_URL): Map<String, Speed> {
        require(ids.size <= MAX_TESTS) { "a speed test covers at most $MAX_TESTS models" }
        val routing = catalog.map("providers").map("openrouter").list("models").mapNotNull { it.asMap() }
            .associate { it.str("id") to it["routing"] }
        val c = client.newBuilder().callTimeout(20, TimeUnit.SECONDS).build()
        val pool = Executors.newFixedThreadPool(MAX_TESTS)
        try {
            val futs = ids.associateWith { id -> pool.submit<Speed> { timeOne(key, id, routing[id], c, baseUrl) } }
            return futs.mapValues { it.value.get() }
        } finally { pool.shutdown() }
    }
}
