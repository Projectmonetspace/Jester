package dev.jester.agent

/**
 * How hard an OpenRouter model may "think" before it answers. Mirrors core/jester_core/reasoning.py.
 *
 * Many models (DeepSeek V4.1 Flash, Qwen4) reason at high effort unless the request says otherwise, which
 * turns a one-second step into ten and bills the hidden thinking as output. Jester asks for no reasoning where
 * a model allows it, and the lowest effort where reasoning can't be turned off. Setting: planner.reasoning_effort
 * (off, low, high, default). What each model allows comes from OpenRouter's public model list.
 */
object Reasoning {
    val EFFORT_ORDER = listOf("none", "minimal", "low", "medium", "high", "xhigh", "max")

    /** The `reasoning` field to send, or null to send nothing. [meta] is the model's `reasoning` block. */
    fun param(meta: Map<String, Any?>?, setting: String = "off"): Map<String, Any?>? {
        if (setting == "default") return null
        val m = meta ?: emptyMap()
        val offered = (m["supported_efforts"] as? List<*>)?.map { it.toString() } ?: emptyList()
        val efforts = EFFORT_ORDER.filter { it in offered }
        if (m["mandatory"] == true) {
            val lowest = efforts.firstOrNull { it != "none" } ?: return null
            return linkedMapOf("effort" to lowest, "exclude" to true)
        }
        if (m.isNotEmpty() && m["default_enabled"] != true && setting == "off") return null
        var want = when (setting) { "off" -> "none"; "high" -> "high"; else -> "low" }
        if (efforts.isNotEmpty() && want !in efforts) {
            want = efforts.firstOrNull { EFFORT_ORDER.indexOf(it) >= EFFORT_ORDER.indexOf(want) } ?: efforts.last()
        }
        return linkedMapOf("effort" to want, "exclude" to true)
    }

    @Volatile private var meta: Map<String, Map<String, Any?>>? = null
    @Volatile private var retryAt = 0L

    /** Loads OpenRouter's model list; the app sets it (tests leave it null, so nothing is fetched). */
    @Volatile var loader: (() -> List<Map<String, Any?>>)? = null

    fun remember(models: List<Map<String, Any?>>) {
        meta = models.mapNotNull { m -> (m["id"] as? String)?.let { id -> id to ((m["reasoning"] as? Map<*, *>)
            ?.entries?.associate { (k, v) -> k.toString() to v } ?: emptyMap()) } }.toMap()
    }

    /** The model's reasoning block, or null when it can't be found out right now. */
    fun modelMeta(id: String): Map<String, Any?>? {
        meta?.let { return it[id] }
        val load = loader ?: return null
        if (System.currentTimeMillis() < retryAt) return null
        return try { remember(load()); meta?.get(id) } catch (e: Exception) {
            retryAt = System.currentTimeMillis() + 600_000  // offline: not on every step
            null
        }
    }

    fun reset() { meta = null; retryAt = 0L; loader = null }
}
