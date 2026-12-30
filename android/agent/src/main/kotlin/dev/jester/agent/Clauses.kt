package dev.jester.agent

/**
 * The first part of a spoken command: "open Chrome and …" may open Chrome while you are still speaking. Only opening an app may ever
 * begin early. The same as jester_core.clauses; both read spec/clauses.json and run spec/fixtures/clauses.json.
 */
object Clauses {
    private val s by lazy { Spec.loadJson("clauses.json") }
    private fun phrases(key: String) = s.strings(key).map { Apps.words(it) }.sortedByDescending { it.size }
    private val open by lazy { phrases("open") }
    private val after by lazy { phrases("open_after") }
    private val polite by lazy { phrases("polite") }
    private val joins by lazy { phrases("joins") }
    private val mind by lazy { phrases("changed_mind") }
    private val between by lazy { s.strings("between").map { Apps.words(it)[0] }.toSet() }
    private val most by lazy { (s.num("most_words") ?: 4.0).toInt() }

    private val articles by lazy { s.strings("articles").toSet() }
    private val saidAs by lazy {
        s["said_as"].asMap()!!.flatMap { (name, ps) -> (ps as List<*>).map { it.toString().split(" ") to name } }.toMap()
    }
    private val sounds by lazy { s.list("sounds").map { p -> (p as List<*>).let { it[0].toString() to it[1].toString() } } }
    private val silent by lazy { s.str("silent") }
    private val fewest by lazy { (s.num("fewest_sounds") ?: 3.0).toInt() }

    /** The app must have been the same for this much more sound: two looks in a row. */
    const val STEADY_S = 0.1

    /** "Open Chrome" and then nothing new for so long: that was all of it, or enough of it. */
    const val STILL_S = 0.5

    /** Letters: a name that nothing else is mistaken for. */
    const val LONG_NAME = 6

    /** "opening" may become "open Excel" in the next steps. */
    const val PATIENCE_S = 0.5

    /** The words of what a recogniser heard, with the apps it has no word for put back together ("what's app"). */
    private fun heard(text: String): List<String> {
        var w = Apps.words(text)
        val out = mutableListOf<String>()
        while (w.isNotEmpty()) {
            val n = listOf(3, 2).firstOrNull { it <= w.size && w.take(it) in saidAs } ?: 1
            out += saidAs[w.take(n)] ?: w[0]
            w = w.drop(n)
        }
        return out
    }

    /** The consonants, with those that are often mistaken for each other taken as one: "discord" and "discard" are tskrt. */
    private fun sound(name: List<String>): String {
        val t = sounds.fold(name.joinToString("")) { a, (x, y) -> a.replace(x, y) }
        return buildString { for (c in t) if (c !in silent && lastOrNull() != c) append(c) }
    }

    /** They sound the same, but for one consonant too many or too few. */
    fun alike(a: List<String>, b: List<String>): Boolean {
        val (short, long) = listOf(sound(a), sound(b)).sortedBy { it.length }
        if (short.length < fewest - 1 || long.length < fewest || long.length - short.length > 1) return false
        return short == long || (short.length != long.length && long.indices.any { long.removeRange(it, it + 1) == short })
    }

    /** The name after "open", and whether "and" follows it. */
    data class Command(val name: List<String>, val joined: Boolean)

    /** What is left once the app is open. [changed]: you thought better of it; the app stays open, and that is said. */
    data class Rest(val text: String = "", val changed: Boolean = false)

    /** How many words of a phrase stand at place i (the longest one), or 0. */
    private fun at(w: List<String>, i: Int, p: List<List<String>>): Int =
        p.firstOrNull { i + it.size <= w.size && w.subList(i, i + it.size) == it }?.size ?: 0

    private fun start(w: List<String>): Int {
        var i = 0
        while (true) { val n = at(w, i, polite); if (n == 0) return i; i += n }
    }

    private fun tidy(name: List<String>): List<String> {
        var out = name
        while (out.size > 1 && out.first() in between) out = out.drop(1)
        while (out.size > 1 && out.last() in between) out = out.dropLast(1)
        return out
    }

    /** "start karo": the name should have come first. */
    private fun verb(w: List<String>, i: Int): Int = at(w, i, open).let { if (it == 1 && at(w, i, after) > 0) 0 else it }

    /** Null: these words don't begin with an order to open something, and no more words will change that. */
    fun command(w: List<String>): Command? {
        val i = start(w)
        if (i == w.size) return Command(emptyList(), false)
        val n = verb(w, i)
        if (n > 0) {
            for (j in i + n + 1 until minOf(w.size, i + n + most + 3)) if (at(w, j, joins) > 0) return Command(tidy(w.subList(i + n, j)), true)
            return if (w.size - i - n <= most + 2) Command(tidy(w.subList(i + n, w.size)), false) else null
        }
        if (open.any { it.take(w.size - i) == w.subList(i, w.size) }) return Command(emptyList(), false)     // "switch", so far
        for (j in i + 1 until minOf(w.size, i + most + 2)) {                                                // "Chrome kholo aur …"
            val k = at(w, j, after)
            if (k > 0) return Command(tidy(w.subList(i, j)), at(w, j + k, joins) > 0)
        }
        return if (w.size - i <= most) Command(emptyList(), false) else null
    }

    /** The one app that is called this, by its whole name. */
    fun whole(name: List<String>, have: List<String>): Int? =
        if (name.size in 1..most) Apps.choose(name.joinToString(" "), have)?.takeIf { it.whole }?.index else null

    /** The app right after "open", whatever comes next: the grammar has no words for the rest of your sentence. */
    private fun suggests(w: List<String>, lookup: (List<String>) -> Int?): Int? {
        val i = start(w)
        val n = at(w, i, open)
        if (n == 0) return command(w)?.let { lookup(it.name) }
        return (minOf(w.size, i + n + most + 1) downTo i + n + 1).firstNotNullOfOrNull { lookup(tidy(w.subList(i + n, it))) }
    }

    /** The app that "open <app> and …" begins with, if more is left to do after it and you didn't think better of it. */
    fun first(text: String, have: List<String>): String? {
        val c = command(heard(text))?.takeIf { it.joined } ?: return null
        val app = have[whole(c.name, have) ?: return null]
        return rest(text, app, have)?.takeIf { it.text.isNotEmpty() && !it.changed }?.let { app }
    }

    /** One sentence, look by look. [over]: nothing can come any more, so nobody needs to go on listening for it. */
    class Early(have: List<String>) {
        private val catalogue = Apps.WholeNames(have)
        private val have = catalogue.labels
        private fun lookup(name: List<String>): Int? =
            if (name.size in 1..most) catalogue.find(name.joinToString(" ")) else null
        var over = false
            private set
        private var last: Int? = null
        private var since = 0.0
        private var words: List<String> = emptyList()
        private var named: Int? = null         // the app whose very name dictation has written, and since when
        private var namedAt = 0.0
        private var still = 0.0                // since when dictation has heard nothing new
        private var all: Int? = null           // the app, if the words so far are "open <app>" and no more
        private var not: Double? = null        // since when it hasn't been an order to open an app; the next look may correct that

        /** [suggested]: what a grammar of such orders has heard so far, [dictated]: what free dictation has; both without the wake
         *  word. [at]: how much sound that was, in seconds. Returns the app to open (its place in the list), once. */
        fun feed(suggested: String, dictated: String, at: Double): Int? {
            if (over) return null
            val app = suggests(heard(suggested), ::lookup)
            if (app != last) { last = app; since = at }
            val now = heard(dictated)
            if (now != words) { words = now; still = at }
            val order = command(words)
            var fits = order != null
            all = null
            val exact = order?.let { lookup(it.name) }
            if (exact != named) { named = exact; namedAt = at }
            val said = exact ?: app?.takeIf { order != null && words.none { w -> w in articles } && alike(order.name, Apps.bare(have[it])) }
            if (order != null && !order.joined && app != null && said == app) {
                all = app
                if (at - maxOf(still, since) >= STILL_S) { over = true; return app }
            }
            if (order != null && order.joined) {
                if (said != null && said == app && at - since >= STEADY_S) { over = true; return app }
                // the grammar heard no app, but dictation, which knows every word, wrote its name
                if (app == null && exact != null && order.name.sumOf { it.length } >= LONG_NAME && at - namedAt >= STEADY_S) {
                    over = true
                    return exact
                }
                fits = said != null                 // "open the page about Chrome and": no app is called that
            }
            val began = not
            if (fits) not = null else if (began == null) not = at else if (at - began >= PATIENCE_S) over = true
            return null
        }

        /** The sentence is over, and it was "open <app>": the app to open, unless that has happened. */
        fun end(): Int? { val done = over; over = true; return if (done) null else all }
    }

    private val WORD = Regex("[^\\s,.;:!?।؟…–—]+")
    private val STOP = Regex("^\\s*[,.;:!?।؟…–—]")

    /** The whole sentence without its first part. Null: it doesn't begin with opening [app], so the whole sentence counts. */
    fun rest(text: String, app: String, have: List<String>): Rest? {
        val w = mutableListOf<String>()
        val ends = mutableListOf<Int>()
        for (m in WORD.findAll(text)) for (x in Apps.words(m.value)) { w += x; ends += m.range.last + 1 }
        val i = start(w)
        val n = verb(w, i)
        var end: Int? = null
        for (j in i + 1..minOf(w.size, i + n + most + 2)) {
            if (n > 0 && j <= i + n) continue
            val more = if (n > 0) 0 else at(w, j, after)
            if (n == 0 && more == 0) continue
            val k = whole(tidy(w.subList(i + n, j)), have)
            if (k != null && have[k] == app) end = j + more                 // the longest name that fits
        }
        var e = end ?: return null
        val left = text.substring(ends[e - 1])
        if (left.isNotEmpty() && at(w, e, joins) == 0 && !STOP.containsMatchIn(left)) return if (e < w.size) null else Rest()
        e += at(w, e, joins)
        var changed = false
        while (true) { val k = at(w, e, mind); if (k == 0) break; e += k; changed = true }
        if (e >= w.size) return Rest("", changed)
        return Rest(text.substring(ends[e - 1]).trimStart(' ', '\t', ',', '.', ';', ':', '!', '?', '।', '؟', '…', '–', '—'), changed)
    }
}
