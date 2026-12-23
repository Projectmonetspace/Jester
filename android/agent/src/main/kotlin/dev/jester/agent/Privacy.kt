package dev.jester.agent

import java.math.BigInteger

/**
 * What is taken out of the words on the screen before they go to an AI model: card and ID numbers, one-time codes, written
 * passwords and keys (spec/privacy.json, the same as jester_core/privacy.py). On a screenshot, the small fields they are in
 * are black, as password fields always are. It is a filter, not a promise: what no rule knows still goes out.
 */
object Privacy {
    private const val MOST_OF_SCREEN = 0.2       // a bigger element (a whole document) isn't blacked out
    private class Rule(val re: Regex, val check: String, val instead: String, val keeps: Boolean)

    private val doc by lazy { Spec.loadJson("privacy.json") }
    /** How everything that was taken out starts. A model that writes this back would destroy the original. */
    val MARK: String by lazy { doc.str("mark") }
    private val rules: List<Rule> by lazy {
        doc.list("rules").map { r ->
            val (_, pattern, check, instead) = r.asList()!!.map { it.toString() }
            val re = Rx.u(pattern)
            Rule(re, check, "$MARK$instead]", re.toPattern().matcher("").groupCount() > 0)
        }
    }

    private fun right(check: String, t: String): Boolean = when (check) {
        "luhn" -> RiskGate.luhnOk(t)
        "iban" -> t.filter { !it.isWhitespace() }.let { s ->
            s.length in 15..34 && BigInteger((s.drop(4) + s.take(4)).map { it.digitToInt(36).toString() }.joinToString("")).mod(BigInteger.valueOf(97)) == BigInteger.ONE }
        "verhoeff" -> t.filter { it.isDigit() }.reversed().foldIndexed(0) { i, c, d -> D[c][P[i % 8][d.digitToInt()]] } == 0
        else -> true
    }

    /** The text without what looks sensitive. */
    fun clean(text: String): String {
        if (text.length < 3) return text
        var t = text
        for (k in Redact.known()) t = t.replace(k, "${MARK}key]")
        for (r in rules) t = r.re.replace(t) { m ->
            val keep = if (r.keeps) m.groupValues[1] else ""
            if (right(r.check, m.value.drop(keep.length))) keep + r.instead else m.value
        }
        return t
    }

    /** The same screen with the sensitive words replaced (if [words]), and their fields and password fields black. */
    fun cleanScreen(o: Observation, words: Boolean): Observation {
        val black = mutableListOf<List<Double>>()
        val out = o.elements.map { e ->
            val new = if (words) e.copy(name = clean(e.name), value = clean(e.value), description = clean(e.description)) else e
            if (e.password || (new != e && e.bounds[2] * e.bounds[3] <= MOST_OF_SCREEN * o.width * o.height)) black += e.bounds
            new
        }
        val k = if (o.image != null && o.width > 0) o.image.width.toDouble() / o.width else 1.0
        val image = if (black.isEmpty()) o.image else o.image?.blackout(black.map { b -> IntArray(4) { i -> (b[i] * k).toInt() } })
        return Observation(o.platform, o.width, o.height, out, o.timestamp, o.app, if (words) clean(o.windowTitle) else o.windowTitle,
            o.a11yAvailable, image, o.frameHash, o.changed, o.scale)
    }

    private val D = arrayOf(intArrayOf(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), intArrayOf(1, 2, 3, 4, 0, 6, 7, 8, 9, 5), intArrayOf(2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
        intArrayOf(3, 4, 0, 1, 2, 8, 9, 5, 6, 7), intArrayOf(4, 0, 1, 2, 3, 9, 5, 6, 7, 8), intArrayOf(5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
        intArrayOf(6, 5, 9, 8, 7, 1, 0, 4, 3, 2), intArrayOf(7, 6, 5, 9, 8, 2, 1, 0, 4, 3), intArrayOf(8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
        intArrayOf(9, 8, 7, 6, 5, 4, 3, 2, 1, 0))
    private val P = arrayOf(intArrayOf(0, 1, 2, 3, 4, 5, 6, 7, 8, 9), intArrayOf(1, 5, 7, 6, 2, 8, 3, 0, 9, 4), intArrayOf(5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
        intArrayOf(8, 9, 1, 6, 0, 4, 3, 5, 2, 7), intArrayOf(9, 4, 5, 3, 1, 2, 6, 8, 7, 0), intArrayOf(4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
        intArrayOf(2, 7, 9, 3, 8, 0, 6, 4, 1, 5), intArrayOf(7, 0, 4, 6, 9, 1, 3, 2, 5, 8))
}
