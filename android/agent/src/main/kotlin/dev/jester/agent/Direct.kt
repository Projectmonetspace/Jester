package dev.jester.agent

import java.math.BigDecimal
import java.math.BigInteger
import java.math.MathContext
import java.math.RoundingMode
import java.text.Normalizer

/**
 * A sum that needs no model: "what is 847 × 36?". The same as the sums in jester_core.direct; both read spec/direct.json and run
 * spec/fixtures/direct.json. A sum that is to be shown in the calculator app is only recognized here: pressing its keys is left to
 * the model, because every phone's calculator has others.
 */
object Direct {
    /** [inApp]: you want to see it in a calculator. */
    data class Sum(val sum: String, val value: Fraction, val inApp: Boolean = false) {
        fun answer(): String {
            val (text, whole) = value.places()
            return "${readable(sum)} ${if (whole) "=" else "≈"} $text"
        }
    }

    /** An exact number; 0.1 + 0.2 is 0.3. */
    class Fraction private constructor(val top: BigInteger, val bottom: BigInteger) {
        companion object {
            fun of(top: BigInteger, bottom: BigInteger): Fraction {
                val by = top.gcd(bottom).let { if (bottom.signum() < 0) it.negate() else it }
                return Fraction(top / by, bottom / by)
            }

            fun of(text: String): Fraction = BigDecimal(if (text.startsWith(".")) "0$text" else text).let {
                if (it.scale() <= 0) of(it.toBigIntegerExact(), BigInteger.ONE) else of(it.unscaledValue(), BigInteger.TEN.pow(it.scale()))
            }
        }

        val isZero get() = top.signum() == 0
        operator fun plus(o: Fraction) = of(top * o.bottom + o.top * bottom, bottom * o.bottom)
        operator fun minus(o: Fraction) = of(top * o.bottom - o.top * bottom, bottom * o.bottom)
        operator fun times(o: Fraction) = of(top * o.top, bottom * o.bottom)
        operator fun div(o: Fraction) = of(top * o.bottom, bottom * o.top)
        operator fun unaryMinus() = of(top.negate(), bottom)
        fun pow(n: Int) = if (n >= 0) of(top.pow(n), bottom.pow(n)) else of(bottom.pow(-n), top.pow(-n))

        /** (the number, is that all of it?), with at most 12 places behind the point. */
        fun places(): Pair<String, Boolean> {
            val d = BigDecimal(top).divide(BigDecimal(bottom), MathContext(460, RoundingMode.HALF_EVEN))
            val r = d.setScale(12, RoundingMode.HALF_EVEN)
            if (r.signum() == 0 && !isZero) return d.round(MathContext(12, RoundingMode.HALF_EVEN)).toString() to false      // a very small one
            val plain = r.stripTrailingZeros().let { if (it.signum() == 0) BigDecimal.ZERO else it }.toPlainString()
            val whole = plain.removePrefix("-").substringBefore('.').reversed().chunked(3).joinToString(",").reversed()
            return (if (plain.startsWith("-")) "-" else "") + whole + plain.substringAfter('.', "").let { if (it.isEmpty()) "" else ".$it" } to
                (r.multiply(BigDecimal(bottom)).compareTo(BigDecimal(top)) == 0)
        }
    }

    private val s by lazy { Spec.loadJson("direct.json") }
    private val operators by lazy { (s["operators"] as List<*>).map { val p = it as List<*>; Regex(p[0] as String, RegexOption.IGNORE_CASE) to p[1] as String } }
    private val spoken by lazy {
        (s["spoken"] as List<*>).map { val p = it as List<*>; Triple(Regex(p[0] as String, RegexOption.IGNORE_CASE), p[1] as String, p[2] == true) }
    }
    private val before by lazy { s.strings("sum_before").map { Regex("^(?:$it)", RegexOption.IGNORE_CASE) } }
    private val after by lazy { s.strings("sum_after").map { Regex("(?:$it)$", RegexOption.IGNORE_CASE) } }
    private val grouped = Regex("(?<![\\d.,])\\d{1,3}(?:,\\d{2,3})*,\\d{3}(?![\\d,])")
    private val token = Regex("\\d+(?:\\.\\d+)?|\\.\\d+|[-+*/^()%]")
    private val signs = Regex("[-+*/^()%. \\d]+")
    private val apart = Regex("[\\d.)%] +[\\d.(]")
    private val works = Regex("[\\d)%][-+*/^]")
    private val shown = mapOf("*" to " × ", "/" to " ÷ ", "+" to " + ", "-" to " − ")
    private val noSum by lazy { Regex(s.str("no_sum_plainly"), RegexOption.IGNORE_CASE) }

    private fun plain(text: String) = Normalizer.normalize(text, Normalizer.Form.NFC).map {
        if (it.code > 127 && Character.getType(it) == Character.DECIMAL_DIGIT_NUMBER.toInt()) '0' + Character.digit(it, 10) else it
    }.joinToString("").trim().split(Rx.u("\\s+")).joinToString(" ")

    /** The sum these words are, as plain signs ("847 times 36" is 847*36). "" when they aren't one, or aren't clear. */
    fun expression(text: String): String {
        var c = grouped.replace(plain(text)) { it.value.replace(",", "") }.trim(' ', '=', '?', '"', '\'', '“', '”', '‘', '’', '`')
        if (c.length > s.num("longest_sum")!!.toInt()) return ""
        for ((pattern, sign, swap) in spoken) pattern.matchEntire(c)?.let { m ->
            c = if (swap) m.groupValues[2] + sign + m.groupValues[1] else m.groupValues[1] + sign + m.groupValues[2]
        }
        for ((pattern, to) in operators) c = pattern.replace(c, Regex.escapeReplacement(to))
        c = if (signs.matches(c) && !apart.containsMatchIn(c)) c.replace(" ", "") else ""
        return if (works.containsMatchIn(c) && value(c) != null) c else ""
    }

    private class NoSum : Exception()

    /** Exactly, by the usual order. Null: not a sum, a division by zero, or far too big. */
    fun value(sum: String): Fraction? {
        val t = token.findAll(sum).map { it.value }.toList()
        val most = s.num("most_digits")!!.toInt()
        if (t.joinToString("") != sum || t.any { it.length > most }) return null
        val power = s.num("most_power")!!.toInt()
        var at = 0
        fun peek() = t.getOrElse(at) { "" }
        fun total(depth: Int): Fraction {
            if (depth > 60) throw NoSum()
            fun raised(): Fraction {
                fun one(): Fraction {
                    if (peek() == "-") { at++; return -raised() }
                    var got = when {
                        peek() == "(" -> { at++; total(depth + 1).also { if (peek() != ")") throw NoSum(); at++ } }
                        peek().firstOrNull()?.let { it.isDigit() || it == '.' } == true -> Fraction.of(t[at++])
                        else -> throw NoSum()
                    }
                    while (peek() == "%") { at++; got /= Fraction.of("100") }
                    return got
                }
                val base = one()
                if (peek() != "^") return base
                at++
                val exp = raised()
                if (exp.bottom != BigInteger.ONE || exp.top.abs() > BigInteger.valueOf(power.toLong()) || base.isZero && exp.top.signum() < 0) throw NoSum()
                return base.pow(exp.top.toInt())
            }
            fun product(): Fraction {
                var got = raised()
                while (peek() == "*" || peek() == "/") {
                    val by = t[at++] == "/"
                    val other = raised()
                    if (by && other.isZero) throw NoSum()
                    got = if (by) got / other else got * other
                }
                return got
            }
            var got = product()
            while (peek() == "+" || peek() == "-") got = if (t[at++] == "+") got + product() else got - product()
            return got
        }
        val got = try { total(0) } catch (_: NoSum) { return null }
        return got.takeIf { at == t.size && it.top.abs().toString().length + it.bottom.toString().length <= 400 }
    }

    /** "847*36" the way people write it. A minus in front of a number stays with it. */
    private fun readable(sum: String): String {
        var before = ""
        return token.findAll(sum).joinToString("") { m ->
            val sign = m.value == "-" && (before.isEmpty() || before in "+-*/^(")
            before = m.value
            if (sign) "−" else shown[m.value] ?: m.value
        }
    }

    private val patterns by lazy {
        listOf("sum_in_app", "sum_then_app", "ask_sum", "ask_sum_plainly").associateWith { key ->
            s.strings(key).map {
                Regex(s.str("polite") + "(?:" + it.replace("{sum}", s.str("sum")).replace("{calc}", s.str("calc")) + ")" + s.str("thanks"), RegexOption.IGNORE_CASE)
            }
        }
    }

    /** Without what asks for nothing more than happens anyway: "Use Jester to …", "… and tell me the result". */
    private fun bare(text: String): String {
        var c = text
        repeat(6) {
            val was = c
            for (p in before) p.find(c)?.let { c = c.substring(it.range.last + 1) }
            for (p in after) p.find(c)?.let { c = c.substring(0, it.range.first).trimEnd(' ', '.', ',', ';', ':', '!', '?', '।') }
            if (c == was) return c
        }
        return c
    }

    /** A whole request that is exactly one sum. [opened]: the app that was just opened for the first part of what you said. */
    fun sum(command: String, opened: String = ""): Sum? {
        val c = bare(plain(plain(command).trimEnd(' ', '.', '!', '?', '।')))
        if (c.isEmpty() || c.length > 2200 || c.none { it.isDigit() }) return null
        fun groups(key: String) = patterns.getValue(key).firstNotNullOfOrNull { it.matchEntire(c)?.groupValues }
        fun of(text: String, inApp: Boolean) = expression(text).takeIf { it.isNotEmpty() }?.let { Sum(it, value(it)!!, inApp) }
        for ((key, at) in listOf("sum_in_app" to 2, "sum_then_app" to 1)) groups(key)?.let { g -> of(g[at], true)?.let { return it } }
        val inside = opened.lowercase().let { "calculator" in it || it in listOf("calc", "kcalc", "galculator", "qalculate") }
        groups("ask_sum")?.let { g -> of(g[1], inside)?.let { return it } }
        return groups("ask_sum_plainly")?.let { g -> if (noSum.matches(g[1].trim())) null else of(g[1], inside) }
    }
}
