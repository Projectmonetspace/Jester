package dev.jester.agent

import java.text.Normalizer

/**
 * Which of the installed apps is meant by "chrome", "word" or "files"? One clear answer or none: with two apps that fit equally
 * well, nobody guesses. The same as jester_core.apps; both read spec/apps.json and run spec/fixtures/apps.json.
 */
object Apps {
    data class Found(val index: Int, val whole: Boolean)

    private val sets by lazy { Spec.loadJson("apps.json").let { s -> listOf("makers", "kinds", "not_the_app").map { k -> s.strings(k).map { it.split(" ") }.toSet() } } }
    private val makers get() = sets[0]
    private val kinds get() = sets[1]
    private val beside get() = sets[2]
    private val NOT_A_WORD = Regex("[^\\p{L}\\p{N}\\p{M}]+")

    /** The words of a name, small, without signs. */
    fun words(name: String): List<String> =
        Normalizer.normalize(name, Normalizer.Form.NFC).lowercase().split(NOT_A_WORD).filter { it.isNotEmpty() }

    /** The words that name the app: without its maker in front and its kind at the end, as long as something is left. */
    fun bare(name: String): List<String> {
        var w = words(name)
        while (w.size > 1 && w.take(1) in makers) w = w.drop(1)
        while (true) {
            val n = listOf(2, 1).firstOrNull { w.size > it && w.takeLast(it) in kinds } ?: return w
            w = w.dropLast(n)
        }
    }

    /** An entry beside the app: "Uninstall Foo", "Foo Help". */
    private fun helper(w: List<String>) = w.size > 1 && beside.any { w.take(it.size) == it || w.takeLast(it.size) == it }

    fun choose(name: String, have: List<String>): Found? {
        val want = bare(name)
        val joined = words(name).joinToString("")
        if (want.isEmpty()) return null
        val named = mutableListOf<Int>()
        val partly = mutableListOf<Int>()
        for ((i, h) in have.withIndex()) {
            val w = words(h)
            if (w.isEmpty()) continue
            if (w.joinToString("") == joined) return Found(i, true)
            if (helper(w)) continue
            val b = bare(h)
            if (b.joinToString("") == want.joinToString("")) named += i
            else if (b.takeLast(want.size) == want || b.take(want.size) == want) partly += i
        }
        for ((found, whole) in listOf(named to true, partly to false)) {
            if (found.isEmpty()) continue
            return if (found.map { words(have[it]) }.toSet().size == 1) Found(found[0], whole) else null
        }
        return null
    }
}
