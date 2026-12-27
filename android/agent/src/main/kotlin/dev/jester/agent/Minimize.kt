package dev.jester.agent

/** Android has one foreground app. Home backgrounds it without opening anything else. */
object Minimize {
    private val command = Regex("""(?:please )?minimi[sz]e(?: (?:the )?(.+))?""")
    private val join = Regex("""\s*[,;.!]+\s*(?:(?:and then|and|then) )?| (?:and then|and|then) | (?=minimi[sz]e )""")
    private val current = setOf("", "it", "this", "this app", "current app", "this window", "current window")
    private val shorthand = setOf("chrome", "googlechrome", "firefox", "chatgpt", "files", "fileexplorer", "filemanager",
        "googlemaps", "maps", "edge", "microsoftedge", "gmail", "youtube", "whatsapp")
    private val other = Regex("""\b(?:not|don't|never|stop|cancel|wait|open|launch|start|close|delete|instead|or|if|except|search|send|play)\b""")

    fun targets(text: String): Set<String>? {
        if (text.length > 512 || !text.contains("minimi", ignoreCase = true)) return null
        val words = text.trim().lowercase().trimEnd('.', '!', '?').replace(Regex("""\s+"""), " ")
            .removePrefix("jester, ").removePrefix("jester ").removeSuffix(" please")
        val parts = join.split(words)
        val names = mutableSetOf<String>()
        for ((i, part) in parts.withIndex()) {
            val name = command.matchEntire(part)?.groupValues?.get(1)
                ?: if (i > 0 && normalize(part) in shorthand) part else return null
            if (name in current) return if (parts.size == 1) setOf("") else null
            if (other.containsMatchIn(name) || name.length > 64 || name.none { it.isLetterOrDigit() }) return null
            names += normalize(name.removeSuffix(" app").removeSuffix(" window")).ifEmpty { return null }
        }
        return names
    }

    private fun normalize(value: String) = value.lowercase().filter { it.isLetterOrDigit() }

    fun matches(targets: Set<String>, pkg: String, label: String): Boolean {
        if ("" in targets || normalize(label) in targets) return true
        return when (pkg) {
            "com.android.chrome" -> "chrome" in targets || "googlechrome" in targets
            "com.openai.chatgpt" -> "chatgpt" in targets
            "org.mozilla.firefox" -> "firefox" in targets
            else -> false
        }
    }
}
