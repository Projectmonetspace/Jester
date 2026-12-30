package dev.jester.agent

/** An eligibility hint only. The paired PC rechecks admission, permissions, cost and the actual plan. */
object PublicResearch {
    private val query = Regex("""^(?:please |can you |could you )?(?:compare|research|check|find|look up|which|what are|when do|how much|who has)\b""", RegexOption.IGNORE_CASE)
    private val splitSubjects = Regex("""\s(?:and|or|versus|vs\.?)\s+\S""", RegexOption.IGNORE_CASE)
    private val fact = Regex("""\b(?:prices?|costs?|hours|times?|admission|tickets?|closing|opens|closes|flights?|fares?|schedules?|reviews?|specifications|specs|features|availability|weather|policies|rates?|online|websites?)\b|https?://""", RegexOption.IGNORE_CASE)
    private val exclude = Regex("""\b(?:open|opening and closing|prices and hours|hours and prices|pros and cons|my|our|private|local|files?|folders?|documents?|email|inbox|account|password|secret|token|api key|calendar|screen|clipboard|send|write|save|delete|download|upload|buy|book|purchase|order|post|submit|click|type|install|launch|minimize|then|without|never|avoid|offline|instead|not|don’t|don't|single|one tab|one agent|no)\b|[|;]""", RegexOption.IGNORE_CASE)
    private val extra = Regex("""\b(?:append|add|message|mail|export|share|print|copy|forward|text|call|log in|sign in|intranet|payroll|credentials?|contacts?|customers?|history|address book|personal|again|here|there|those|these|that|them|cancel|stop|wait|actually|forget|except|ignore|only one|after|before|depending|based on|if|using|skip|scratch that|i meant?|just kidding|yourself|on your own|this|first and second|gmail|outlook|slack|crm|internal|localhost|dashboard|spreadsheets?|invoices?|appointments?|paste|switch|reserve|tell|set a|remind|and close|and pick|and choose|and pay|flights and hotels|hours and tickets|tickets and hours|and do|and make|and create|and run)\b|@|[\r\n]""", RegexOption.IGNORE_CASE)
    private val repeated = Regex("""\b([\w-]{1,40}(?: [\w-]{1,40}){0,2}) (?:and|or|vs\.?|versus) \1[.?!]?$""", RegexOption.IGNORE_CASE)
    private val link = Regex("""https?://\S*""", RegexOption.IGNORE_CASE)
    private val publicForm = Regex("""https?://(?:[a-z0-9-]{1,63}\.){1,12}[a-z]{2,63}(?:/[\w./~-]*)?[.,]?""", RegexOption.IGNORE_CASE)
    private val pairs by lazy { Spec.loadJson("research-pairs.json") }
    private val products by lazy { pairs.strings("products").toSet() }
    private val phrases by lazy { pairs.list("phrases").map { it.asList()!!.filterIsInstance<String>() } }

    private fun publicPair(text: String): Boolean {
        val request = text.lowercase().trimEnd('.', '?', '!', '।').trimEnd()
        val aliases = pairs.map("aliases")
        for ((start, join, end) in phrases) {
            if (!request.startsWith(start) || !request.endsWith(end)) continue
            val body = request.removePrefix(start).removeSuffix(end)
            val i = body.indexOf(join)
            if (i < 0) continue
            val a = body.take(i).let { aliases.str(it, it) }
            val b = body.drop(i + join.length).let { aliases.str(it, it) }
            if (a != b && a in products && b in products) return true
        }
        return false
    }
    private val comparison = Regex("""(?:please |can you |could you )?compare (?:the )?([\w+ -]{1,60}?) (?:and|vs\.?|versus) (?:the )?([\w+ -]{1,60}?)(?:,? please)?[.?!]?""", RegexOption.IGNORE_CASE)
    private val weather = Regex("""(?:([a-z]+) aur ([a-z]+) ka mausam batao|([\u0900-\u097f]+) और ([\u0900-\u097f]+) का मौसम बताओ)[.!?।]?""", RegexOption.IGNORE_CASE)
    private const val PLACE = "([a-z]+(?: [a-z]+){0,2})"
    private val maps = Regex("""(?:please )?find (?:me )?(?:(\d{1,3}) )?(?:public )?(?:business listings|leads) on google maps in $PLACE and $PLACE[.?!]?""", RegexOption.IGNORE_CASE)
    private val ambiguous = Regex("""\b(?:and|or|skip)\b""", RegexOption.IGNORE_CASE)

    fun matches(text: String): Boolean {
        if (text.length > 4000 || exclude.containsMatchIn(text) || extra.containsMatchIn(text)) return false
        if (query.containsMatchIn(text) && splitSubjects.containsMatchIn(text) && fact.containsMatchIn(text)) {
            return !repeated.containsMatchIn(text) && link.findAll(text).all { publicForm.matches(it.value) }
        }
        if (text.length > 400) return false
        if (publicPair(text)) return true
        comparison.matchEntire(text)?.destructured?.let { (a, b) ->
            return !a.equals(b, true) && a.lowercase() in products && b.lowercase() in products
        }
        weather.matchEntire(text)?.groupValues?.let { m ->
            return if (m[1].isEmpty()) m[3] != m[4] else !m[1].equals(m[2], true)
        }
        maps.matchEntire(text)?.destructured?.let { (count, a, b) ->
            return (count.isEmpty() || count.toInt() in 2..100) && !a.equals(b, true) &&
                !ambiguous.containsMatchIn("$a $b")
        }
        return false
    }
}
