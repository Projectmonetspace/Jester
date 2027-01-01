package dev.jester.agent

/**
 * Closing tabs and windows: no more of them than you asked for. After one is closed, the next comes to the front and looks
 * just like the one to close; a model then closes that too. So Jester counts for itself. The words are in spec/closing.json;
 * the same as core/jester_core/closing.py.
 */
object Closing {
    /** As many as there are. */
    const val MANY = -1

    private val r by lazy { Spec.loadJson("closing.json") }
    private fun words(key: String) = r.strings(key).map { RiskGate.norm(it) }.toSet()
    private val buttons by lazy { words("buttons") }
    private val beside by lazy { words("beside") }
    private val one by lazy { words("one") }
    private val many by lazy { words("many") }
    private val notAfter by lazy { words("not_after") }
    private fun counts(key: String) = r.map(key).map { (k, v) -> RiskGate.norm(k) to (v as Number).toInt() }.toMap()
    private val numbers by lazy { counts("numbers") }
    private val numberBeforeNoun by lazy { counts("number_before_noun") }
    private val split by lazy { Regex(r.str("split"), RegexOption.IGNORE_CASE) }
    private val keys by lazy { r.map("keys").mapValues { (_, combos) -> combos.asList().orEmpty().map { combo(it.asList().orEmpty()) } } }

    internal fun combo(keys: List<Any?>): Set<String> = keys.map { RiskGate.canonKey(it.toString()) }.toSet()

    private fun isClose(label: String): Boolean {
        val text = RiskGate.norm(label)
        return label.trim().lowercase() in r.strings("signs") || buttons.any { text == it || text.startsWith("$it ") }
    }

    private fun middle(e: Element) = e.bounds[0] + e.bounds[2] / 2 to e.bounds[1] + e.bounds[3] / 2

    /** It stands in a row with Minimise and Maximise. */
    private fun inTitleBar(el: Element, obs: Observation): Boolean {
        val (x, y) = middle(el)
        return obs.elements.any { e ->
            val (ex, ey) = middle(e)
            e.role == el.role && RiskGate.norm(e.label()) in beside && Math.abs(ey - y) < 12 && Math.abs(ex - x) < 6 * maxOf(el.bounds[2], 24.0)
        }
    }

    /** "tab" or "window" when this step closes one, else "". A dialog or a cookie notice is neither. */
    fun what(action: Map<String, Any?>, obs: Observation): String {
        val name = action["action"]
        if (name == "hotkey") return combo(action.list("keys")).let { pressed -> keys.entries.firstOrNull { pressed in it.value }?.key ?: "" }
        val target = action["target"].asMap()
        if (name != "click" && name != "tap" || target.isNullOrEmpty() || "describe" in target || action["button"] == "right") return ""
        val el = RiskGate.targetElement(obs, target)
        val (x, y) = el?.let { middle(it) } ?: run {
            val fx = (target["x"] as? Number)?.toDouble() ?: return ""
            val fy = (target["y"] as? Number)?.toDouble() ?: return ""
            fx * obs.width to fy * obs.height
        }
        val onTab = obs.elements.any { e -> e.role == "tab" && e !== el && x in e.bounds[0]..e.bounds[0] + e.bounds[2] && y in e.bounds[1]..e.bounds[1] + e.bounds[3] }
        if (action["button"] == "middle") return if (onTab || el?.role == "tab") "tab" else ""
        val label = el?.label() ?: ""
        val said = "${action["reason"] ?: ""} ${action["described"] ?: ""}"
        val unread = RiskGate.saysNothing(label) || el?.role == "tab" && "described" in action // the x on a tab, found in the picture
        if (unread) {
            if (RiskGate.hasPhrase(said, r.strings("doing")) == null) return ""
        } else if (el == null || el.role in r.strings("not_roles") || !isClose(label)) return ""
        if (onTab || RiskGate.hasPhrase("${if (unread) "" else label} $said", r.strings("tab")) != null) return "tab"
        return if (RiskGate.hasPhrase(if (unread) said else label, r.strings("window")) != null || el != null && inTitleBar(el, obs)) "window" else ""
    }

    /** How many tabs or windows your words tell Jester to close: 0 when they don't speak of it, [MANY] for "all" and "the tabs". */
    fun asked(words: String): Int {
        var total = 0
        for (clause in split.split(words)) {
            if (RiskGate.hasPhrase(clause, r.strings("orders")) == null || RiskGate.hasPhrase(clause, r.strings("not")) != null) continue
            val t = RiskGate.norm(clause).split(" ").filter { it.isNotEmpty() }
            val before = t.subList(0, t.indexOfFirst { it in one }.let { if (it < 0) t.size else it })
            val n = before.withIndex().firstNotNullOfOrNull { (i, w) ->
                w.takeIf { it.all { c -> c in '0'..'9' } }?.toIntOrNull()?.takeIf { it in 2..99 } ?: numbers[w]
                    ?: numberBeforeNoun[w]?.takeIf { t.getOrNull(i + 1)?.let { next -> next in one || next in many } == true }
            }
            if (n == null && before.withIndex().any { (i, w) -> w in many && !(i > 0 && t[i - 1] in notAfter) }) return MANY
            total += n ?: 1
        }
        return total
    }
}
