package dev.jester.agent

import kotlin.math.hypot

/**
 * Can a model be the pixel finder? Ask it to point at three things in drawn pictures, and learn how it writes a position.
 * Same rules and pictures as jester_core/pointing.py (spec/pointing.json). Nothing of your screen is sent.
 */
object Pointing {
    /** [coords]: how it writes positions, "" = it can't do this job. [hits]: of the three. */
    class Result(val coords: String, val hits: Int, val why: String = "")

    private class Picture(val w: Int, val h: Int, val what: String, val x: Double, val y: Double, val png: String)

    private val rules by lazy { Spec.loadJson("pointing.json") }
    private val pictures by lazy { rules.list("pictures").mapNotNull { it.asMap() }.map {
        Picture(it.num("w")!!.toInt(), it.num("h")!!.toInt(), it.str("what"), it.num("x")!!, it.num("y")!!, it.str("png")) } }
    private val NUMBERS = Regex("(?<![\\w.])\\d+(?:\\.\\d+)?")
    private val order by lazy { rules.strings("order") }

    /** How many of the three replies land on the spot when read this way. */
    fun hits(replies: List<String>, coords: String): Int = replies.zip(pictures).count { (text, p) ->
        val at = try { Grounder.parsePoint(text, coords, p.w to p.h) } catch (_: ParseError) { null } catch (_: IllegalArgumentException) { null }
        val fractions = coords != "norm1" || NUMBERS.findAll(text).none { it.value.toDouble() > 1 }      // bigger numbers are taken for something else
        fractions && at != null && hypot(at.first - p.x, at.second - p.y) <= rules.num("tolerance")!!
    }

    /** The one way of reading that puts every reply on its spot, "" if none does. */
    fun learn(replies: List<String>): String = order.firstOrNull { hits(replies, it) == pictures.size }.orEmpty()

    /** The most the test can cost, null when the price isn't known. */
    fun cost(m: CatModel): Double? = if (m.free) 0.0 else if (m.varies || m.priceIn == null || m.priceOut == null) null
        else 2 * pictures.size * (rules.num("tokens_in")!! * m.priceIn + rules.num("tokens_out")!! * m.priceOut + m.priceRequest)

    /** Up to six short requests, only when you press the button. */
    fun run(router: Router, ref: String): Result {
        val one = listOf(AgentConfig.splitRef(ref))
        val info = router.cfg.modelInfo(one[0].first, one[0].second)
        fun ask(coords: String) = pictures.map { p ->
            info.coords = coords
            router.complete("pointing test", listOf(Message("user", Grounder.prompt(p.what, info, "android", p.w to p.h),
                listOf(ModelImage(p.png, "image/png", p.w, p.h)))), maxTokens = 200, jsonMode = info.promptStyle == "json", chain = one).response.text
        }
        return try {
            var want = order.first()
            var replies = ask(want)
            val other = if (hits(replies, want) < replies.size) learn(replies) else ""
            if (other.isNotEmpty()) { want = other; replies = ask(want) }           // it has a way of its own: ask in that way, to be sure
            val n = hits(replies, want)
            if (n == replies.size) Result(want, n) else Result("", n, "It hit $n of ${replies.size} spots, so its taps would land in the wrong place.")
        } catch (e: ProviderError) {
            Result("", 0, "It didn't answer: " + Redact.apply(e.message.orEmpty()).take(200))
        } catch (e: BudgetExceeded) {
            Result("", 0, "It didn't answer: " + e.message.orEmpty())
        }
    }
}
