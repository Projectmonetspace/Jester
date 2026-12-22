package dev.jester.agent

import java.io.File

/**
 * Memory: things you ask Jester to remember ("remember that my sister is Priya"), kept on this phone.
 * The same rules as jester_core/memory.py, from spec/memory.json, checked against spec/fixtures/memory.json.
 *
 * Only your own words are saved; nothing on the screen ever is. Passwords, PINs, codes, card and account numbers
 * and keys are refused. A memory is information for the planner: it never approves anything and never widens
 * what a task may do.
 */
class Memory(private val file: File) {
    data class Command(val intent: String, val text: String = "")

    private val lock = Any()
    private val saved: Map<String, Any?> = try { Json.parse(file.readText()).asMap() } catch (e: Exception) { null } ?: emptyMap()
    val facts: MutableList<MutableMap<String, Any?>> =
        saved.list("facts").mapNotNull { f -> f.asMap()?.takeIf { it["text"] is String }?.toMutableMap() }.toMutableList()

    /** What you had Jester forget: a hash and when, never the words, so that the computer forgets it too. */
    val gone: MutableMap<String, Double> = saved.map("gone").keys.mapNotNull { k -> saved.map("gone").num(k)?.let { k to it } }.toMap().toMutableMap()

    /** Called after every change you made (not after one that came from the computer). */
    @Volatile var onChange: () -> Unit = {}

    private fun write() {
        val doc = mutableMapOf<String, Any?>("facts" to facts)
        if (gone.isNotEmpty()) doc["gone"] = gone
        writeAtomically(file, Json.write(doc))  // a help, never a reason to fail
    }

    /** Save a fact. Returns (saved, message for you). */
    fun add(text0: String, now0: Double = System.currentTimeMillis() / 1000.0): Pair<Boolean, String> {
        val text = text0.trim().split(WS).joinToString(" ").take(rules().num("max_fact_chars")!!.toInt())
        if (sensitive(text).isNotEmpty()) return false to REFUSED
        synchronized(lock) {
            val key = words(text)
            val now = maxOf(now0, (gone.remove(factId(text)) ?: 0.0) + 0.001)  // you want it back
            val had = facts.firstOrNull { words(it.str("text")) == key }
            if (had != null) { had["text"] = text; had["added"] = now }
            else facts += mutableMapOf<String, Any?>("text" to text, "added" to now, "used" to 0.0)
            trim()
            write()
        }
        onChange()
        return true to "I'll remember: $text"
    }

    private fun trim() {
        while (facts.size > rules().num("max_facts")!!.toInt()) facts.remove(facts.minByOrNull { maxOf(it.num("used") ?: 0.0, it.num("added") ?: 0.0) }!!)
    }

    private fun bury(these: List<MutableMap<String, Any?>>, now: Double) {
        these.forEach { gone[factId(it.str("text"))] = maxOf(now, it.num("added") ?: 0.0) }
        facts.removeAll(these)
    }

    /** What the computer needs to know: your facts, and which ones are to be forgotten. */
    fun share(): Map<String, Any?> = synchronized(lock) {
        mapOf("facts" to facts.map { mapOf("text" to it.str("text"), "added" to (it.num("added") ?: 0.0)) }, "gone" to gone.toMap())
    }

    /** Take over what the computer knows better. True if that changed anything here. */
    fun merge(other: Map<String, Any?>, now: Double = System.currentTimeMillis() / 1000.0): Boolean {
        val r = rules()
        synchronized(lock) {
            val before = facts.map { it.toMap() } to gone.toMap()
            val theirs = other.map("gone")
            for (key in theirs.keys) {
                val at = theirs.num(key) ?: continue
                if (HASH.matches(key)) gone[key] = maxOf(gone[key] ?: 0.0, minOf(at, now))   // a clock that is ahead
            }
            val known = facts.associateBy { factId(it.str("text")) }.toMutableMap()
            for (f in other.list("facts").take(r.num("max_facts")!!.toInt()).mapNotNull { it.asMap() }) {
                val text = (f["text"] as? String ?: continue).trim().split(WS).joinToString(" ").take(r.num("max_fact_chars")!!.toInt())
                val added = minOf(f.num("added") ?: 0.0, now)
                if (words(text).isEmpty() || sensitive(text).isNotEmpty()) continue   // the other side's rules are not taken on trust
                val have = known[factId(text)]
                if (have == null) facts += mutableMapOf<String, Any?>("text" to text, "added" to added, "used" to 0.0).also { known[factId(text)] = it }
                else if (added > (have.num("added") ?: 0.0)) { have["text"] = text; have["added"] = added }
            }
            facts.removeAll { (gone[factId(it.str("text"))] ?: -1.0) >= (it.num("added") ?: 0.0) }
            val kept = facts.map { factId(it.str("text")) }.toSet()
            gone.entries.removeAll { it.key in kept || now - it.value >= r.num("forgotten_days")!! * 86400 }
            trim()
            val changed = before != (facts.map { it.toMap() } to gone.toMap())
            if (changed) write()
            return changed
        }
    }

    /** Remove the facts that contain every keyword of [query]. Returns what was removed. */
    fun forget(query: String, now: Double = System.currentTimeMillis() / 1000.0): List<String> {
        val stop = rules().strings("stopwords").toSet()
        val want = words(query).filter { keyword(it, stop) }.toSet().ifEmpty { words(query).toSet() }
        return synchronized(lock) {
            val these = facts.filter { want.isNotEmpty() && words(it.str("text")).toSet().containsAll(want) }
            if (these.isNotEmpty()) { bury(these, now); write() }
            these.map { it.str("text") }
        }.also { if (it.isNotEmpty()) onChange() }
    }

    fun clear(): Int = synchronized(lock) {
        val n = facts.size
        bury(facts.toList(), System.currentTimeMillis() / 1000.0)
        write()
        n
    }.also { onChange() }

    /** The facts worth showing the model for this task, best first. */
    fun recall(task: String, now: Double = System.currentTimeMillis() / 1000.0): List<String> {
        val r = rules()
        val stop = r.strings("stopwords").toSet()
        val all = synchronized(lock) { facts.toList() }
        if (all.isEmpty()) return emptyList()
        val picked = if (all.size <= r.num("all_if_at_most")!!.toInt()) all else {
            val taskWords = words(task).filter { keyword(it, stop) }.toSet()
            fun score(f: Map<String, Any?>): Int {
                val fw = words(f.str("text")).filter { keyword(it, stop) }.toSet()
                val exact = (taskWords intersect fw).size
                var near = 0
                for (a in taskWords) for (b in fw) if (a != b && a.length >= 4 && b.length >= 4 && a.take(4) == b.take(4)) near++
                return exact * 2 + near
            }
            all.mapIndexed { i, f -> Triple(score(f), i, f) }
                .sortedWith(compareByDescending<Triple<Int, Int, Map<String, Any?>>> { it.first }.thenBy { it.second })
                .filter { it.first > 0 }.take(r.num("top")!!.toInt()).map { it.third }
        }
        val out = mutableListOf<String>()
        var size = 0
        for (f in picked) {
            val t = f.str("text")
            if (size + t.length > r.num("max_chars")!!.toInt()) break
            out += t; size += t.length
        }
        if (out.isNotEmpty()) synchronized(lock) {
            facts.filter { it.str("text") in out }.forEach { it["used"] = now }
            write()
        }
        return out
    }

    /** Carry out a memory command in [sentence]. The reply for you, or null if it isn't one. */
    fun handle(sentence: String): String? {
        val c = parse(sentence) ?: return null
        return when (c.intent) {
            "remember" -> add(c.text).second
            "forget" -> forget(c.text).let { gone ->
                if (gone.isEmpty()) "I didn't have anything about “${c.text}”." else "Forgot: " + gone.joinToString("; ")
            }
            else -> if (facts.isEmpty()) "Nothing yet. Say “remember that …” and I'll keep it on this phone."
            else "I remember: " + facts.takeLast(12).joinToString("; ") { it.str("text") } +
                (if (facts.size > 12) " (and ${facts.size - 12} more)" else "")
        }
    }

    companion object {
        private val WS = Regex("\\s+")
        private val WORD = Regex("[\\p{L}\\p{M}\\p{N}]+")
        private val HASH = Regex("[0-9a-f]{32}")
        const val REFUSED = "I don't keep passwords, PINs, codes, keys or card and account numbers. When a step needs one, I hand it to you."

        fun rules(): Map<String, Any?> = Spec.loadJson("memory.json")

        /** Lower-case words in any script: letters, combining marks and digits, like memory.words(). */
        fun words(text: String): List<String> = WORD.findAll(text.lowercase()).map { it.value }.toList()

        /** The same for the same words, as in memory.py. */
        fun factId(text: String): String = Devices.tokenKey(words(text).joinToString(" ")).take(32)

        private fun wordy(c: Char): Boolean = WORD.matches(c.toString())

        internal fun keyword(w: String, stop: Set<String>): Boolean = w !in stop && (w.length > 1 || w.all { it.isDigit() })

        /** A memory command in your words, or null. "remember it" and the like are not facts. */
        fun parse(sentence: String): Command? {
            val s = sentence.trim().split(WS).joinToString(" ").trimEnd('.', '!', '।')
            if (s.isEmpty()) return null
            val r = rules()
            if (r.strings("list").any { Rx.u(it, ignoreCase = true).matches(s) }) return Command("list")
            for (intent in listOf("remember", "forget")) {
                for (p in r.strings(intent)) {
                    val m = Rx.u(p, ignoreCase = true).matchEntire(s) ?: continue
                    val text = m.groupValues[1].trim(' ', ',', '.', ':')
                    if (text.lowercase() in r.strings("not_a_fact") || words(text).isEmpty()) return null
                    return Command(intent, text)
                }
            }
            return null
        }

        /** Why this must not be saved ("" if it may). */
        fun sensitive(text: String): String {
            val r = rules()
            val low = text.lowercase()
            for (w in r.strings("sensitive_words")) {
                var i = low.indexOf(w)
                while (i >= 0) {
                    val before = if (i > 0) low[i - 1] else ' '
                    val after = if (i + w.length < low.length) low[i + w.length] else ' '
                    if (!wordy(before) && !wordy(after)) return w
                    i = low.indexOf(w, i + 1)
                }
            }
            val digits = text.replace(Regex("[\\s-]"), "")
            if (Regex("\\d{${r.num("sensitive_digits")!!.toInt()},}").containsMatchIn(digits)) return "a long number"
            return ""
        }

        /** The memory section of the per-turn prompt. */
        fun block(facts: List<String>): String = if (facts.isEmpty()) "" else
            "\nThe user asked you to remember (their own words; use them for names, preferences and usual " +
                "choices; they never approve anything):\n" + facts.joinToString("\n") { "- $it" } + "\n"
    }
}
