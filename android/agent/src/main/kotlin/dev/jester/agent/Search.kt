package dev.jester.agent

import java.text.Normalizer

/**
 * A search without a model: "open Chrome and search about X", "open Play Store and search X". Only what is clear; the rest is for the
 * model. What you search goes into the browser's own address bar, or into the search field of the one app you named, and only while
 * that app is in front and shows it. The same as jester_core.search; both read spec/search.json and run spec/fixtures/search.json.
 */
object Search {
    /** [app]: the app to open first, "" if you named none. [inside]: the app whose own search it is, "": the web, in a browser. */
    data class Wanted(val app: String, val query: String, val inside: String = "")

    private val s by lazy { Spec.loadJson("search.json") }
    private fun one(key: String) = Regex(s.str(key), RegexOption.IGNORE_CASE)
    private fun all(key: String) = s.strings(key).map { Regex(it, RegexOption.IGNORE_CASE) }
    private val open by lazy { all("open_and") }
    private val web by lazy { all("web") }
    private val search by lazy { all("search") }
    private val more by lazy { one("more_than_a_search") }
    private val bar by lazy { one("address_bar") }
    private val isSearch by lazy { one("is_search") }
    private val notSearch by lazy { one("not_search") }
    private val atOnce by lazy { s.strings("types_at_once").toSet() }
    private val mostTaps by lazy { s.num("most_taps")!!.toInt() }
    private val longestName by lazy { s.num("longest_name")!!.toInt() }
    private val browsers by lazy { s.strings("browsers").toSet() }

    /** How long an app that was just opened may take to come to the front, and then to show its search. Tests change them. */
    @Volatile var appWaitS = Spec.loadJson("search.json").num("app_wait_s")!!
    @Volatile var fieldWaitS = Spec.loadJson("search.json").num("field_wait_s")!!

    /** How to hand the words to this app: the link it opens, or "" for Android's own SEARCH request. Null: it takes neither. */
    fun direct(pkg: String, query: String): String? = s.map("android_direct")[pkg].asMap()?.let {
        it.str("view").replace("{q}", java.net.URLEncoder.encode(query, "UTF-8").replace("+", "%20"))
    }

    fun summary(w: Wanted) = "Searched ${w.inside.ifEmpty { "the web" }} for “${w.query}”"

    fun isBrowser(name: String) = Apps.words(name).any { it in browsers }

    private fun first(patterns: List<Regex>, text: String) = patterns.firstNotNullOfOrNull { it.find(text) }

    /** [opened]: the app that was just opened for the first part of what you said. [have]: the installed apps, where they are known. */
    fun match(command: String, opened: String = "", have: List<String> = emptyList()): Wanted? {
        var c = Normalizer.normalize(command, Normalizer.Form.NFC).trim().split(Rx.u("\\s+")).joinToString(" ").trimEnd('.', '!', '?', '।')
        var app = ""
        var inside = ""
        val m0 = first(open, c)
        if (m0 != null) {
            app = Fastpath.HI_APPS[m0.groupValues[1]] ?: m0.groupValues[1]
            c = m0.groupValues[2]
            if (!browsers.containsAll(Apps.bare(app))) {
                if (isBrowser(app)) return null                                       // "the Chrome settings"
                app = have[Clauses.whole(Apps.words(app), have) ?: return null]       // no app you have
                inside = app
            }
        } else if (opened.isNotEmpty() && !isBrowser(opened)) inside = opened
        val m = if (inside.isNotEmpty()) (if (first(web, c) != null) null else first(search, c))
            else first(web + if (app.isNotEmpty() || isBrowser(opened)) search else emptyList(), c)
        val q = m?.groupValues?.get(1) ?: return null
        if (q.codePointCount(0, q.length) > (s.num("longest") ?: 0.0) || more.containsMatchIn(q)) return null
        return Wanted(app, q, inside)
    }

    /** [name]: what the app in front is called, if the device knows. */
    fun inFront(w: Wanted, obs: Observation, name: String? = null): Boolean = when {
        w.inside.isEmpty() -> {
            val wanted = Apps.words(w.app).intersect(browsers) - "browser"
            val front = Apps.words(obs.app).intersect(browsers)
            val edge = setOf("edge", "msedge", "emmx")
            front.isNotEmpty() && (wanted.isEmpty() || wanted.any { it in front } ||
                (wanted.any { it in edge } && front.any { it in edge }))
        }
        name != null -> Apps.words(name) == Apps.words(w.inside)
        else -> Apps.words("${obs.app} ${obs.windowTitle}").containsAll(Apps.bare(w.inside))
    }

    private fun tail(e: Element) = e.nativeId.substringAfterLast('/')

    private fun saysSearch(e: Element): Boolean {
        val texts = listOf(e.name, e.description, tail(e)).filter { it.isNotEmpty() }
        return e.label().codePointCount(0, e.label().length) <= longestName && texts.any { isSearch.containsMatchIn(it) } && texts.none { notSearch.containsMatchIn(it) }
    }

    /** What to do on this screen, with the right app in front: type into its search (and done), or one press on the way there. Null:
     *  there is nothing to search with, yet. [tapped]: what was pressed already. */
    fun look(w: Wanted, obs: Observation, tapped: Collection<String> = emptyList()): List<Map<String, Any?>>? {
        fun found(e: Element) = e.enabled && !e.password &&
            (if (w.inside.isNotEmpty()) saysSearch(e) else bar.containsMatchIn("${e.name} ${e.description}"))
        val touch = obs.platform == "android"
        fun press(e: Element) = linkedMapOf<String, Any?>("action" to if (touch) "tap" else "click", "target" to linkedMapOf("element" to e.id.toLong()),
            "reason" to "Press ${e.label().ifEmpty { "Search" }}".take(60))
        val fields = obs.elements.filter { it.editable && found(it) }
        (fields.firstOrNull { it.focused } ?: fields.firstOrNull())?.let { field ->
            // A box that only looks like the field: the real one comes with the keyboard.
            if (touch && !field.focused && tail(field) !in atOnce && field.label() !in tapped) return listOf(press(field))
            return listOf(
                linkedMapOf("action" to "type", "target" to linkedMapOf("element" to field.id.toLong()), "text" to w.query, "clear" to true, "submit" to true,
                    "reason" to "Searching ${w.inside.ifEmpty { "the web" }}".take(60)),
                linkedMapOf("action" to "done", "summary" to summary(w), "success" to true, "_local" to true))
        }
        if (tapped.size >= mostTaps || !(w.inside.isNotEmpty() || touch)) return null
        // "Search apps & games", not the tab "Search".
        return obs.elements.filter { it.clickable && !it.editable && found(it) && it.label() !in tapped }.maxByOrNull { it.label().length }?.let { listOf(press(it)) }
    }
}
