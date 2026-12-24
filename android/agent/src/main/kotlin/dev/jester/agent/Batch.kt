package dev.jester.agent

/**
 * Planner replies that carry several actions:
 *   {"thought": "...", "plan": "...", "facts": {...}, "actions": [{"action": "click", ...}, {"action": "type", ...}]}
 * A single action object is still accepted. Port of jester_core/grounding/batch.py.
 */
class Batch(var actions: List<Map<String, Any?>>, val plan: String = "", val thought: String = "",
    /** Exact values to keep for the rest of the task, unchecked ([Kept]). */ val facts: Any? = null)

object Batches {
    /** Actions after which nothing else in the same batch may run. */
    val TERMINAL = setOf("done", "ask_user", "look")

    fun strip(text: String?): String {
        val raw = Parse.THINK.replace(text ?: "", "")
        return (Parse.ANSWER.find(raw)?.groupValues?.get(1) ?: raw).trim()
    }

    /** Raw (not yet normalised) action objects from a complete JSON-style reply. */
    fun parse(text: String?): Batch {
        val raw = strip(text)
        if (raw.isEmpty()) throw ParseError("empty reply; reply with one JSON object")
        for (i in raw.indices) {
            if (raw[i] != '{') continue
            val obj = try { Json.decodeAt(raw, i).first.asMap() } catch (e: Json.Error) { null } ?: continue
            val acts = obj["actions"]
            if (acts is List<*>) {
                val list = acts.mapNotNull { it.asMap() }
                if (list.isEmpty()) throw ParseError("\"actions\" is empty; give at least one action")
                return Batch(list, pyStrOrEmpty(obj["plan"]), pyStrOrEmpty(obj["thought"]), obj["facts"])
            }
            if (listOf("action", "type", "name").any { it in obj }) {
                val m = LinkedHashMap(obj)
                val plan = pyStrOrEmpty(m.remove("plan"))
                val facts = m.remove("facts")
                return Batch(listOf(m), plan, pyStrOrEmpty(m["thought"]), facts)
            }
        }
        throw ParseError("no JSON object with an \"actions\" list found; reply with exactly one JSON object")
    }

    /** The plan and the thought of a reply whose actions haven't arrived yet. */
    fun head(text: String): Batch? {
        val raw = strip(text)
        val obj = raw.indices.firstNotNullOfOrNull { i ->
            if (raw[i] != '{') null else try { Json.decodeAt(raw, i).first.asMap() } catch (e: Json.Error) { null }
        } ?: return null
        return Batch(emptyList(), pyStrOrEmpty(obj["plan"]), pyStrOrEmpty(obj["thought"]), obj["facts"])
    }

    private fun pyStrOrEmpty(v: Any?): String = if (truthy(v)) pyStr(v) else ""

    fun looksLikeTextStyle(text: String?): Boolean {
        val raw = strip(text)
        return Regex("^\\s*(do|finish)\\s*\\(").containsMatchIn(raw) || Regex("(?im)^\\s*Action\\s*:").containsMatchIn(raw)
    }
}

/**
 * Feed text deltas; get back each complete raw action object from the "actions" array as soon as it
 * closes. A small JSON scanner that never re-reads text; [finish] parses the whole reply and returns
 * the actions not yet emitted.
 */
class BatchStreamParser {
    private val text = StringBuilder()
    private var pos = 0
    private var depth = 0
    private var inStr = false
    private var esc = false
    private var strStart = -1
    private var awaitColonKey: String? = null
    private var keyForValue: String? = null
    private var arrayDepth: Int? = null
    private var objStart: Int? = null
    var emitted = 0
        private set
    /** Plan, thought and facts, known before the first action: a batch may end before the reply does. */
    var head: Batch? = null

    val full: String get() = text.toString()

    fun feed(delta: String): List<Map<String, Any?>> {
        text.append(delta)
        val out = ArrayList<Map<String, Any?>>()
        val t = text
        while (pos < t.length) {
            val i = pos
            val ch = t[pos++]
            if (inStr) {
                if (esc) esc = false
                else if (ch == '\\') esc = true
                else if (ch == '"') {
                    inStr = false
                    val last = Json.parseOrNull(t.substring(strStart, i + 1)) as? String ?: ""
                    if (depth == 1 && arrayDepth == null) awaitColonKey = last
                }
                continue
            }
            when (ch) {
                '"' -> { inStr = true; strStart = i }
                ':' -> { keyForValue = if (depth == 1) awaitColonKey else null; awaitColonKey = null }
                '{', '[' -> {
                    depth++
                    if (ch == '[' && depth == 2 && keyForValue == "actions" && arrayDepth == null) {
                        arrayDepth = 2
                        head = try { Batches.head(t.substring(0, i) + "[]}") } catch (e: ParseError) { null }
                    }
                    else if (ch == '{' && arrayDepth != null && depth == arrayDepth!! + 1) objStart = i
                    keyForValue = null
                }
                '}', ']' -> {
                    val ad = arrayDepth
                    if (ch == '}' && ad != null && objStart != null && depth == ad + 1) {
                        Json.parseOrNull(t.substring(objStart!!, i + 1)).asMap()?.let { out.add(it) }
                        objStart = null
                    }
                    if (ch == ']' && ad != null && depth == ad) arrayDepth = -1 // closed; ignore anything later
                    depth--
                }
                ',' -> awaitColonKey = null
            }
        }
        emitted += out.size
        return out
    }

    fun finish(): Batch {
        val b = Batches.parse(full)
        b.actions = b.actions.drop(emitted)
        return b
    }
}

/**
 * Pixel grounding: ask a vision model where a described element is, in its own coordinate convention.
 * Used only when the accessibility tree has no usable target.
 */
object Grounder {
    private val FORMATS = mapOf(
        "norm1000" to "Reply with JSON only: {\"x\": X, \"y\": Y} for the centre of the element, where X and Y are " +
            "integers from 0 to 1000 (0,0 is the top-left corner, 1000,1000 the bottom-right).",
        "norm1000_yx" to "Reply with JSON only: {\"box_2d\": [ymin, xmin, ymax, xmax]} around the element, normalised to 0-1000.",
        "norm1" to "Reply with JSON only: {\"x\": X, \"y\": Y} for the centre of the element, as fractions from 0 to 1 " +
            "of the image width and height.",
        "pixels_sent" to "Reply with JSON only: {\"x\": X, \"y\": Y} for the centre of the element, in pixels of this {{w}}x{{h}} image.",
        "pixels_qwen_resized" to "Reply with JSON only: {\"x\": X, \"y\": Y} for the centre of the element, in pixels of the image as you see it.",
    ).let { it + ("none" to it.getValue("norm1")) }

    fun prompt(description: String, info: ModelInfo, platform: String, imageSize: Pair<Int, Int>): String {
        if (info.promptStyle == "uitars") {
            return "Output only the coordinate of one point in your response. What element matches the following task: $description"
        }
        val fmt = (FORMATS[info.coords] ?: FORMATS.getValue("norm1"))
            .replace("{{w}}", imageSize.first.toString()).replace("{{h}}", imageSize.second.toString())
        return Prompts.fill(Spec.loadText("prompts/grounder.md"), mapOf(
            "platform_name" to (Prompts.PLATFORM_NAMES[platform] ?: platform), "description" to description, "format" to fmt)).trim()
    }

    /** (fx, fy) in 0..1, or null when the model says the element is not there. */
    fun parsePoint(text: String?, convention: String, imageSize: Pair<Int, Int>): Pair<Double, Double>? {
        val raw = Parse.THINK.replace(text ?: "", "").trim()
        if (raw.isEmpty()) throw ParseError("empty grounder reply")
        for (i in raw.indices) {
            if (raw[i] != '{') continue
            val obj = try { Json.decodeAt(raw, i).first.asMap() } catch (e: Json.Error) { null } ?: continue
            if (obj["found"] == false) return null
            val pt = pointFrom(obj) ?: continue
            return Coords.toFraction(pt, convFor(obj, convention), imageSize)
        }
        val nums = Parse.NUM.findAll(raw).map { it.value.toDouble() }.toList()
        if (nums.size >= 4 && ("box" in raw.lowercase() || convention == "norm1000_yx")) {
            return Coords.toFraction(nums.take(4), convention, imageSize)
        }
        if (nums.size >= 2) return Coords.toFraction(nums.take(2), convention, imageSize)
        throw ParseError("no coordinates in grounder reply: '${raw.take(80)}'")
    }

    private fun pointFrom(obj: Map<String, Any?>): List<Double>? {
        if ("x" in obj && "y" in obj) {
            val x = num(Coords.middle(obj["x"])); val y = num(Coords.middle(obj["y"]))
            // The numbers in it could mean anything: better none than a wrong place.
            if (x == null || y == null) throw ParseError("cannot read the coordinates in ${pyRepr(obj).take(80)}")
            return listOf(x, y)
        }
        for (k in listOf("box_2d", "point_2d", "bbox", "box", "point", "coordinate", "coords")) {
            val v = obj[k] as? List<*> ?: continue
            if (v.size == 2 || v.size == 4) return v.map { num(it) ?: return null }
        }
        return null
    }

    private fun num(v: Any?): Double? = when (v) {
        is Boolean -> null
        is Number -> v.toDouble()
        is String -> v.trim().toDoubleOrNull()
        else -> null
    }

    /** Keyed x/y are unambiguous; Gemini-style box_2d / point_2d are [y, x]. */
    private fun convFor(obj: Map<String, Any?>, convention: String): String = when {
        "x" in obj && "y" in obj -> if (convention == "norm1000_yx") "norm1000" else convention
        "box_2d" in obj || "point_2d" in obj -> "norm1000_yx"
        else -> convention
    }
}
