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

    /** The `reasoning` field to send, or null to send nothing. [meta] is the model's `reasoning` block.
     *  Off is effort "none" where the model lists it, else OpenRouter's `{"enabled": false}`. */
    fun param(meta: Map<String, Any?>?, setting: String = "off"): Map<String, Any?>? {
        if (setting == "default") return null
        val m = meta ?: emptyMap()
        val offered = (m["supported_efforts"] as? List<*>)?.map { it.toString() } ?: emptyList()
        val efforts = EFFORT_ORDER.filter { it in offered }
        val usable = efforts.filter { it != "none" }
        if (setting == "high") {
            val e = efforts.firstOrNull { EFFORT_ORDER.indexOf(it) >= EFFORT_ORDER.indexOf("high") } ?: efforts.lastOrNull() ?: "high"
            return linkedMapOf("effort" to e, "exclude" to true)
        }
        if (m["mandatory"] == true) {
            val lowest = usable.firstOrNull() ?: return null   // can't be turned off: its lowest effort
            return linkedMapOf("effort" to lowest, "exclude" to true)
        }
        if (setting == "off") {
            if (m.isNotEmpty() && m["default_enabled"] != true) return null
            return if ("none" in efforts) linkedMapOf("effort" to "none") else linkedMapOf("enabled" to false)
        }
        val atMostLow = usable.lastOrNull { EFFORT_ORDER.indexOf(it) <= EFFORT_ORDER.indexOf("low") } ?: usable.firstOrNull() ?: "low"
        return linkedMapOf("effort" to atMostLow, "exclude" to true)
    }

    /** What to retry with when a host refuses the reasoning field: off becomes a low effort; anything else is dropped. */
    fun softer(sent: Map<String, Any?>?): Map<String, Any?>? =
        if (sent?.get("enabled") == false || sent?.get("effort") == "none") linkedMapOf("effort" to "low", "exclude" to true) else null

    @Volatile private var meta: Map<String, Map<String, Any?>>? = null
    @Volatile private var retryAt = 0L

    /** Loads OpenRouter's model list; the app sets it (tests leave it null, so nothing is fetched). */
    @Volatile var loader: (() -> List<Map<String, Any?>>)? = null

    @Volatile private var names: Map<String, String> = emptyMap()

    /** What OpenRouter calls a model, or null before its list has been read. */
    fun nameOf(id: String): String? = names[id]

    fun remember(models: List<Map<String, Any?>>) {
        names = models.mapNotNull { m -> (m["id"] as? String)?.let { id -> (m["name"] as? String)?.takeIf { it.isNotBlank() }?.let { id to it } } }.toMap()
        meta = models.mapNotNull { m -> (m["id"] as? String)?.let { id -> id to ((m["reasoning"] as? Map<*, *>)
            ?.entries?.associate { (k, v) -> k.toString() to v } ?: emptyMap()) } }.toMap()
    }

    /** Read the list in the background, as the app does: it is a megabyte, and the first step of a task must not wait for it. */
    @Volatile var background = false
    private val warming = java.util.concurrent.atomic.AtomicBoolean()

    fun warm() {
        if (meta != null || loader == null || System.currentTimeMillis() < retryAt || !warming.compareAndSet(false, true)) return
        Thread({ try { read("") } finally { warming.set(false) } }, "jester-model-list").apply { isDaemon = true; start() }
    }

    /** The model's reasoning block, or null when it can't be found out right now. */
    fun modelMeta(id: String): Map<String, Any?>? {
        if (background) { warm(); return meta?.get(id) }
        return read(id)
    }

    private fun read(id: String): Map<String, Any?>? {
        meta?.let { return it[id] }
        val load = loader ?: return null
        if (System.currentTimeMillis() < retryAt) return null
        return try { remember(load()); meta?.get(id) } catch (e: Exception) {
            retryAt = System.currentTimeMillis() + 600_000  // offline: not on every step
            null
        }
    }

    fun reset() { meta = null; names = emptyMap(); retryAt = 0L; loader = null; background = false }
}
