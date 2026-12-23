package dev.jester.agent

/** A value can't be used; the message says why, in plain words. */
class SettingError(message: String) : IllegalArgumentException(message)

/**
 * Every setting of the phone, from spec/settings.json: its name, its one-line explanation, what it may be and its default.
 * The same file and checks as the desktop (jester_core/settings.py); spec/fixtures/settings.json holds the shared cases.
 * The rules under "locked" have no key, so nothing here can change them.
 */
object JesterSettings {
    private val doc: Map<String, Any?> by lazy { Spec.loadJson("settings.json") }
    private val every: Map<String, Map<String, Any?>> by lazy {
        doc.list("settings").mapNotNull { it.asMap() }.associateBy { it.str("key") }
    }
    /** The phone's own, with its own words, ranges and defaults over the shared ones. */
    val all: List<Map<String, Any?>> by lazy { every.values.filter { it["phone"] != null }.map { s ->
        (s + s.map("phone")).mapValues { (k, v) -> if (k in setOf("label", "help", "group")) v.toString().replace("this computer", "this phone") else v } } }
    private val phone: Map<String, Map<String, Any?>> by lazy { all.associateBy { it.str("key") } }
    val pages: List<Map<String, Any?>> by lazy { doc.list("pages").mapNotNull { it.asMap() } }
    val locked: List<Map<String, Any?>> by lazy { doc.list("locked").mapNotNull { it.asMap() } }

    fun find(key: String): Map<String, Any?> = phone[key] ?: every[key] ?: throw SettingError("There is no setting called “$key”.")
    fun default(key: String): Any? = find(key)["default"]

    /** [v] in the form it is kept in. null is allowed only for a limit: no limit. */
    fun check(key: String, v: Any?): Any? {
        val s = find(key)
        val label = s.str("label")
        fun no(why: String): Nothing = throw SettingError("$label: $why")
        val options = s["options"].asList().orEmpty().mapNotNull { it.asList()?.getOrNull(0) }
        if (v == null && s["no_limit"] != null) return null
        return when (val type = s.str("type")) {
            "int", "number" -> {
                val x = when (v) {
                    is Number -> v.toDouble()
                    is String -> v.trim().replace(',', '.').toDoubleOrNull()
                    else -> null
                } ?: no("that isn't a number.")
                val lo = s.num("min")!!; val hi = s.num("max")!!; val k = s.num("scale") ?: 1.0
                if (x.isNaN() || x < lo || x > hi) no("between ${fmtG(lo / k)} and ${fmtG(hi / k)}${unit(s)}.")
                if (x == Math.floor(x)) x.toLong() else if (type == "int") no("a whole number, please.") else pyRound(x, 6)
            }
            "bool" -> when (v) {
                is Boolean -> v
                else -> when (v.toString().trim().lowercase()) {
                    "on", "true", "yes", "1" -> true
                    "off", "false", "no", "0" -> false
                    else -> no("on or off.")
                }
            }
            "choice" -> options.firstOrNull { it == v || it.toString() == v.toString() } ?: no("one of ${options.joinToString()}.")
            "list", "lines" -> {
                val out = words(v, if (type == "lines") "\n" else "[,\n]")
                if (out.size > (s.num("max") ?: 100.0)) no("${s.num("max")!!.toInt()} at most.")
                if (out.any { it.length > if (type == "lines") 300 else 60 }) no("one of them is too long.")
                if (key == "instructions.apps" && out.any { it.substringBefore(":").isBlank() || it.substringAfter(":", "").isBlank() })
                    no("write the app, a colon and the rule on each line.")
                out
            }
            "multi" -> {
                val got = words(v, "[,\n]")
                got.firstOrNull { it !in options }?.let { no("“$it” isn't one of ${options.joinToString()}.") }
                options.filter { it in got }
            }
            "map" -> {
                val values = s["values"].asList().orEmpty().mapNotNull { it.asList()?.getOrNull(0) }
                val m = v.asMap() ?: no("a value for each kind, please.")
                if (m.any { (k, x) -> k !in options || x !in values }) no("each of ${options.joinToString()} may be ${values.joinToString(" or ")}.")
                s.map("default") + m
            }
            "time" -> {
                val m = Regex("\\s*(\\d{1,2})[:.](\\d{2})\\s*").matchEntire(v.toString()) ?: no("a time such as 09:00.")
                val (h, mi) = m.destructured
                if (h.toInt() > 23 || mi.toInt() > 59) no("a time such as 09:00.")
                "%02d:%s".format(java.util.Locale.ROOT, h.toInt(), mi)
            }
            else -> {
                val text = clean(v?.toString() ?: "").trim()
                val most = (s.num("max") ?: 1000.0).toInt()
                if (text.length > most) no("$most letters at most (this is ${text.length}).")
                if (type == "text" && ("\n" in text || (text.isEmpty() && s["empty"] != true))) no("one line, not empty.")
                text
            }
        }
    }

    private fun words(v: Any?, cut: String): List<String> =
        (if (v is String) v.split(Regex(cut)) else v.asList().orEmpty().map { it.toString() }).map { clean(it).trim() }.filter { it.isNotEmpty() }.distinct()

    private fun clean(t: String) = t.replace("\r\n", "\n").filter { it == '\n' || it == '\t' || (it.code >= 32 && it.code != 127) }

    fun unit(s: Map<String, Any?>): String = s.str("unit").let { if (it.isEmpty()) "" else " $it" }

    /** A value in words. */
    fun show(s: Map<String, Any?>, v: Any?): String = when {
        v == null -> "No limit"
        v is Number -> fmtG(pyRound(v.toDouble() / (s.num("scale") ?: 1.0), 6)).let {
            when (s.str("unit")) { "$" -> "$$it"; "%" -> "$it%"; else -> it + unit(s) } }
        s.str("type") == "choice" -> s["options"].asList().orEmpty().mapNotNull { it.asList() }.firstOrNull { it[0] == v }?.get(1)?.toString() ?: v.toString()
        v is List<*> -> v.joinToString()
        else -> v.toString()
    }

    /**
     * A spending limit in dollars; null is no limit. 0 is "free models only" when the switch beside it says so; without the
     * switch (settings from before it) 0 still means no limit.
     */
    fun limit(limits: Map<String, Any?>, key: String): Double? {
        val switch = limits[if (key == "max_cost_usd") "no_task_limit" else "no_daily_limit"]
        val v = limits.num(key) ?: 0.0
        return if (switch == true || (switch == null && v == 0.0)) null else v
    }
}
