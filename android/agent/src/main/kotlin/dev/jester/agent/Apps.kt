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
    fun bare(name: String): List<String> = stripped(words(name))

    private fun stripped(words: List<String>): List<String> {
        var w = words
        while (w.size > 1 && w.take(1) in makers) w = w.drop(1)
        while (true) {
            val n = listOf(2, 1).firstOrNull { w.size > it && w.takeLast(it) in kinds } ?: return w
            w = w.dropLast(n)
        }
    }

    /** An entry beside the app: "Uninstall Foo", "Foo Help". */
    private val lengths by lazy { beside.map { it.size }.distinct() }
    private fun helper(w: List<String>) = w.size > 1 && lengths.any { w.take(it) in beside || w.takeLast(it) in beside }

    /** One private lookup per sentence. Repeated updates often ask twice about the same app.
     * Discard the last candidate with the sentence. Never share it between listeners. */
    internal class WholeNames(have: List<String>) {
        val labels = have.toList()
        private var candidate: String? = null
        private var result: Int? = null

        fun find(name: String): Int? {
            if (candidate != name) {
                result = choose(name, labels)?.takeIf { it.whole }?.index
                candidate = name
            }
            return result
        }
    }

    fun choose(name: String, have: List<String>): Found? {
        val request = words(name)
        val want = stripped(request)
        val joined = request.joinToString("")
        val short = want.joinToString("")
        if (want.isEmpty()) return null
        val named = mutableListOf<Int>()
        val partly = mutableListOf<Int>()
        for ((i, h) in have.withIndex()) {
            val w = words(h)
            if (w.isEmpty()) continue
            if (w.joinToString("") == joined) return Found(i, true)
            if (helper(w)) continue
            val b = stripped(w)
            if (b.joinToString("") == short) named += i
            else if (b.takeLast(want.size) == want || b.take(want.size) == want) partly += i
        }
        for ((found, whole) in listOf(named to true, partly to false)) {
            if (found.isEmpty()) continue
            return if (found.map { words(have[it]) }.toSet().size == 1) Found(found[0], whole) else null
        }
        return null
    }
}
