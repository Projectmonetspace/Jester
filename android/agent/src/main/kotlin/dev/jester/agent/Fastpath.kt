package dev.jester.agent

/**
 * Local fast path: obvious one-step commands ("scroll down", "go back", "open Maps", "tap 12") run without a
 * model. Anything else returns null and goes to the model. Port of jester_core/fastpath.py.
 */
object Fastpath {
    private const val I = "(?i)"
    private val SCROLL = Regex("$I^(?:please\\s+)?scroll\\s+(up|down|left|right)(?:\\s+(\\d{1,2}))?(?:\\s+times)?\\.?$")
    private val OPEN = Regex("$I^(?:please\\s+)?(?:open|launch|start)\\s+(?:the\\s+)?([\\w .+-]{1,40}?)(?:\\s+app)?\\.?$")
    private val CLICK_N = Regex("$I^(?:please\\s+)?(click|tap|press|select)\\s+(?:on\\s+)?(?:number\\s+|#)?(\\d{1,4})\\.?$")
    private val KEYS = Regex("$I^(?:please\\s+)?(?:press|hit)\\s+((?:[a-z0-9]+\\s*\\+\\s*)+[a-z0-9]+|enter|escape|esc|tab)\\.?$")
    private val BACK = Regex("$I^(?:please\\s+)?(?:go\\s+)?back\\.?$")
    private val HOME = Regex("$I^(?:please\\s+)?(?:go\\s+)?(?:to\\s+(?:the\\s+)?)?home(?:\\s*screen)?\\.?$")
    private val RECENTS = Regex("$I^(?:please\\s+)?(?:show\\s+)?(?:recent\\s+apps|recents|app\\s+switcher)\\.?$")
    private val JOINER = Rx.u(ignoreCase = true, pattern = "\\b(and|then|to|with)\\b")
    private val PAST = mapOf("Scrolling" to "Scrolled", "Going" to "Went", "Pressing" to "Pressed", "Click" to "Clicked",
        "Tap" to "Tapped", "Recent" to "Showed recent")

    /** The actions for a trivial command (ending with done), or null when the model is needed. */
    fun match(command: String, platform: String): List<Map<String, Any?>>? {
        val actions = matchRaw(command, platform)?.toMutableList() ?: return null
        if (actions.last()["action"] != "done") {
            val reason = actions[0]["reason"] as String
            val first = reason.substringBefore(" ")
            val rest = if (" " in reason) reason.substringAfter(" ") else ""
            actions += linkedMapOf("action" to "done", "summary" to ((PAST[first] ?: first) + " " + rest).trim(), "success" to true)
        }
        return actions
    }

    private fun act(vararg pairs: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*pairs)

    private fun matchRaw(command: String, platform: String): List<Map<String, Any?>>? {
        // Python's str.split() with no argument splits on Unicode whitespace.
        val c = command.trim().split(Rx.u("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        if (c.isEmpty() || c.length > 60) return null
        SCROLL.matchEntire(c)?.let { m ->
            val direction = m.groupValues[1].lowercase()
            val n = m.groupValues[2].ifEmpty { "3" }.toLong()
            if (platform == "android") {
                val opposite = mapOf("up" to "down", "down" to "up", "left" to "right", "right" to "left").getValue(direction)
                return listOf(act("action" to "swipe", "direction" to opposite, "reason" to "Scrolling $direction"))
            }
            return listOf(act("action" to "scroll", "direction" to direction, "amount" to n.coerceIn(1, 20), "reason" to "Scrolling $direction"))
        }
        CLICK_N.matchEntire(c)?.let { m ->
            val verb = if (platform == "android") "tap" else "click"
            val id = m.groupValues[2]
            return listOf(act("action" to verb, "target" to linkedMapOf("element" to id.toLong()),
                "reason" to "${verb.replaceFirstChar { it.uppercase() }} $id"))
        }
        if (BACK.matches(c)) {
            return if (platform == "android") listOf(act("action" to "back", "reason" to "Going back"))
            else listOf(act("action" to "hotkey", "keys" to listOf("alt", "left"), "reason" to "Going back"))
        }
        if (platform == "android" && HOME.matches(c)) return listOf(act("action" to "home", "reason" to "Going home"))
        if (platform == "android" && RECENTS.matches(c)) return listOf(act("action" to "recents", "reason" to "Recent apps"))
        KEYS.matchEntire(c)?.let { m ->
            if (platform != "desktop") return null
            val keys = m.groupValues[1].split("+").map { it.trim().lowercase() }.map { if (it == "esc") "escape" else it }
            return listOf(act("action" to "hotkey", "keys" to keys, "reason" to "Pressing " + keys.joinToString("+")))
        }
        OPEN.matchEntire(c)?.let { m ->
            val name = m.groupValues[1].trim()
            if (name.split(Regex("\\s+")).size > 4 || JOINER.containsMatchIn(name)) return null
            return listOf(act("action" to "open_app", "name" to name, "reason" to "Opening $name".take(60)),
                act("action" to "done", "summary" to "Opened $name", "success" to true))
        }
        return null
    }
}
