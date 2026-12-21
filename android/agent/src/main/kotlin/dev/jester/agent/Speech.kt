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
}
