package dev.jester.agent

/** The model output could not be turned into a valid action. The message is fed back to the model. */
class ParseError(message: String) : IllegalArgumentException(message)

/**
 * Model output → one normalised, schema-valid Jester action (a port of jester_core/grounding/parse.py).
 *
 * Styles: json (default), uitars ("Thought: …\nAction: click(start_box='(x,y)')"), autoglm
 * ('do(action="Tap", element=[x,y])'). Coordinates become 0..1 fractions using the model's convention.
 */
object Parse {
    val THINK = Regex("(?is)<think>.*?</think>")
    val ANSWER = Regex("(?is)<answer>(.*?)</answer>")
    val NUM = Regex("-?\\d+(?:\\.\\d+)?")
    private val OPPOSITE = mapOf("up" to "down", "down" to "up", "left" to "right", "right" to "left")
    private val TARGET_KEYS = listOf("target", "from", "to")
    private val AUTOGLM_START = Regex("^\\s*(do|finish)\\s*\\(")
    private val UITARS_ACTION = Regex("(?im)^\\s*Action\\s*:")

    fun parseAction(text: String?, platform: String, promptStyle: String = "json", convention: String = "none",
                    imageSize: Pair<Int, Int>? = null): MutableMap<String, Any?> {
        if (text == null || text.isBlank()) throw ParseError("empty reply; reply with one JSON action")
        var raw = THINK.replace(text, "")
        ANSWER.find(raw)?.let { raw = it.groupValues[1] }
        raw = raw.trim()
        var conv = convention
        val action = when {
            promptStyle == "autoglm" || AUTOGLM_START.containsMatchIn(raw) -> { conv = "norm1000"; parseAutoglm(raw) }
            promptStyle == "uitars" || UITARS_ACTION.containsMatchIn(raw) -> parseUitars(raw, platform)
            else -> parseJson(raw)
        }
        return normalise(action, platform, conv, imageSize)
    }

    /** First JSON object in [raw] for which [accept] is true, Python raw_decode style. */
    fun firstObject(raw: String, accept: (Map<String, Any?>) -> Boolean): MutableMap<String, Any?>? {
        for (i in raw.indices) {
            if (raw[i] != '{') continue
            val obj = try {
                Json.decodeAt(raw, i).first
            } catch (e: Json.Error) {
                continue
            }
            val m = obj.asMap() ?: continue
            if (accept(m)) return deepCopy(m).asMap()!!.toMutableMap() as MutableMap<String, Any?>
        }
        return null
    }

    // ------------------------------------------------------------------ JSON style

    private fun parseJson(raw: String): MutableMap<String, Any?> {
        val obj = firstObject(raw) { "action" in it || "type" in it || "name" in it }
            ?: throw ParseError("no JSON object with an \"action\" field found; reply with exactly one JSON object")
        if ("action" !in obj) {
            val t = obj.remove("type")
            obj["action"] = if (truthy(t)) t else obj.remove("name")
        }
        return obj
    }

    // ------------------------------------------------------------------ UI-TARS style

    private val CALL = Regex("^\\s*([A-Za-z_][\\w ]*?)\\s*\\((.*)\\)\\s*$", RegexOption.DOT_MATCHES_ALL)
    private val KW_FALLBACK = Regex("(\\w+)\\s*=\\s*(['\"])(.*?)\\2(?=\\s*,\\s*\\w+\\s*=|\\s*$)", RegexOption.DOT_MATCHES_ALL)

    /** Split name(k='v', ...) into (name, kwargs). Tolerates unescaped quotes inside values. */
    fun callParts(call: String): Pair<String, Map<String, Any?>> {
        val m = CALL.find(call) ?: throw ParseError("cannot read action call: '${call.take(80)}'")
        val name = m.groupValues[1].trim()
        val body = m.groupValues[2]
        PyLiteral.kwargs(body)?.let { return name to it }
        val kw = LinkedHashMap<String, Any?>()
        for (km in KW_FALLBACK.findAll(body)) kw[km.groupValues[1]] = km.groupValues[3]
        return name to kw
    }

    private fun box(v: Any?): List<Double> {
        val nums = flatNumbers(v) ?: NUM.findAll(pyStr(v)).map { it.value.toDouble() }.toList()
        if (nums.size != 2 && nums.size != 4) throw ParseError("bad coordinates ${pyRepr(v)}")
        return nums
    }

    private fun flatNumbers(v: Any?): List<Double>? =
        (v as? List<*>)?.takeIf { l -> l.all { it is Number && it !is Boolean } }?.map { (it as Number).toDouble() }

    private fun parseUitars(raw: String, platform: String): MutableMap<String, Any?> {
        val thought = Regex("(?is)Thought\\s*:(.*?)(?:\\n\\s*Action\\s*:|$)").find(raw)?.groupValues?.get(1)?.trim() ?: ""
        val am = Regex("(?is)Action\\s*:\\s*(.+)$").find(raw) ?: throw ParseError("no 'Action:' line found")
        var call = am.groupValues[1].trim()
        if (")" in call) call = call.substring(0, call.lastIndexOf(')') + 1)
        val (rawName, kw) = callParts(call)
        val name = rawName.lowercase()
        val start = listOf("start_box", "point", "start_point").firstNotNullOfOrNull { kw[it]?.takeIf(::truthy) }
        val end = listOf("end_box", "end_point").firstNotNullOfOrNull { kw[it]?.takeIf(::truthy) }
        val tap = if (platform == "android") "tap" else "click"
        val out: MutableMap<String, Any?> = when (name) {
            "click", "left_single" -> mutableMapOf("action" to tap, "target" to box(start))
            "left_double" -> mutableMapOf("action" to "click", "target" to box(start), "count" to 2L)
            "right_single" -> mutableMapOf("action" to "click", "target" to box(start), "button" to "right")
            "long_press" -> mutableMapOf("action" to "long_press", "target" to box(start))
            "drag", "select" -> mutableMapOf("action" to if (platform == "android") "swipe" else "drag",
                "from" to box(start), "to" to box(end))
            "hotkey" -> mutableMapOf("action" to "hotkey",
                "keys" to pyStr(kw["key"] ?: "").replace("+", " ").split(Regex("\\s+")).filter { it.isNotEmpty() })
            "type" -> {
                var content = pyStr(kw["content"] ?: "")
                val submit = content.endsWith("\n") || content.endsWith("\\n")
                content = content.trimEnd('\n')
                if (content.endsWith("\\n")) content = content.dropLast(2)
                mutableMapOf<String, Any?>("action" to "type", "text" to content).also { if (submit) it["submit"] = true }
            }
            "scroll" -> {
                val direction = pyStr(kw["direction"] ?: "down").lowercase()
                val o: MutableMap<String, Any?> = if (platform == "android")
                    // UI-TARS names the scroll direction; our swipe names the finger movement.
                    mutableMapOf("action" to "swipe", "direction" to (OPPOSITE[direction] ?: direction))
                else mutableMapOf("action" to "scroll", "direction" to direction)
                if (start != null) o["target"] = box(start)
                o
            }
            "open_app" -> mutableMapOf("action" to "open_app", "name" to pyStr(kw["app_name"] ?: ""))
            "press_home" -> mutableMapOf("action" to "home")
            "press_back" -> mutableMapOf("action" to "back")
            "wait" -> mutableMapOf("action" to "wait", "ms" to 1000L)
            "finished" -> mutableMapOf("action" to "done", "summary" to pyStr(kw["content"] ?: ""), "success" to true)
            "call_user" -> mutableMapOf("action" to "ask_user", "question" to "Jester needs you to do this step.", "kind" to "takeover")
            else -> throw ParseError("unknown action '$name'")
        }
        if (thought.isNotEmpty()) out["thought"] = thought
        return out
    }

    // ------------------------------------------------------------------ AutoGLM style

    private fun parseAutoglm(raw: String): MutableMap<String, Any?> {
        val (name, kw) = callParts(raw.trim())
        if (name == "finish") return mutableMapOf("action" to "done", "summary" to pyStr(kw["message"] ?: ""), "success" to true)
        if (name != "do") throw ParseError("unknown call '$name'")
        val out: MutableMap<String, Any?> = when (val act = pyStr(kw["action"] ?: "")) {
            "Tap" -> mutableMapOf("action" to "tap", "target" to kw["element"])
            "Long Press" -> mutableMapOf("action" to "long_press", "target" to kw["element"])
            "Swipe" -> mutableMapOf("action" to "swipe", "from" to kw["start"], "to" to kw["end"])
            "Type", "Type_Name" -> mutableMapOf("action" to "type", "text" to pyStr(kw["text"] ?: ""))
            "Launch" -> mutableMapOf("action" to "open_app", "name" to pyStr(kw["app"] ?: ""))
            "Back" -> mutableMapOf("action" to "back")
            "Home" -> mutableMapOf("action" to "home")
            "Wait" -> {
                val secs = NUM.findAll(pyStr(kw["duration"] ?: "1")).map { it.value.toDouble() }.firstOrNull()
                val ms = if (secs != null) secs * 1000 else 1000.0
                mutableMapOf("action" to "wait", "ms" to minOf(10000.0, maxOf(100.0, ms)).toLong())
            }
            "Take_over" -> mutableMapOf("action" to "ask_user", "question" to pyStr(kw["message"] ?: "Please do this step."), "kind" to "takeover")
            "Interact" -> mutableMapOf("action" to "ask_user", "question" to pyStr(kw["message"] ?: "Which option should I pick?"), "kind" to "question")
            else -> throw ParseError("AutoGLM action '$act' is not supported")
        }
        if ("message" in kw && out["action"] in listOf("tap", "long_press", "swipe", "type")) {
            out["risk"] = "other" // AutoGLM flags sensitive taps by attaching a message
            out["reason"] = pyStr(kw["message"]).take(200)
        }
        return out
    }

    // ------------------------------------------------------------------ normalisation

    private fun elementId(v: Any?): Long = when (v) {
        is Boolean -> if (v) 1L else 0L
        is Number -> v.toLong()
        is String -> v.trim().toLongOrNull() ?: throw ParseError("bad element id '${v}'")
        else -> throw ParseError("bad element id ${pyRepr(v)}")
    }

    private fun fraction(pt: List<Any?>, convention: String, size: Pair<Int, Int>?): Map<String, Any?> {
        val nums = pt.map {
            when (it) {
                is Boolean -> throw ParseError("bad coordinates ${pyRepr(pt)}")
                is Number -> it.toDouble()
                is String -> it.trim().toDoubleOrNull() ?: throw ParseError("bad coordinates ${pyRepr(pt)}")
                else -> throw ParseError("bad coordinates ${pyRepr(pt)}")
            }
        }
        val (fx, fy) = try {
            Coords.toFraction(nums, convention, size)
        } catch (e: IllegalArgumentException) {
            throw ParseError(e.message ?: "bad coordinates")
        }
        return linkedMapOf("x" to pyRound(fx, 4), "y" to pyRound(fy, 4))
    }

    private fun target(v: Any?, convention: String, size: Pair<Int, Int>?): Map<String, Any?> {
        when (v) {
            is Boolean -> throw ParseError("bad target")
            is Long, is Int -> return linkedMapOf("element" to (v as Number).toLong())
            is String -> {
                val s = v.trim().trimStart('[', '#').trimEnd(']')
                if (s.isNotEmpty() && s.all { it.isDigit() }) return linkedMapOf("element" to s.toLong())
                return target(box(v), convention, size)
            }
            is Map<*, *> -> {
                val m = v.asMap()!!
                (m["describe"] as? String)?.trim()?.takeIf { it.isNotEmpty() }?.let { return linkedMapOf("describe" to it.take(200)) }
                for (k in listOf("element", "element_id", "id", "index", "mark")) {
                    if (k in m) return linkedMapOf("element" to elementId(m[k]))
                }
                if ("x" in m && "y" in m) {
                    val pt = listOf(Coords.middle(m["x"]), Coords.middle(m["y"])).let { if (convention == "norm1000_yx") it.reversed() else it } // keyed: unambiguous
                    return fraction(pt, convention, size)
                }
                for (k in listOf("coordinate", "coords", "point", "box", "bbox", "box_2d")) {
                    if (k in m) return target(m[k], convention, size)
                }
                throw ParseError("cannot read target ${pyRepr(v)}")
            }
            is List<*> -> return if (v.size == 1 && (v[0] is Long || v[0] is Int)) target(v[0], convention, size)   // "[12]", the way the list of elements writes it
                                 else fraction(v, convention, size)
            is Double -> return target(listOf(v), convention, size) // fails with a clear message
            else -> throw ParseError("cannot read target ${pyRepr(v)}")
        }
    }

    /** Aliases, platform translation and coordinate conversion, then validation against the spec. */
    fun normalise(action: Map<String, Any?>, platform: String, convention: String = "none",
                  imageSize: Pair<Int, Int>? = null): MutableMap<String, Any?> {
        if (!truthy(action["action"])) throw ParseError("missing \"action\"")
        val a = LinkedHashMap(action)
        val doc = Spec.loadJson("actions.json")
        var name = pyStr(a["action"]).trim().lowercase().replace(" ", "_").replace("-", "_")
        doc.map("aliases")[name].asMap()?.let { alias ->
            name = alias.str("action")
            alias.map("set").forEach { (k, v) -> a.putIfAbsent(k, v) }
        }
        name = doc.map("platform_translation").map(platform).str(name, name)
        val actions = doc.map("actions")
        val options = Spec.platformActions(platform).joinToString(", ")
        val def = actions[name].asMap() ?: throw ParseError("unknown action '$name'; use one of: $options")
        if (platform !in def.strings("platforms")) throw ParseError("'$name' is not available on $platform; use one of: $options")
        a["action"] = name

        if ("target" !in a) {
            val flat = listOf("element", "element_id", "index", "mark").firstOrNull { it in a }
            if (flat != null) a["target"] = linkedMapOf("element" to a.remove(flat))
            else if ("x" in a && "y" in a) a["target"] = linkedMapOf("x" to a.remove("x"), "y" to a.remove("y"))
            else if (a["describe"] is String) a["target"] = linkedMapOf("describe" to a.remove("describe"))
            else listOf("coordinate", "point", "box", "start_box", "position").firstOrNull { it in a }?.let { a["target"] = a.remove(it) }
        }
        if ("start" in a && "from" !in a) a["from"] = a.remove("start")
        if ("end" in a && "to" !in a) a["to"] = a.remove("end")
        for (k in TARGET_KEYS) {
            if (k in a && a[k] != null) a[k] = target(a[k], convention, imageSize)
            else a.remove(k)
        }
        if (name == "hotkey" && a["keys"] is String) {
            a["keys"] = (a["keys"] as String).lowercase().split(Regex("[+\\s]+")).filter { it.isNotEmpty() }
        }
        if (name == "hotkey" && a["keys"] is List<*>) a["keys"] = (a["keys"] as List<*>).map { pyStr(it).lowercase() }
        if ((name == "scroll" || name == "swipe") && a["direction"] is String) a["direction"] = (a["direction"] as String).lowercase()
        if (name == "done") {
            if ("summary" !in a) a["summary"] = a.remove("text")?.takeIf(::truthy) ?: a.remove("message")?.takeIf(::truthy) ?: ""
            a.putIfAbsent("summary", "")
            a.putIfAbsent("success", true)
        }
        if (name == "point") {
            val text = a.remove("text") ?: ""
            if ("label" !in a) a["label"] = text.takeIf(::truthy) ?: a["reason"]?.takeIf(::truthy) ?: "Here"
        }
        if (name == "note" && "text" !in a) {
            a["text"] = a.remove("message")?.takeIf(::truthy) ?: a.remove("label")?.takeIf(::truthy) ?: a["reason"]?.takeIf(::truthy) ?: ""
        }
        if (name == "note" && "shape" in a && a["shape"] !in listOf("circle", "arrow", "box", "underline")) a.remove("shape")
        if (name == "ask_user" && "question" !in a && "text" in a) a["question"] = a.remove("text")
        if ("risk" in a) {
            val risk = pyStr(a["risk"]?.takeIf(::truthy) ?: "none").lowercase()
            val allowed = Spec.loadJson("schema/action.schema.json").map("definitions").map("risk").list("enum")
            a["risk"] = if (risk in allowed) risk else "other"
        }
        for (k in listOf("wait", "ms", "amount", "count")) {
            val v = a[k]
            if (v is Double && v == Math.floor(v) && v.isFinite()) a[k] = v.toLong()
        }
        val allowed = allowedFields(name)
        val out = LinkedHashMap<String, Any?>()
        for ((k, v) in a) if (k in allowed) out[k] = v
        try {
            Spec.validate("action", out)
        } catch (e: SpecError) {
            throw ParseError(e.message ?: "invalid action")
        }
        return out
    }

    private fun allowedFields(name: String): Set<String> {
        val schema = Spec.loadJson("schema/action.schema.json")
        for (clause in schema.list("allOf")) {
            val c = clause.asMap() ?: continue
            if (c.map("if").map("properties").map("action")["const"] == name) {
                return c.map("then").map("propertyNames").strings("enum").toSet()
            }
        }
        return setOf("action")
    }
}

/** Python str() of a JSON-ish value, for messages and string coercion. */
fun pyStr(v: Any?): String = when (v) {
    null -> "None"
    is String -> v
    is Boolean -> if (v) "True" else "False"
    is Double -> if (v == Math.floor(v) && v.isFinite() && Math.abs(v) < 1e16) "${v.toLong()}.0" else v.toString()
    is List<*> -> v.joinToString(", ", "[", "]") { pyRepr(it) }
    is Map<*, *> -> v.entries.joinToString(", ", "{", "}") { "${pyRepr(it.key)}: ${pyRepr(it.value)}" }
    else -> v.toString()
}

fun pyRepr(v: Any?): String = if (v is String) "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'" else pyStr(v)

/**
 * Reads the keyword arguments of a Python call body (`k='v', box=(1, 2), ok=True`) the way
 * `ast.literal_eval` would. Returns null when the body is not valid Python literals, so the
 * caller falls back to a forgiving regex, exactly like the Python parser.
 */
object PyLiteral {
    fun kwargs(body: String): Map<String, Any?>? = try {
        P(body).args()
    } catch (e: IllegalArgumentException) {
        null
    }

    private class P(val s: String) {
        var i = 0

        fun args(): Map<String, Any?> {
            val out = LinkedHashMap<String, Any?>()
            ws()
            while (i < s.length) {
                val save = i
                val ident = ident()
                ws()
                if (ident != null && i < s.length && s[i] == '=' && (i + 1 >= s.length || s[i + 1] != '=')) {
                    i++
                    ws()
                    out[ident] = value()
                } else {
                    i = save
                    value() // positional argument: ast keeps it, we only read keywords
                }
                ws()
                if (i < s.length) {
                    if (s[i] != ',') bad()
                    i++
                    ws()
                }
            }
            return out
        }

        private fun bad(): Nothing = throw IllegalArgumentException("not a literal at $i")

        private fun ws() {
            while (i < s.length && s[i].isWhitespace()) i++
        }

        private fun ident(): String? {
            if (i >= s.length || !(s[i].isLetter() || s[i] == '_')) return null
            val st = i
            while (i < s.length && (s[i].isLetterOrDigit() || s[i] == '_')) i++
            return s.substring(st, i)
        }

        fun value(): Any? {
            ws()
            if (i >= s.length) bad()
            val c = s[i]
            return when {
                c == '\'' || c == '"' -> {
                    val sb = StringBuilder(string())
                    while (true) { // implicit concatenation: 'a' 'b'
                        val save = i
                        ws()
                        if (i < s.length && (s[i] == '\'' || s[i] == '"')) sb.append(string()) else { i = save; break }
                    }
                    sb.toString()
                }
                c == '[' || c == '(' -> seq(if (c == '[') ']' else ')')
                c == '{' -> dict()
                c == '-' || c == '+' -> { i++; val n = value(); if (n !is Number) bad(); if (c == '-') neg(n) else n }
                c.isDigit() || c == '.' -> number()
                else -> when (ident()) {
                    "True" -> true
                    "False" -> false
                    "None" -> null
                    else -> bad()
                }
            }
        }

        private fun neg(n: Number): Number = if (n is Long) -n else -(n.toDouble())

        private fun number(): Number {
            val st = i
            while (i < s.length && (s[i].isDigit() || s[i] in ".eE_" ||
                        ((s[i] == '+' || s[i] == '-') && i > st && s[i - 1] in "eE"))) i++
            val t = s.substring(st, i).replace("_", "")
            return t.toLongOrNull() ?: t.toDoubleOrNull() ?: bad()
        }

        private fun seq(close: Char): List<Any?> {
            i++
            val out = ArrayList<Any?>()
            ws()
            while (true) {
                if (i >= s.length) bad()
                if (s[i] == close) { i++; return out }
                out.add(value())
                ws()
                if (i < s.length && s[i] == ',') { i++; ws() } else if (i < s.length && s[i] != close) bad()
            }
        }

        private fun dict(): Map<String, Any?> {
            i++
            val out = LinkedHashMap<String, Any?>()
            ws()
            while (true) {
                if (i >= s.length) bad()
                if (s[i] == '}') { i++; return out }
                val k = value()
                ws()
                if (i >= s.length || s[i] != ':') bad()
                i++
                out[pyStr(k)] = value()
                ws()
                if (i < s.length && s[i] == ',') { i++; ws() } else if (i < s.length && s[i] != '}') bad()
            }
        }

        private fun string(): String {
            val q = s[i]
            val triple = s.startsWith("$q$q$q", i)
            i += if (triple) 3 else 1
            val sb = StringBuilder()
            while (true) {
                if (i >= s.length) bad()
                val c = s[i]
                if (triple && s.startsWith("$q$q$q", i)) { i += 3; return sb.toString() }
                if (!triple && c == q) { i++; return sb.toString() }
                if (!triple && c == '\n') bad()
                if (c == '\\' && i + 1 < s.length) {
                    val e = s[i + 1]
                    i += 2
                    when (e) {
                        'n' -> sb.append('\n'); 't' -> sb.append('\t'); 'r' -> sb.append('\r')
                        '\\' -> sb.append('\\'); '\'' -> sb.append('\''); '"' -> sb.append('"')
                        '0' -> sb.append('\u0000'); 'a' -> sb.append('\u0007'); 'b' -> sb.append('\b')
                        'f' -> sb.append('\u000C'); 'v' -> sb.append('\u000B'); '\n' -> {}
                        'x' -> { sb.append(s.substring(i, i + 2).toInt(16).toChar()); i += 2 }
                        'u' -> { sb.append(s.substring(i, i + 4).toInt(16).toChar()); i += 4 }
                        else -> { sb.append('\\').append(e) } // Python keeps unknown escapes
                    }
                    continue
                }
                sb.append(c)
                i++
            }
        }
    }
}
