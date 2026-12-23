package dev.jester.agent

import java.text.Normalizer

/**
 * A web search without a model: "open Chrome and search about X". Only what is clear; the rest is for the model. What you search
 * goes into the browser's own address bar, so it is used only when a browser is in front and shows one. The same as
 * jester_core.search; both read spec/search.json and run spec/fixtures/search.json.
 */
object Search {
    /** [app]: the browser to open first, "" if you named none. */
    data class Wanted(val app: String, val query: String)

    private val s by lazy { Spec.loadJson("search.json") }
    private fun all(key: String) = s.strings(key).map { Regex(it, RegexOption.IGNORE_CASE) }
    private val open by lazy { all("open_and") }
    private val web by lazy { all("web") }
    private val search by lazy { all("search") }
    private val more by lazy { Regex(s.str("more_than_a_search"), RegexOption.IGNORE_CASE) }
    private val bar by lazy { Regex(s.str("address_bar"), RegexOption.IGNORE_CASE) }
    private val browsers by lazy { s.strings("browsers").toSet() }

    fun isBrowser(name: String) = Apps.words(name).any { it in browsers }

    /** [opened]: the app that was just opened for the first part of what you said. */
    fun match(command: String, opened: String = ""): Wanted? {
        var c = Normalizer.normalize(command, Normalizer.Form.NFC).trim().split(Rx.u("\\s+")).joinToString(" ").trimEnd('.', '!', '?', '।')
        var app = ""
        open.firstNotNullOfOrNull { it.find(c) }?.let { m ->
            app = Fastpath.HI_APPS[m.groupValues[1]] ?: m.groupValues[1]
            c = m.groupValues[2]
            if (!browsers.containsAll(Apps.bare(app))) return null        // not "the Chrome settings"
        }
        val known = app.isNotEmpty() || isBrowser(opened)
        val q = (web + if (known) search else emptyList()).firstNotNullOfOrNull { it.find(c) }?.groupValues?.get(1) ?: return null
        if (q.codePointCount(0, q.length) > (s.num("longest") ?: 0.0) || more.containsMatchIn(q)) return null
        return Wanted(app, q)
    }

    /** Null: no browser is in front, or its address bar can't be seen. */
    fun batch(query: String, obs: Observation): List<Map<String, Any?>>? {
        if (!isBrowser(obs.app)) return null
        val field = obs.elements.firstOrNull { it.editable && it.enabled && bar.containsMatchIn("${it.name} ${it.description}") } ?: return null
        return listOf(
            linkedMapOf("action" to "type", "target" to linkedMapOf("element" to field.id.toLong()), "text" to query, "clear" to true, "submit" to true,
                "reason" to "Searching the web"),
            linkedMapOf("action" to "done", "summary" to "Searched the web for “$query”", "success" to true, "_local" to true))
    }
}
