package dev.jester.agent

import okhttp3.OkHttpClient
import java.util.concurrent.ConcurrentHashMap

/**
 * Ollama's own chat API (POST /api/chat); see core/jester_core/providers/ollama.py. Its OpenAI-compatible one can't be told how long a
 * question may be, and drops the beginning of a longer one without a word. Here Jester says the length, asks Ollama to refuse rather than
 * cut, and gives more room when it does. A server at that address that isn't Ollama is asked the usual way.
 */
class OllamaProvider(id: String, baseUrl: String, apiKey: String? = null, headers: Map<String, String> = emptyMap(),
                     timeoutS: Double = 60.0, client: OkHttpClient? = null) : OpenAICompatProvider(id, baseUrl, apiKey, headers, timeoutS, client) {
    @Volatile internal var native = true
    private val room = ConcurrentHashMap<String, Int>()

    /** More room for this model from now on. False when there is no more to give. */
    private fun more(req: ModelRequest, tokens: Int): Boolean {
        val now = room[req.model] ?: ROOM
        var want = now
        val need = if (tokens > 0) tokens + req.maxTokens else now * 2
        while (want < MOST && want < need) want *= 2
        room[req.model] = want
        return want > now
    }

    private fun nativeBody(req: ModelRequest, stream: Boolean, think: Boolean): Map<String, Any?> {
        val extra = LinkedHashMap(req.extraBody ?: emptyMap())
        val effort = extra.remove("reasoning_effort")
        if (effort != null) extra.putIfAbsent("think", effort != "none")
        if (!think) extra.remove("think")
        val options = linkedMapOf<String, Any?>("num_ctx" to (room[req.model] ?: ROOM).toLong(), "num_predict" to req.maxTokens.toLong(),
            "temperature" to req.temperature)
        extra.remove("options").asMap()?.let { options.putAll(it) }
        extra["model"] = req.model; extra["stream"] = stream; extra["truncate"] = false; extra["options"] = options
        extra["messages"] = req.messages.map { m ->
            linkedMapOf<String, Any?>("role" to m.role, "content" to m.text).also { if (m.images.isNotEmpty()) it["images"] = m.images.map { i -> i.base64 } }
        }
        if (req.jsonMode) extra["format"] = "json"
        return extra
    }

    private fun send(req: ModelRequest, stream: Boolean, think: Boolean, onDelta: (String) -> Unit): ModelResponse {
        val t0 = System.nanoTime()
        val text = StringBuilder()
        var ttft: Double? = null
        var last: Map<String, Any?>? = null
        var first = true
        post("${baseUrl.trimEnd('/').removeSuffix("/v1")}/api/chat", nativeBody(req, stream, think), req) { r ->
            val src = r.body?.source() ?: throw ProviderError("$id: unexpected response shape", id)
            while (true) {
                val line = src.readUtf8Line() ?: break
                if (line.isBlank()) continue
                val part = Json.parseOrNull(line).asMap()
                if (first && (part == null || OLLAMAS.none { it in part })) throw BadRequest("$id: this isn't Ollama's API", id, 404)
                first = false
                if (part == null) throw ProviderError("$id: unexpected response shape", id)
                part["error"]?.let { if (truthy(it)) throw ProviderError("$id: ${pyStr(it).take(200)}", id) }
                val new = part.map("message")["content"] as? String
                if (!new.isNullOrEmpty()) {
                    if (ttft == null) ttft = (System.nanoTime() - t0) / 1e6
                    text.append(new)
                    onDelta(new)
                }
                if (part["done"] == true) last = part
            }
        }
        val end = last ?: throw ProviderError("$id: the answer broke off", id)
        val asked = (end.num("prompt_eval_count") ?: 0.0).toLong()
        if (asked + req.maxTokens > (room[req.model] ?: ROOM)) more(req, asked.toInt())     // it fitted, but a long answer next time wouldn't
        return ModelResponse(text.toString(), id, end.str("model").ifEmpty { req.model },
            TokenUsage(asked, (end.num("eval_count") ?: 0.0).toLong()), (System.nanoTime() - t0) / 1e6, null, ttft)
    }

    /** Null: not Ollama at that address. Nothing has been passed on when it is refused, so asking again is safe. */
    private fun ask(req: ModelRequest, stream: Boolean, onDelta: (String) -> Unit): ModelResponse? {
        var think = true
        while (native) {
            try { return send(req, stream, think, onDelta) } catch (e: BadRequest) {
                val said = e.message.orEmpty()
                val long = TOO_LONG.find(said)
                if (long != null) {
                    if (more(req, long.groupValues[1].toIntOrNull() ?: 0)) continue
                    throw BadRequest("$id: this is too long for ${req.model}", id, e.status)
                }
                if (think && "does not support thinking" in said) { think = false; continue }
                if (e.status != 404 || "model" in said) throw e
                native = false                    // LM Studio, llama.cpp and others at this address
            }
        }
        return null
    }

    private fun old(req: ModelRequest): ModelRequest {
        val extra = LinkedHashMap(req.extraBody ?: emptyMap())
        if (extra.remove("think") == false) extra.putIfAbsent("reasoning_effort", "none")
        extra.remove("options")
        return ModelRequest(req.messages, req.model, req.maxTokens, req.temperature, req.jsonMode, req.timeoutS, req.routing,
            req.cacheControl, extra.ifEmpty { null })
    }

    override fun doComplete(req: ModelRequest): ModelResponse = ask(req, false) {} ?: super.doComplete(old(req))
    override fun stream(req: ModelRequest, onDelta: (String) -> Unit): ModelResponse = ask(req, true, onDelta) ?: super.stream(old(req), onDelta)

    companion object {
        const val ROOM = 8192               // tokens for question and answer. Each doubling costs memory, and Ollama loads the model again for it
        const val MOST = 131072
        private val OLLAMAS = listOf("message", "done", "error")      // some servers answer every address, in their own way
        private val TOO_LONG = Regex("\\((\\d+) tokens\\) exceeds the available context size|exceeds? .{0,40}context", RegexOption.IGNORE_CASE)
    }
}
