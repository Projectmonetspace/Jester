package dev.jester.agent

/**
 * A small strict JSON reader and writer, so the agent needs no serialisation library.
 *
 * Values are plain Kotlin: String, Long (integers), Double, Boolean, null, List<Any?> and
 * Map<String, Any?> (insertion-ordered). [decodeAt] mirrors Python's `json.JSONDecoder.raw_decode`:
 * it reads one value starting at an index and reports where it ended, which the parsers use to
 * pick a JSON object out of prose.
 */
object Json {
    class Error(message: String, val pos: Int) : IllegalArgumentException(message)

    fun parse(text: String): Any? {
        val (v, end) = decodeAt(text, skipWs(text, 0))
        if (skipWs(text, end) != text.length) throw Error("extra data", end)
        return v
    }

    /** One JSON value starting exactly at [start]. Returns the value and the index after it. */
    fun decodeAt(text: String, start: Int): Pair<Any?, Int> = Reader(text).run { value(start) }

    fun parseOrNull(text: String): Any? = try {
        parse(text)
    } catch (e: Error) {
        null
    }

    private fun skipWs(s: String, from: Int): Int {
        var i = from
        while (i < s.length && s[i] in " \t\n\r") i++
        return i
    }

    private class Reader(val s: String) {
        fun value(at: Int): Pair<Any?, Int> {
            if (at >= s.length) throw Error("unexpected end", at)
            return when (val c = s[at]) {
                '{' -> obj(at)
                '[' -> arr(at)
                '"' -> str(at)
                't' -> lit(at, "true", true)
                'f' -> lit(at, "false", false)
                'n' -> lit(at, "null", null)
                else -> if (c == '-' || c.isDigit()) num(at) else throw Error("unexpected '$c'", at)
            }
        }

        private fun lit(at: Int, word: String, v: Any?): Pair<Any?, Int> {
            if (!s.startsWith(word, at)) throw Error("bad literal", at)
            return v to at + word.length
        }

        private fun num(at: Int): Pair<Any?, Int> {
            var i = at
            if (i < s.length && s[i] == '-') i++
            if (i >= s.length || !s[i].isDigit()) throw Error("bad number", at)
            if (s[i] == '0') i++ else while (i < s.length && s[i].isDigit()) i++
            var isFloat = false
            if (i < s.length && s[i] == '.') {
                isFloat = true
                i++
                if (i >= s.length || !s[i].isDigit()) throw Error("bad number", at)
                while (i < s.length && s[i].isDigit()) i++
            }
            if (i < s.length && (s[i] == 'e' || s[i] == 'E')) {
                isFloat = true
                i++
                if (i < s.length && (s[i] == '+' || s[i] == '-')) i++
                if (i >= s.length || !s[i].isDigit()) throw Error("bad number", at)
                while (i < s.length && s[i].isDigit()) i++
            }
            val t = s.substring(at, i)
            val v: Any = if (isFloat) t.toDouble() else (t.toLongOrNull() ?: t.toDouble())
            return v to i
        }

        fun str(at: Int): Pair<String, Int> {
            val sb = StringBuilder()
            var i = at + 1
            while (true) {
                if (i >= s.length) throw Error("unterminated string", at)
                val c = s[i]
                when {
                    c == '"' -> return sb.toString() to i + 1
                    c == '\\' -> {
                        if (i + 1 >= s.length) throw Error("bad escape", i)
                        when (val e = s[i + 1]) {
                            '"' -> sb.append('"'); '\\' -> sb.append('\\'); '/' -> sb.append('/')
                            'b' -> sb.append('\b'); 'f' -> sb.append('\u000C'); 'n' -> sb.append('\n')
                            'r' -> sb.append('\r'); 't' -> sb.append('\t')
                            'u' -> {
                                if (i + 6 > s.length) throw Error("bad escape", i)
                                val hex = s.substring(i + 2, i + 6)
                                sb.append(hex.toIntOrNull(16)?.toChar() ?: throw Error("bad escape", i))
                                i += 4
                            }
                            else -> throw Error("bad escape \\$e", i)
                        }
                        i += 2
                    }
                    c < ' ' -> throw Error("control character in string", i) // strict, like Python
                    else -> { sb.append(c); i++ }
                }
            }
        }

        private fun obj(at: Int): Pair<Map<String, Any?>, Int> {
            val out = LinkedHashMap<String, Any?>()
            var i = skipWs(s, at + 1)
            if (i < s.length && s[i] == '}') return out to i + 1
            while (true) {
                if (i >= s.length || s[i] != '"') throw Error("expected key", i)
                val (k, afterKey) = str(i)
                i = skipWs(s, afterKey)
                if (i >= s.length || s[i] != ':') throw Error("expected ':'", i)
                val (v, afterVal) = value(skipWs(s, i + 1))
                out[k] = v
                i = skipWs(s, afterVal)
                if (i < s.length && s[i] == ',') { i = skipWs(s, i + 1); continue }
                if (i < s.length && s[i] == '}') return out to i + 1
                throw Error("expected ',' or '}'", i)
            }
        }

        private fun arr(at: Int): Pair<List<Any?>, Int> {
            val out = ArrayList<Any?>()
            var i = skipWs(s, at + 1)
            if (i < s.length && s[i] == ']') return out to i + 1
            while (true) {
                val (v, after) = value(i)
                out.add(v)
                i = skipWs(s, after)
                if (i < s.length && s[i] == ',') { i = skipWs(s, i + 1); continue }
                if (i < s.length && s[i] == ']') return out to i + 1
                throw Error("expected ',' or ']'", i)
            }
        }
    }

    // ------------------------------------------------------------------ writing

    fun write(v: Any?): String = StringBuilder().also { write(v, it) }.toString()

    private fun write(v: Any?, sb: StringBuilder) {
        when (v) {
            null -> sb.append("null")
            is String -> quote(v, sb)
            is Boolean -> sb.append(v)
            is Int, is Long, is Short, is Byte -> sb.append(v)
            is Double -> if (v.isFinite() && v == Math.floor(v) && Math.abs(v) < 1e15) sb.append(v.toLong()).append(".0") else sb.append(v)
            is Float -> write(v.toDouble(), sb)
            is Number -> sb.append(v)
            is Map<*, *> -> {
                sb.append('{')
                var first = true
                for ((k, value) in v) {
                    if (!first) sb.append(',')
                    first = false
                    quote(k.toString(), sb)
                    sb.append(':')
                    write(value, sb)
                }
                sb.append('}')
            }
            is Iterable<*> -> {
                sb.append('[')
                var first = true
                for (x in v) {
                    if (!first) sb.append(',')
                    first = false
                    write(x, sb)
                }
                sb.append(']')
            }
            is Array<*> -> write(v.toList(), sb)
            else -> quote(v.toString(), sb)
        }
    }

    private fun quote(s: String, sb: StringBuilder) {
        sb.append('"')
        for (c in s) {
            when (c) {
                '"' -> sb.append("\\\"")
                '\\' -> sb.append("\\\\")
                '\n' -> sb.append("\\n")
                '\r' -> sb.append("\\r")
                '\t' -> sb.append("\\t")
                else -> if (c < ' ') sb.append(String.format("\\u%04x", c.code)) else sb.append(c)
            }
        }
        sb.append('"')
    }
}

// ---------------------------------------------------------------------- small helpers on JSON values

@Suppress("UNCHECKED_CAST")
fun Any?.asMap(): Map<String, Any?>? = this as? Map<String, Any?>

@Suppress("UNCHECKED_CAST")
fun Any?.asList(): List<Any?>? = this as? List<Any?>

fun Map<String, Any?>.str(key: String, default: String = ""): String = (this[key] as? String) ?: default
fun Map<String, Any?>.map(key: String): Map<String, Any?> = this[key].asMap() ?: emptyMap()
fun Map<String, Any?>.list(key: String): List<Any?> = this[key].asList() ?: emptyList()
fun Map<String, Any?>.strings(key: String): List<String> = list(key).mapNotNull { it as? String }
fun Map<String, Any?>.num(key: String): Double? = (this[key] as? Number)?.toDouble()
fun Map<String, Any?>.bool(key: String, default: Boolean = false): Boolean = (this[key] as? Boolean) ?: default

/** Python-style truthiness for JSON values. */
fun truthy(v: Any?): Boolean = when (v) {
    null -> false
    is Boolean -> v
    is Number -> v.toDouble() != 0.0
    is String -> v.isNotEmpty()
    is Collection<*> -> v.isNotEmpty()
    is Map<*, *> -> v.isNotEmpty()
    else -> true
}

/** Deep copy into mutable maps and lists. */
fun deepCopy(v: Any?): Any? = when (v) {
    is Map<*, *> -> LinkedHashMap<String, Any?>().also { m -> v.forEach { (k, x) -> m[k.toString()] = deepCopy(x) } }
    is List<*> -> v.mapTo(ArrayList()) { deepCopy(it) }
    else -> v
}
