package dev.jester.agent

/**
 * Exact values for the rest of a task: an order number, an address, a price. The planner is shown its last 8 steps and 5
 * thoughts, so a value read early in a long task drops out; what it writes into "facts" of its reply stays. Port of
 * jester_core/kept.py (why and how is explained there), checked against spec/fixtures/kept.json.
 */
object Kept {
    private val WS = Regex("\\s+")
    private val doc by lazy { Spec.loadJson("kept.json") }
    val UNSURE: String by lazy { doc.str("unsure") }
    private val maxFacts by lazy { doc.num("max_facts")!!.toInt() }
    private val maxName by lazy { doc.num("max_name_chars")!!.toInt() }
    private val maxValue by lazy { doc.num("max_value_chars")!!.toInt() }

    private fun flat(s: String) = s.trim().split(WS).joinToString(" ")

    /** The words of a secret, or a number that is one. A phone or order number is neither. */
    private fun secret(name: String, value: String): Boolean {
        val both = "$name: $value"
        return Memory.sensitive(both.replace(Regex("\\d"), "")).isNotEmpty() || Privacy.MARK in value || Privacy.clean(both) != both || Redact.apply(both) != both
    }

    /** It stands there as a whole: "20.00" isn't in "120.00", nor "red" in "answered". */
    private fun read(value: String, text: String): Boolean {
        var at = text.indexOf(value)
        while (at >= 0) {
            val before = text.substring(maxOf(0, at - 2), at)
            val after = text.substring(at + value.length, minOf(text.length, at + value.length + 2))
            if (!(Memory.wordy(value.first()) && (before.lastOrNull()?.let(Memory::wordy) == true || Regex("\\d[.,]").matches(before))) &&
                !(Memory.wordy(value.last()) && (after.firstOrNull()?.let(Memory::wordy) == true || Regex("[.,]\\d").matches(after)))) return true
            at = text.indexOf(value, at + 1)
        }
        return false
    }

    private fun clean(raw: Any?): Map<String, String> {
        val out = LinkedHashMap<String, String>()
        for ((k, v) in raw.asMap() ?: return out) {
            if (v != null && v !is String && v !is Number) continue
            val name = flat(k).take(maxName)
            val value = flat(if (v == null) "" else pyStr(v))
            if (name.isNotEmpty() && value.length <= maxValue + UNSURE.length && !secret(name, value)) out[name] = value
        }
        return out
    }

    /** The list with what the model wrote down now. [said]: everything it could have read it from. */
    fun add(have: Map<String, String>, facts: Any?, said: List<String>): Map<String, String> {
        val out = LinkedHashMap(have)
        val seen by lazy { flat(said.joinToString(" ")).lowercase() }
        for ((name, marked) in clean(facts)) {
            val value = marked.removeSuffix(UNSURE)
            val old = out.remove(name) ?: ""
            if (value.isEmpty() || value.length > maxValue) continue
            out[name] = if (old == value || read(value.lowercase(), seen)) value else value + UNSURE
        }
        return out.entries.toList().takeLast(maxFacts).associate { it.key to it.value }
    }

    /** The list of a task that goes on here, marks and all. */
    fun restore(raw: Any?): Map<String, String> =
        clean(raw).filterValues { it.isNotEmpty() }.entries.toList().takeLast(maxFacts).associate { it.key to it.value }

    /** Its section of the per-turn prompt. */
    fun block(have: Map<String, String>): String = if (have.isEmpty()) "" else
        "\n${doc.str("head")}\n" + have.entries.joinToString("") { "- ${Injection.neutralise("${it.key}: ${it.value}")}\n" }
}
