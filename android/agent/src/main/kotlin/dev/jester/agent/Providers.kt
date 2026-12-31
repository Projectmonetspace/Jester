package dev.jester.agent

import okhttp3.Call
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.io.InterruptedIOException
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

// Provider-neutral request/response types and errors. Port of jester_core/providers.

class ModelImage(val base64: String, val mime: String = "image/jpeg", val width: Int = 0, val height: Int = 0)

class Message(val role: String, val text: String = "", val images: List<ModelImage> = emptyList(), val cache: Boolean = false)

class ModelRequest(
    val messages: List<Message>,
    val model: String,
    val maxTokens: Int = 600,
    val temperature: Double = 0.2,
    val jsonMode: Boolean = false,
    val timeoutS: Double = 60.0,
    val routing: Map<String, Any?>? = null,
    val cacheControl: Boolean = false,
    val extraBody: Map<String, Any?>? = null,
    /** The JSON Schema the answer must follow; only the model on the phone reads it. */
    val schema: String? = null,
) {
    /** Ends this call and no other one of the provider. Null: not on its way, or the provider can't. */
    @Volatile var abort: (() -> Unit)? = null
}

/** [reasoning]: hidden thinking, billed as output (part of [tokensOut]). */
/** [cacheRead], [cacheWrite]: parts of [tokensIn] with a price of their own (Anthropic): 0.1 and 1.25 of the usual one. */
class TokenUsage(val tokensIn: Long = 0, val tokensOut: Long = 0, val costUsd: Double? = null, val reasoning: Long = 0,
                 val cacheRead: Long = 0, val cacheWrite: Long = 0)

class ModelResponse(
    val text: String,
    val provider: String,
    val model: String,
    val usage: TokenUsage = TokenUsage(),
    var latencyMs: Double = 0.0,
    val servedBy: String? = null,
    var ttftMs: Double? = null,
)

/**
 * A reply from OpenRouter's Decisions API: typed answers with calibrated probabilities, no prose. Read it with
 * [choice] and [yes]: a refusal, a missing key or an unexpected type reads as "not answered" (confidence 0).
 */
class Decision(val answers: Map<String, Any?>, val provider: String, val model: String, val usage: TokenUsage = TokenUsage(),
               val latencyMs: Double = 0.0, val servedBy: String? = null) {
    fun choice(key: String): Pair<String?, Double> {
        val a = answers[key].asMap() ?: return null to 0.0
        val pick = a["choice"] as? String
        if (a["type"] != "choice" || pick == null) return null to 0.0
        val conf = (a["confidence"] as? Number)?.toDouble() ?: (a["probabilities"].asMap()?.get(pick) as? Number)?.toDouble() ?: 0.0
        return pick to conf
    }

    /** (probability that it's true, confidence); (null, 0) when not answered. */
    fun yes(key: String): Pair<Double?, Double> {
        val a = answers[key].asMap() ?: return null to 0.0
        if (a["type"] != "noul" && a["type"] != "predicate") return null to 0.0
        val p = (a["noul"] as? Number)?.toDouble() ?: return null to 0.0
        return p to ((a["confidence"] as? Number)?.toDouble() ?: maxOf(p, 1 - p))
    }
}

/** A provider call failed; the router tries the next model in the chain. */
open class ProviderError(message: String, val provider: String = "", val status: Int? = null) : Exception(message)
class RateLimited(message: String, provider: String = "", val retryAfter: Double? = null) : ProviderError(message, provider, 429)
class AuthError(message: String, provider: String = "", status: Int? = null) : ProviderError(message, provider, status)
class BadRequest(message: String, provider: String = "", status: Int? = null) : ProviderError(message, provider, status)

/** Replaces known keys, and anything shaped like a key, with ***. Every log line goes through this. */
object Redact {
    private val known = ConcurrentHashMap.newKeySet<String>()
    private val PATTERNS = listOf(
        Regex("\\b(?:sk|pk|rk|gsk|xai|csk|nvapi|hf|ghp|github_pat|sk-or-v1|sk-ant-api\\d\\d)[-_][A-Za-z0-9_\\-]{12,}") to false,
        Regex("\\bAIza[0-9A-Za-z_\\-]{30,}") to false,
        Regex("(?i)(bearer\\s+)[A-Za-z0-9._\\-]{8,}") to true,
        Regex("(?i)((?:api[_-]?key|x-api-key|x-goog-api-key|token|key)[\"']?\\s*[:=]\\s*[\"']?)[A-Za-z0-9._\\-]{8,}") to true,
    )

    fun remember(secret: String?) { if (secret != null && secret.length >= 8) known += secret }

    /** The saved keys, longest first. */
    internal fun known(): List<String> = known.sortedByDescending { it.length }

    fun apply(text: String): String {
        if (text.isEmpty()) return text
        var t = text
        for (v in known.sortedByDescending { it.length }) t = t.replace(v, "***")
        for ((re, keep) in PATTERNS) t = re.replace(t) { if (keep) it.groupValues[1] + "***" else "***" }
        return t
    }
}

fun parseRetryAfter(v: String?): Double? = v?.trim()?.toDoubleOrNull()?.coerceAtLeast(0.0)

/** Map HTTP status codes onto the error types the router understands. */
fun raiseForStatus(status: Int, body: String, provider: String, retryAfter: String? = null) {
    if (status < 400) return
    val snippet = body.take(300)
    when (status) {
        429 -> throw RateLimited("$provider: rate limited (429) $snippet", provider, parseRetryAfter(retryAfter))
        401, 403 -> throw AuthError("$provider: authentication failed ($status)", provider, status)
        400, 404, 413, 415, 422 -> throw BadRequest("$provider: request rejected ($status) $snippet", provider, status)
        else -> throw ProviderError("$provider: server error ($status) $snippet", provider, status)
    }
}

abstract class Provider(val id: String, baseUrl: String = "", val apiKey: String? = null,
                        val headers: Map<String, String> = emptyMap(), val timeoutS: Double = 60.0) {
    val baseUrl = baseUrl.trimEnd('/')

    init { Redact.remember(apiKey) }

    fun complete(req: ModelRequest): ModelResponse {
        val t0 = System.nanoTime()
        val resp = doComplete(req)
        resp.latencyMs = (System.nanoTime() - t0) / 1e6
        return resp
    }

    /** Deliver text deltas to [onDelta] as they arrive and return the final response. Default: one chunk. */
    open fun stream(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse {
        val resp = complete(req)
        resp.ttftMs = resp.latencyMs
        if (resp.text.isNotEmpty()) onDelta(resp.text)
        return resp
    }

    /** Abort any call in flight (Stop pressed). */
    open fun cancel() {}

    /** Its replies come word by word, so a silence says something. */
    open val streams: Boolean get() = false

    /** The last call got no answer: the next one must not use the same connection. */
    open fun newConnection() {}

    /** Ask a decision model typed questions about [state] (a string, or a list of text and image parts). */
    open fun decide(model: String, state: Any, questions: Map<String, Any?>, timeoutS: Double = this.timeoutS): Decision =
        throw BadRequest("$id: no Decisions API", id)

    protected abstract fun doComplete(req: ModelRequest): ModelResponse
}

/** One pool of connections for the whole app: speech, the models of a task and the next task use the same one. A new connection
 *  costs DNS, TCP and TLS, three or four trips to the server. */
object Net {
    /** After a pause this long the connection may have died without a word (the phone slept or changed networks). Finding that out takes
     *  8 s of unanswered pings, a new connection a few tenths of a second. */
    const val IDLE_MS = 20_000L

    /** How one request went: seconds until it was on its way over a working connection, and from then to the first byte of the answer. */
    class Times(val readyS: Double, val answerS: Double)

    internal var dns: okhttp3.Dns = okhttp3.Dns.SYSTEM
        set(v) { field = v; base = make() }
    internal var clock: () -> Long = System::currentTimeMillis       // goes on while the phone sleeps
    @Volatile private var used = 0L

    /** The last request that was answered. */
    @Volatile var last: Times? = null; private set

    /** Several addresses are tried a quarter of a second apart (fastFallback), as a browser does: home networks with half-working IPv6
     *  are common. The ping notices a connection that dies while it is in use. */
    private fun make() = OkHttpClient.Builder().pingInterval(4, TimeUnit.SECONDS).connectTimeout(6, TimeUnit.SECONDS).fastFallback(true)
        .connectionPool(pool()).dns(dns).eventListenerFactory { Watch() }.build()
    private fun pool() = okhttp3.ConnectionPool(5, 1, TimeUnit.MINUTES)
    @Volatile private var base: OkHttpClient = make()

    private class Watch : okhttp3.EventListener() {
        private var began = 0L; private var sent = 0L
        override fun callStart(call: Call) { began = System.nanoTime() }
        override fun requestHeadersStart(call: Call) { sent = System.nanoTime(); used = clock() }
        override fun responseHeadersStart(call: Call) { last = Times((sent - began) / 1e9, (System.nanoTime() - sent) / 1e9) }
        override fun callEnd(call: Call) { used = clock() }
    }

    /** The next call opens a new connection. Calls that are running keep theirs. */
    @Synchronized fun fresh() {
        val old = base.connectionPool
        base = base.newBuilder().connectionPool(pool()).build()
        old.evictAll()                      // the idle ones: nobody will use them again
    }

    /** For the next request: after a pause, with a new connection. */
    fun client(timeoutS: Double): OkHttpClient {
        synchronized(this) { if (used != 0L && clock() - used > IDLE_MS) { fresh(); used = clock() } }
        return base.newBuilder().callTimeout((timeoutS * 1000).toLong(), TimeUnit.MILLISECONDS).readTimeout((timeoutS * 1000).toLong(), TimeUnit.MILLISECONDS).build()
    }

    internal fun reset() { clock = System::currentTimeMillis; used = 0L; last = null; dns = okhttp3.Dns.SYSTEM }
}

/** Shared OkHttp plumbing for the HTTP providers. */
abstract class HttpProvider(id: String, baseUrl: String, apiKey: String?, headers: Map<String, String>, timeoutS: Double,
                            client: OkHttpClient?) : Provider(id, baseUrl, apiKey, headers, timeoutS) {
    @Volatile private var given = client
    protected val http: OkHttpClient get() = given ?: Net.client(timeoutS)
    private val calls = ConcurrentHashMap.newKeySet<Call>()

    protected abstract fun requestHeaders(): Map<String, String>

    protected fun <T> post(url: String, body: Map<String, Any?>, req: ModelRequest, block: (Response) -> T): T {
        val builder = Request.Builder().url(url).post(Json.write(body).toRequestBody(JSON))
        requestHeaders().forEach { (k, v) -> builder.header(k, v) }
        val call = http.newBuilder().callTimeout((req.timeoutS * 1000).toLong(), TimeUnit.MILLISECONDS).build().newCall(builder.build())
        calls += call
        req.abort = { call.cancel() }
        try {
            return call.execute().use { r ->
                if (r.code >= 400) raiseForStatus(r.code, r.body?.string() ?: "", id, r.header("retry-after"))
                block(r)
            }
        } catch (e: InterruptedIOException) {
            throw ProviderError("$id: timed out", id).also { it.initCause(e) }
        } catch (e: IOException) {
            throw ProviderError("$id: connection failed (${e.javaClass.simpleName})", id).also { it.initCause(e) }
        } finally {
            calls -= call
        }
    }

    /** Read server-sent events, calling [onData] with each `data:` payload until it returns false. */
    protected fun sse(r: Response, onData: (String) -> Boolean) {
        val src = r.body?.source() ?: return
        while (true) {
            val line = src.readUtf8Line() ?: break
            if (!line.startsWith("data:")) continue
            if (!onData(line.substring(5).trim())) break
        }
    }

    override fun cancel() { calls.forEach { it.cancel() } }
    override val streams get() = true

    override fun newConnection() {
        given?.let { given = it.newBuilder().connectionPool(okhttp3.ConnectionPool()).build() } ?: Net.fresh()
    }

    companion object { val JSON = "application/json".toMediaType() }
}

/** OpenAI Chat Completions wire format: OpenRouter, Groq, Ollama, LM Studio, Cerebras, Mistral, OpenAI, … */
open class OpenAICompatProvider(id: String, baseUrl: String, apiKey: String? = null, headers: Map<String, String> = emptyMap(),
                           timeoutS: Double = 60.0, client: OkHttpClient? = null) :
    HttpProvider(id, baseUrl, apiKey, headers, timeoutS, client) {

    override fun requestHeaders(): Map<String, String> = buildMap {
        put("Content-Type", "application/json"); putAll(headers)
        if (!apiKey.isNullOrEmpty()) put("Authorization", "Bearer $apiKey")
    }

    private fun content(m: Message, cacheControl: Boolean): Any {
        if (m.images.isEmpty() && !(cacheControl && m.cache && m.text.isNotEmpty())) return m.text
        val parts = mutableListOf<MutableMap<String, Any?>>()
        if (m.text.isNotEmpty()) parts += linkedMapOf("type" to "text", "text" to m.text)
        if (cacheControl && m.cache && parts.isNotEmpty()) parts.last()["cache_control"] = mapOf("type" to "ephemeral")
        for (im in m.images) parts += linkedMapOf("type" to "image_url", "image_url" to mapOf("url" to "data:${im.mime};base64,${im.base64}"))
        return parts
    }

    fun body(req: ModelRequest, stream: Boolean = false): Map<String, Any?> {
        val body = linkedMapOf<String, Any?>(
            "model" to req.model,
            "messages" to req.messages.map { mapOf("role" to it.role, "content" to content(it, req.cacheControl)) },
            "max_tokens" to req.maxTokens.toLong(),
            "temperature" to req.temperature,
        )
        if (req.jsonMode) body["response_format"] = mapOf("type" to "json_object")
        if (stream) { body["stream"] = true; body["stream_options"] = mapOf("include_usage" to true) }
        if (id == "openrouter") {
            body["usage"] = mapOf("include" to true)
            if (req.routing != null) body["provider"] = req.routing
        }
        req.extraBody?.forEach { (k, v) -> body.putIfAbsent(k, v) }
        return body
    }

    private fun usage(u: Map<String, Any?>) = TokenUsage((u.num("prompt_tokens") ?: 0.0).toLong(),
        (u.num("completion_tokens") ?: 0.0).toLong(), (u["cost"] as? Number)?.toDouble(),
        (u.map("completion_tokens_details").num("reasoning_tokens") ?: 0.0).toLong())

    private fun servedBy(d: Map<String, Any?>) = (d["provider"] as? String)?.ifEmpty { null }

    private fun sentReasoning(req: ModelRequest) = req.extraBody?.containsKey("reasoning") == true

    /** The same request with a gentler reasoning field, for a host that rejects it: "off" becomes a low effort (so
     *  the model doesn't fall back to thinking at length), a low effort is dropped. */
    private fun withoutReasoning(req: ModelRequest): ModelRequest {
        val extra = LinkedHashMap(req.extraBody ?: emptyMap())
        val retry = Reasoning.softer(extra.remove("reasoning").asMap())
        if (retry != null) extra["reasoning"] = retry
        return ModelRequest(req.messages, req.model, req.maxTokens, req.temperature, req.jsonMode, req.timeoutS,
            req.routing, req.cacheControl, extra.ifEmpty { null })
    }

    override fun doComplete(req: ModelRequest): ModelResponse {
        var r = req
        while (true) {
            try { return completeOnce(r) } catch (e: BadRequest) {
                if (!sentReasoning(r)) throw e
                r = withoutReasoning(r)
            }
        }
    }

    private fun completeOnce(req: ModelRequest): ModelResponse = post("$baseUrl/chat/completions", body(req), req) { r ->
        val data = Json.parseOrNull(r.body?.string() ?: "").asMap() ?: throw ProviderError("$id: unexpected response shape", id)
        val msg = data.list("choices").firstOrNull().asMap()?.get("message").asMap()
            ?: throw ProviderError("$id: unexpected response shape", id)
        val text = when (val c = msg["content"]) {
            is String -> c
            is List<*> -> c.joinToString("") { (it.asMap()?.get("text") as? String) ?: "" }
            else -> ""
        }
        ModelResponse(text, id, data.str("model").ifEmpty { req.model }, usage(data.map("usage")), servedBy = servedBy(data))
    }

    /** OpenRouter's Decisions API (POST /api/v1/decisions), separate from chat completions. */
    override fun decide(model: String, state: Any, questions: Map<String, Any?>, timeoutS: Double): Decision {
        if (id != "openrouter") throw BadRequest("$id: no Decisions API", id)
        val t0 = System.nanoTime()
        val body = linkedMapOf<String, Any?>("model" to model, "state" to state, "questions" to questions)
        return post("$baseUrl/decisions", body, ModelRequest(emptyList(), model, timeoutS = timeoutS)) { r ->
            val data = Json.parseOrNull(r.body?.string() ?: "").asMap() ?: throw ProviderError("$id: unexpected decisions reply", id)
            val answers = data["answers"].asMap() ?: throw ProviderError("$id: unexpected decisions reply", id)
            val u = data.map("usage")
            Decision(answers, id, data.str("model").ifEmpty { model },
                TokenUsage((u.num("input_tokens") ?: 0.0).toLong(), (u.num("output_tokens") ?: 0.0).toLong(),
                    (u["cost"] as? Number)?.takeIf { it !is Boolean }?.toDouble()),
                (System.nanoTime() - t0) / 1e6, servedBy(data))
        }
    }

    override fun stream(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse {
        var started = false
        val mark: (String) -> Unit = { started = true; onDelta(it) }
        var r = req
        while (true) {
            try { return streamOnce(r, mark) } catch (e: BadRequest) {
                if (started || !sentReasoning(r)) throw e
                r = withoutReasoning(r)
            }
        }
    }

    private fun streamOnce(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse {
        val t0 = System.nanoTime()
        val text = StringBuilder()
        var u = TokenUsage()
        var model = req.model
        var served: String? = null
        var ttft: Double? = null
        post("$baseUrl/chat/completions", body(req, stream = true), req) { r ->
            sse(r) { payload ->
                if (payload == "[DONE]") return@sse false
                val chunk = Json.parseOrNull(payload).asMap() ?: return@sse true
                chunk["error"]?.let { if (truthy(it)) throw ProviderError("$id: stream error ${pyStr(it).take(200)}", id) }
                model = chunk.str("model").ifEmpty { model }
                served = servedBy(chunk) ?: served
                chunk["usage"].asMap()?.let { u = usage(it) }
                for (ch in chunk.list("choices")) {
                    val delta = ch.asMap()?.map("delta")?.get("content") as? String
                    if (!delta.isNullOrEmpty()) {
                        if (ttft == null) ttft = (System.nanoTime() - t0) / 1e6
                        text.append(delta)
                        onDelta(delta)
                    }
                }
                true
            }
            ModelResponse("", id, model)
        }
        return ModelResponse(text.toString(), id, model, u, (System.nanoTime() - t0) / 1e6, served, ttft)
    }
}

/** Google Gemini generateContent (native API). The key goes in a header, never the URL. */
class GeminiProvider(id: String, baseUrl: String, apiKey: String? = null, headers: Map<String, String> = emptyMap(),
                     timeoutS: Double = 60.0, client: OkHttpClient? = null) :
    HttpProvider(id, baseUrl, apiKey, headers, timeoutS, client) {

    override fun requestHeaders(): Map<String, String> =
        mapOf("x-goog-api-key" to (apiKey ?: ""), "content-type" to "application/json") + headers

    fun body(req: ModelRequest): Map<String, Any?> {
        val system = req.messages.filter { it.role == "system" }.joinToString("\n\n") { it.text }
        val contents = req.messages.filter { it.role != "system" }.map { m ->
            val parts = m.images.map<ModelImage, Map<String, Any?>> { mapOf("inline_data" to mapOf("mime_type" to it.mime, "data" to it.base64)) }.toMutableList()
            if (m.text.isNotEmpty()) parts += mapOf("text" to m.text)
            mapOf("role" to if (m.role == "assistant") "model" else "user", "parts" to parts)
        }
        val gen = linkedMapOf<String, Any?>("maxOutputTokens" to req.maxTokens.toLong(), "temperature" to req.temperature)
        if (req.jsonMode) gen["responseMimeType"] = "application/json"
        val body = linkedMapOf<String, Any?>("contents" to contents, "generationConfig" to gen)
        if (system.isNotEmpty()) body["systemInstruction"] = mapOf("parts" to listOf(mapOf("text" to system)))
        return body
    }

    private fun usage(u: Map<String, Any?>) = TokenUsage((u.num("promptTokenCount") ?: 0.0).toLong(),
        ((u.num("candidatesTokenCount") ?: 0.0) + (u.num("thoughtsTokenCount") ?: 0.0)).toLong())

    private fun modelPath(m: String) = if (m.startsWith("models/")) m else "models/$m"

    private fun texts(cand: Any?): List<String> = cand.asMap()?.map("content")?.list("parts").orEmpty()
        .mapNotNull { p -> p.asMap()?.takeIf { !truthy(it["thought"]) }?.get("text") as? String }

    override fun doComplete(req: ModelRequest): ModelResponse = post("$baseUrl/${modelPath(req.model)}:generateContent", body(req), req) { r ->
        val data = Json.parseOrNull(r.body?.string() ?: "").asMap() ?: throw ProviderError("$id: unexpected response shape", id)
        val cands = data.list("candidates")
        if (cands.isEmpty()) {
            val reason = data.map("promptFeedback").str("blockReason", "no candidates")
            throw ProviderError("$id: empty response ($reason)", id)
        }
        ModelResponse(texts(cands[0]).joinToString(""), id, req.model, usage(data.map("usageMetadata")))
    }

    override fun stream(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse {
        val t0 = System.nanoTime()
        val text = StringBuilder()
        var u = TokenUsage()
        var ttft: Double? = null
        post("$baseUrl/${modelPath(req.model)}:streamGenerateContent?alt=sse", body(req), req) { r ->
            sse(r) { payload ->
                val chunk = Json.parseOrNull(payload).asMap() ?: return@sse true
                chunk["usageMetadata"].asMap()?.let { if (it.isNotEmpty()) u = usage(it) }
                for (cand in chunk.list("candidates")) for (t in texts(cand)) {
                    if (t.isEmpty()) continue
                    if (ttft == null) ttft = (System.nanoTime() - t0) / 1e6
                    text.append(t)
                    onDelta(t)
                }
                true
            }
            ModelResponse("", id, req.model)
        }
        return ModelResponse(text.toString(), id, req.model, u, (System.nanoTime() - t0) / 1e6, null, ttft)
    }
}

/** Anthropic Messages API. */
class AnthropicProvider(id: String, baseUrl: String, apiKey: String? = null, headers: Map<String, String> = emptyMap(),
                        timeoutS: Double = 60.0, client: OkHttpClient? = null) :
    HttpProvider(id, baseUrl, apiKey, headers, timeoutS, client) {

    override fun requestHeaders(): Map<String, String> = mapOf("x-api-key" to (apiKey ?: ""),
        "anthropic-version" to "2023-06-01", "content-type" to "application/json") + headers

    override fun doComplete(req: ModelRequest): ModelResponse {
        val system = req.messages.filter { it.role == "system" }.joinToString("\n\n") { it.text }
        val messages = req.messages.filter { it.role != "system" }.map { m ->
            val content = m.images.map<ModelImage, Map<String, Any?>> {
                mapOf("type" to "image", "source" to mapOf("type" to "base64", "media_type" to it.mime, "data" to it.base64))
            }.toMutableList()
            if (m.text.isNotEmpty()) content += mapOf("type" to "text", "text" to m.text)
            mapOf("role" to m.role, "content" to content)
        }
        val body = linkedMapOf<String, Any?>("model" to req.model, "max_tokens" to req.maxTokens.toLong(),
            "temperature" to req.temperature, "messages" to messages)
        if (system.isNotEmpty()) {
            val cached = req.cacheControl && req.messages.any { it.role == "system" && it.cache }
            body["system"] = if (cached) listOf(mapOf("type" to "text", "text" to system, "cache_control" to mapOf("type" to "ephemeral"))) else system
        }
        return post("$baseUrl/v1/messages", body, req) { r ->
            val data = Json.parseOrNull(r.body?.string() ?: "").asMap() ?: throw ProviderError("$id: unexpected response shape", id)
            val text = data.list("content").mapNotNull { p -> p.asMap()?.takeIf { it["type"] == "text" }?.get("text") as? String }.joinToString("")
            val u = data.map("usage")
            ModelResponse(text, id, data.str("model").ifEmpty { req.model },
                (u.num("cache_read_input_tokens") ?: 0.0).toLong().let { read ->
                    val wrote = (u.num("cache_creation_input_tokens") ?: 0.0).toLong()
                    TokenUsage((u.num("input_tokens") ?: 0.0).toLong() + read + wrote, (u.num("output_tokens") ?: 0.0).toLong(),
                        cacheRead = read, cacheWrite = wrote)
                })
        }
    }
}

/** Offline provider for tests and demos: replays a script of replies (strings, maps or exceptions). Decisions come
 *  from [decisions] (answer maps or exceptions), then [decider]; with neither, every choice is "other". */
class FakeProvider(id: String = "fake", script: List<Any> = emptyList(), val responder: ((ModelRequest) -> String)? = null,
                   decisions: List<Any> = emptyList(),
                   val decider: ((String, Any, Map<String, Any?>) -> Map<String, Any?>)? = null,
                   /** What every reply claims it used; null = counted from the text, at no cost. */
                   private val usage: TokenUsage? = null) : Provider(id) {
    val script = ArrayDeque(script)
    val requests = mutableListOf<ModelRequest>()
    val decisions = ArrayDeque(decisions)
    val decided = mutableListOf<Triple<String, Any, Map<String, Any?>>>()

    override fun decide(model: String, state: Any, questions: Map<String, Any?>, timeoutS: Double): Decision {
        val item = synchronized(this) { decided += Triple(model, state, questions); decisions.removeFirstOrNull() }
        @Suppress("UNCHECKED_CAST")
        val answers: Map<String, Any?> = when {
            item is Exception -> throw item
            item is Map<*, *> -> item as Map<String, Any?>
            decider != null -> decider.invoke(model, state, questions)
            else -> questions.mapValues { (_, q) ->
                if (q.asMap()?.get("type") == "choice") mapOf("type" to "choice", "choice" to "other", "confidence" to 1.0)
                else mapOf("type" to "noul", "noul" to 0.5, "confidence" to 0.5)
            }
        }
        val text = if (state is String) state else (state as? List<*>)?.filterIsInstance<String>()?.joinToString("\n") ?: ""
        return Decision(answers, id, model, TokenUsage((text.length / 4 + 40).toLong(), 0, 0.0))
    }

    override fun doComplete(req: ModelRequest): ModelResponse {
        synchronized(this) { requests += req }
        val item = synchronized(this) { script.removeFirstOrNull() }
        val text = when {
            item is Exception -> throw item
            item is Map<*, *> -> Json.write(item)
            item != null -> item.toString()
            responder != null -> responder.invoke(req)
            else -> Json.write(mapOf("action" to "done", "summary" to "Demo finished", "success" to true))
        }
        val tokensIn = req.messages.sumOf { it.text.length / 4 + 500 * it.images.size }.toLong()
        return ModelResponse(text, id, req.model, usage ?: TokenUsage(tokensIn, maxOf(1, text.length / 4).toLong(), 0.0))
    }
}
