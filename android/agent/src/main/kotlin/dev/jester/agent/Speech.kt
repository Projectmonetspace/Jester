package dev.jester.agent

/**
 * Spoken replies, the shared parts (same as jester_core/speech.py, checked against spec/fixtures/speech.json): what
 * to say, in which language, and how to tell Jester's own voice, heard back through the speaker, from yours.
 */
object Speech {
    private val URL = Regex("https?://\\S+|www\\.\\S+")
    private val MARK = Regex("[*_`#>|~]+")
    private val END = Regex("[.!?।](?=\\s|$)")
    private val WS = Regex("\\s+")

    fun rules(): Map<String, Any?> = Spec.loadJson("speech.json")

    /** Text fit to read aloud: no markdown or links, and at most maxChars, cut after a whole sentence. */
    fun clean(text: String, maxChars: Int? = null): String {
        val limit = maxChars ?: rules().num("max_chars")!!.toInt()
        val t = MARK.replace(URL.replace(text, "a link"), "").trim().split(WS).filter { it.isNotEmpty() }.joinToString(" ")
        if (t.length <= limit) return t
        val cut = END.findAll(t).map { it.range.last + 1 }.filter { it <= limit }.toList()
        if (cut.isNotEmpty()) return t.substring(0, cut.last()).trim()
        return t.substring(0, limit).substringBeforeLast(' ') + "…"
    }

    private fun letterOrMark(c: Char): Boolean = c.isLetter() || Character.getType(c).toByte().let {
        it == Character.NON_SPACING_MARK || it == Character.COMBINING_SPACING_MARK || it == Character.ENCLOSING_MARK
    }

    /** "hi" when enough of the letters are Devanagari, else "en" (romanised Hindi is read by an English voice). */
    fun language(text: String): String {
        val letters = text.filter(::letterOrMark)
        if (letters.isEmpty()) return "en"
        val deva = letters.count { it in '\u0900'..'\u097f' }
        return if (deva.toDouble() / letters.length >= rules().num("hindi_share")!!) "hi" else "en"
    }

    /** Is [heard] most likely Jester's own voice? A one-word stop is never an echo. */
    fun isEcho(heard: String, spoken: String): Boolean {
        val r = rules()
        val hw = Memory.words(heard)
        val sw = Memory.words(spoken).toSet()
        if (hw.isEmpty() || sw.isEmpty()) return false
        if (hw.size == 1) return hw[0] in sw && hw[0] !in r.strings("never_echo")
        return hw.count { it in sw }.toDouble() / hw.size >= r.num("echo_share")!!
    }

    /**
     * What you said, without Jester's own voice in front of it or behind it; "" if it was only its own voice. Its voice and yours often
     * end up in one recording. Your part is taken out only where it is plain: from the wake word on, or a command that needs no
     * thinking ("open YouTube", "stop"). Else a word it misheard of itself could become a task.
     */
    fun yours(heard: String, spoken: String, wake: String = "jester", spellings: List<String> = emptyList(), platform: String = "android"): String {
        val toks = heard.trim().split(WS).filter { it.isNotEmpty() }
        val own = Memory.words(spoken)
        if (own.isEmpty()) return heard
        val runs = own.zipWithNext().toSet()
        val letters = own.joinToString("")
        fun text(part: List<String>) = part.joinToString(" ")
        fun its(part: List<String>) = part.size > 1 && isEcho(text(part), spoken)
        fun run(a: String, b: String) = Memory.words("$a $b").let { w -> w.size > 1 && w.zipWithNext().all { it in runs } }
        fun plain(part: List<String>) = (Memory.words(text(part)).joinToString("") !in letters && Conductor.plain(text(part), platform)) ||
            text(part).lowercase() in rules().strings("never_echo")

        val name = Memory.words(wake).firstOrNull()
        if (name != null && name !in own) for (i in 1 until toks.size) {
            if (its(if (i > 1) toks.take(i) else listOf(toks[0], toks[0])) && Wake.strip(text(toks.drop(i)), wake, spellings) != null) return text(toks.drop(i))
        }
        for (i in toks.size - 1 downTo 2)
            if (run(toks[i - 2], toks[i - 1]) && its(toks.take(i)) && plain(toks.drop(i))) return text(toks.drop(i))
        for (i in 1 until toks.size - 1)
            if (run(toks[i], toks[i + 1]) && its(toks.drop(i)) && plain(toks.take(i))) return text(toks.take(i))
        return if (isEcho(heard, spoken)) "" else heard
    }
}
