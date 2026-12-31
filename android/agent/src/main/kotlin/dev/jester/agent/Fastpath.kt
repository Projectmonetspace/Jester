package dev.jester.agent

/**
 * Local fast path: obvious one-step commands ("scroll down", "go back", "open Maps", "tap 12") run without a
 * model, in English, Hindi or Hinglish ("YouTube kholo", "यूट्यूब खोलो", "peeche jao"). Anything else returns
 * null and goes to the model. Port of jester_core/fastpath.py.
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
    private val JOINER = Rx.u(ignoreCase = true,
        pattern = "\\b(and|then|to|with|by|for|in|on|at|from|into|using|via|until|after|before|while)\\b")

    // Hindi and Hinglish: explicit ASCII + Devanagari classes (not \\w) so this matches Python exactly.
    private const val PRE = "(?:(?:please|plz|zara|kripya|ज़रा|जरा|कृपया)\\s+)?"
    private const val POST = "(?:\\s+(?:na|please|plz|ji|ना|जी))?[.!।]?"
    private val HI_OPEN = Regex("$I^$PRE([A-Za-z0-9\\u0900-\\u097F .+'-]{1,30}?)(?:\\s+(?:app|ऐप|एप))?\\s+(?:ko\\s+|को\\s+)?" +
        "(?:kholo|khol\\s+do|kholiye|chalao|chala\\s+do|chalu\\s+karo|open\\s+karo|open\\s+kar\\s+do|start\\s+karo|" +
        "खोलो|खोल\\s+दो|खोलिए|खोलें|चलाओ|चला\\s+दो|चालू\\s+करो|ओपन\\s+करो|ओपन\\s+कर\\s+दो|स्टार्ट\\s+करो)$POST$")
    private val HI_BACK = Regex("$I^$PRE(?:peeche|piche|wapas|vapas|back|पीछे|वापस)(?:\\s+(?:jao|jaao|chalo|जाओ|चलो))?$POST$")
    private val HI_HOME = Regex("$I^$PRE(?:home|होम)(?:\\s+(?:screen|स्क्रीन))?(?:\\s+(?:pe|par|per|पे|पर))?" +
        "\\s+(?:jao|jaao|chalo|जाओ|चलो)$POST$")
    private val HI_SCROLL = Regex("$I^$PRE(neeche|niche|upar|oopar|नीचे|ऊपर)\\s+(?:scroll|स्क्रॉल)" +
        "(?:\\s+(?:karo|kar\\s+do|करो|कर\\s+दो))?$POST$")
    private val HI_JOINER = Regex("$I(?:^|\\s)(?:aur|phir|fir|ko|ka|ki|ke|mein|se|par|और|फिर|को|का|की|के|में|से|पर)(?:\\s|$)")
    private val DEVANAGARI = Regex("[\\u0900-\\u097F]")
    private fun nfc(s: String): String = java.text.Normalizer.normalize(s, java.text.Normalizer.Form.NFC)
    internal val HI_APPS: Map<String, String> = mapOf(
        "यूट्यूब" to "YouTube", "व्हाट्सएप" to "WhatsApp", "व्हाट्सऐप" to "WhatsApp", "कैमरा" to "Camera",
        "सेटिंग्स" to "Settings", "सेटिंग" to "Settings", "घड़ी" to "Clock", "ghadi" to "Clock", "कैलकुलेटर" to "Calculator",
        "क्रोम" to "Chrome", "जीमेल" to "Gmail", "मैप्स" to "Maps", "नक्शा" to "Maps", "फ़ोन" to "Phone", "फोन" to "Phone",
        "मैसेज" to "Messages", "संदेश" to "Messages", "गैलरी" to "Gallery", "संपर्क" to "Contacts", "कॉन्टैक्ट्स" to "Contacts",
        "इंस्टाग्राम" to "Instagram", "स्पॉटिफाई" to "Spotify", "प्ले स्टोर" to "Play Store", "फ़ोटो" to "Photos",
        "फोटो" to "Photos", "कैलेंडर" to "Calendar",
    ).mapKeys { nfc(it.key) }
    private val HI_DIR = mapOf("neeche" to "down", "niche" to "down", "नीचे" to "down", "upar" to "up", "oopar" to "up", "ऊपर" to "up")
    private val PAST = mapOf("Scrolling" to "Scrolled", "Going" to "Went", "Pressing" to "Pressed", "Click" to "Clicked",
        "Tap" to "Tapped", "Recent" to "Showed recent")

    private class Shortcut(val said: Regex, val browser: Boolean, val keys: List<String>, val reason: String, val summary: String)

    private val spec by lazy { Spec.loadJson("shortcuts.json") }
    private val noApp by lazy { Regex(spec.str("never_an_app"), RegexOption.IGNORE_CASE) }
    private val shortcuts by lazy {
        spec.list("keys").map { it.asMap()!! }.map {
            Shortcut(Regex(nfc("${spec.str("before")}(?:${it.strings("say").joinToString("|")})${spec.str("after")}"), RegexOption.IGNORE_CASE),
                it["browser"] == true, it.strings("keys"), it.str("reason"), it.str("summary"))
        }
    }

    private fun shortcut(c: String) = shortcuts.firstOrNull { it.said.matches(c) }

    private fun press(s: Shortcut) = listOf(act("action" to "hotkey", "keys" to s.keys, "reason" to s.reason),
        act("action" to "done", "summary" to s.summary, "success" to true))

    /** The actions for an order to the browser in front ("new tab", "reload the page"), else null. Only for when one is in front. */
    fun pageKeys(command: String, platform: String): List<Map<String, Any?>>? {
        val c = line(command)
        if (platform != "desktop" || c.codePointCount(0, c.length) > 60) return null
        return shortcut(c)?.takeIf { it.browser }?.let { press(it) }
    }

    // Python's str.split() with no argument splits on Unicode whitespace.
    private fun line(command: String) = nfc(command).trim().split(Rx.u("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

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

    private val NOW = setOf("back", "swipe", "scroll", "hotkey")
    private val INSTEAD = setOf("home", "recents")

    /** What a plain order means while a task runs: "now" (go back, scroll down: do it at once, then go on with the task), "replace" (go to
     *  the home screen: that is the end of the task) or null (it needs thinking about). */
    fun whileBusy(command: String, platform: String): String? = when (matchRaw(command, platform)?.first()?.get("action")) {
        in NOW -> "now"
        in INSTEAD -> "replace"
        else -> null
    }

    private fun act(vararg pairs: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*pairs)

    private fun matchRaw(command: String, platform: String): List<Map<String, Any?>>? {
        val c = line(command)
        if (c.isEmpty() || c.codePointCount(0, c.length) > 60) return null
        shortcut(c)?.let { return if (platform == "desktop" && !it.browser) press(it) else null }  // before "... kholo": a new tab is not an app
        matchHindi(c, platform)?.let { return it }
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
            if (name.split(Regex("\\s+")).size > 4 || JOINER.containsMatchIn(name) || noApp.matches(name)) return null
            return open(name)
        }
        return null
    }

    private fun open(name: String): List<Map<String, Any?>> =
        listOf(act("action" to "open_app", "name" to name, "reason" to "Opening $name".take(60)),
            act("action" to "done", "summary" to "Opened $name", "success" to true))

    private fun matchHindi(c: String, platform: String): List<Map<String, Any?>>? {
        HI_SCROLL.matchEntire(c)?.let { m ->
            val direction = HI_DIR.getValue(m.groupValues[1].lowercase())
            if (platform == "android") {
                val opposite = mapOf("up" to "down", "down" to "up").getValue(direction)
                return listOf(act("action" to "swipe", "direction" to opposite, "reason" to "Scrolling $direction"))
            }
            return listOf(act("action" to "scroll", "direction" to direction, "amount" to 3L, "reason" to "Scrolling $direction"))
        }
        if (HI_BACK.matches(c)) {
            return if (platform == "android") listOf(act("action" to "back", "reason" to "Going back"))
            else listOf(act("action" to "hotkey", "keys" to listOf("alt", "left"), "reason" to "Going back"))
        }
        if (HI_HOME.matches(c)) return if (platform == "android") listOf(act("action" to "home", "reason" to "Going home")) else null
        HI_OPEN.matchEntire(c)?.let { m ->
            val name = m.groupValues[1].trim()
            if (name.split(Regex("\\s+")).size > 3 || HI_JOINER.containsMatchIn(name)) return null
            val known = HI_APPS[name] ?: HI_APPS[name.lowercase()]
            if (known != null) return open(known)
            if (DEVANAGARI.containsMatchIn(name)) return null
            return open(name)
        }
        return null
    }
}
