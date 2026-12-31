package dev.jester.agent

import java.io.File
import java.text.Normalizer
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.temporal.ChronoUnit
import java.util.UUID

/**
 * Schedules: tasks and reminders for later, set by saying so ("every morning at 9 check my email", "remind me at 6
 * to call Mum"). Port of jester_core/schedule.py: the phrases are in spec/schedule.json, and both sides must pass
 * spec/fixtures/schedule.json. Times are local wall-clock times.
 *
 * A run is marked on disk before it starts, so a crash can lose one but never do one twice. Watching folders and
 * "when Jester starts" are for the desktop; arriving somewhere and other apps' notifications are for the phone.
 */
class Schedules(private val file: File, private val clock: () -> LocalDateTime = { LocalDateTime.now() }) {
    data class Command(val intent: String, val kind: String = "task", val text: String = "", val whenAt: Map<String, Any?> = emptyMap())

    /** [late]: how long ago it should have run. [missed]: too late to catch up; tell, don't run. */
    data class Due(val item: Map<String, Any?>, val late: Duration = Duration.ZERO, val missed: Boolean = false)

    var items: List<Map<String, Any?>> = emptyList()
        private set
    var paused = false
        private set

    init { read() }

    @Synchronized private fun read() {
        try {
            val d = Json.parse(Vault.read(file)).asMap()!!
            items = d.list("schedules").mapNotNull { it.asMap() }.filter(::valid)
            paused = d.bool("paused")
        } catch (e: Exception) {
            items = emptyList()
        }
    }

    private fun write(): Boolean = Vault.write(file, Json.write(mapOf("paused" to paused, "schedules" to items)))

    private fun change(id: String, f: (MutableMap<String, Any?>) -> Unit) {
        items = items.map { if (it.str("id") == id) it.toMutableMap().also(f) else it }
    }

    // ------------------------------------------------------------------ changes

    @Synchronized fun add(text0: String, whenAt: Map<String, Any?>, kind: String = "task"): Pair<Boolean, String> {
        val r = rules()
        val now = clock()
        val text = text0.trim().split(WS).joinToString(" ")
        if (Memory.words(text).isEmpty() || text.length > r.num("max_text_chars")!!.toInt()) return false to "Say what to do in a sentence or two."
        if (Memory.sensitive(text).isNotEmpty() || Redact.apply(text) != text)
            return false to "I don't keep passwords, PINs, codes, keys or card and account numbers in a schedule."
        val next = nextRun(whenAt, now)
        if (next == null && whenAt.str("type") !in EVENTS) return false to "That time has already passed."
        if (items.size >= r.num("max_items")!!.toInt()) return false to "There are already ${items.size} schedules; cancel some first."
        val before = items
        items = items + linkedMapOf<String, Any?>("id" to UUID.randomUUID().toString().take(8), "kind" to kind, "text" to text,
            "when" to whenAt, "next" to next?.let(::iso), "on" to true, "added" to iso(now))
        if (!write()) { items = before; return false to "I couldn't save that schedule." }
        val said = describe(whenAt, now)
        return true to if (kind == "remind") "I'll remind you $said: $text." else
            "Scheduled $said: $text. Say “cancel that schedule” if I got it wrong."
    }

    @Synchronized fun remove(ids: Set<String>) { items = items.filter { it.str("id") !in ids }; write() }

    @Synchronized fun switch(id: String, on: Boolean) {
        change(id) {
            it["on"] = on; it["fails"] = 0L; it.remove("retry"); it.remove("fired")
            it["next"] = nextRun(it.map("when"), clock())?.let(::iso)
        }
        write()
    }

    /** What fell due during the pause is skipped, not run all at once. */
    @Synchronized fun setPaused(on: Boolean) {
        paused = on
        val now = clock()
        if (!on) items = items.map { i ->
            val next = time(i["next"])
            if (next != null && !next.isAfter(now) && i.map("when").str("type") != "once")
                i + ("next" to nextRun(i.map("when"), now)?.let(::iso)) else i
        }
        write()
    }

    /** The schedules these words fit best (all with the same score). */
    fun find(name: String): List<Map<String, Any?>> {
        val want = Memory.words(name).filter { it.length > 1 || it.all(Char::isDigit) }
        val now = clock()
        var best = emptyList<Map<String, Any?>>()
        var top = 0
        for (i in items) {
            val have = Memory.words(i.str("text") + " " + describe(i.map("when"), now)).toSet()
            val score = want.count { w -> w in have || have.any { w.length > 3 && it.take(4) == w.take(4) } }
            if (score > top) { best = listOf(i); top = score } else if (score > 0 && score == top) best = best + i
        }
        return if (want.isNotEmpty() && top * 2 >= want.size) best else emptyList()
    }

    fun line(i: Map<String, Any?>): String = (if (i.str("kind") == "remind") "Reminder " else "") +
        "${describe(i.map("when"), clock())}: ${i.str("text")}" + if (i.bool("on")) "" else " (off)"

    /** Carry out a schedule command. The reply for you, or null if this is something to do now. [event]: completes "when I get
     *  home" or "when a notification from … comes" with what this phone knows (a map), or says why it can't (a string). */
    fun handle(sentence: String, event: ((Map<String, Any?>) -> Any)? = null): String? {
        val c = parse(sentence, clock()) ?: return null
        return when (c.intent) {
            "unclear" -> c.text
            "add" -> if (c.whenAt.str("type") in setOf("file", "start")) "On the phone I can only go by the time, for example “every day at 9 …”."
                else if (c.whenAt.str("type") in EVENTS) when (val got = event?.invoke(c.whenAt) ?: "I can't notice that here.") {
                    is Map<*, *> -> add(c.text, got.asMap()!!, c.kind).second
                    else -> got.toString()
                }
                else add(c.text, c.whenAt, c.kind).second
            "list" -> if (items.isEmpty()) "Nothing is scheduled. Say for example “every day at 9 check my email”."
                else (if (paused) "Schedules are paused. " else "") + items.joinToString("\n", transform = ::line)
            "pause", "resume" -> if (items.isEmpty()) "Nothing is scheduled." else {
                setPaused(c.intent == "pause")
                if (paused) "Schedules are paused. Say “resume my schedules” to go on." else "Schedules are running again."
            }
            "cancel_all" -> items.size.let { n ->
                remove(items.map { it.str("id") }.toSet())
                if (n == 0) "Nothing is scheduled." else "Cancelled $n schedule${if (n == 1) "" else "s"}."
            }
            else -> {
                val found = if (c.intent == "cancel_last") items.takeLast(1) else find(c.text)
                when {
                    items.isEmpty() -> "Nothing is scheduled."
                    found.isEmpty() -> "I found no schedule like “${c.text.take(60)}”."
                    found.size > 1 -> "Which one?\n" + found.joinToString("\n", transform = ::line)
                    else -> { remove(setOf(found[0].str("id"))); "Cancelled: ${found[0].str("text")} (${describe(found[0].map("when"), clock())})." }
                }
            }
        }
    }

    // ------------------------------------------------------------------ running them

    /** When something is due next, for the phone's alarm. */
    @Synchronized fun nextAlarm(): LocalDateTime? = if (paused) null else
        items.filter { it.bool("on") }.flatMap { listOfNotNull(time(it["next"]), time(it["retry"])) }.minOrNull()

    /** Something happened that schedules may wait for: those that do, marked as run on disk before they are returned. The same
     *  one doesn't run again within two minutes (an app updates its notification, you walk along the edge of a place). */
    @Synchronized fun happened(type: String, fits: (Map<String, Any?>) -> Boolean): List<Due> {
        if (paused) return emptyList()
        val now = clock()
        val before = items
        val out = mutableListOf<Due>()
        items = items.mapNotNull { i ->
            val w = i.map("when")
            val last = time(i["fired"])
            if (!i.bool("on") || w.str("type") != type || "running" in i || (last != null && (!w.bool("each") || last.plusMinutes(2).isAfter(now))) || !fits(w))
                return@mapNotNull i
            val task = i.str("kind") == "task"
            val new = i.toMutableMap().also { it["fired"] = iso(now); it["tries"] = 0L; it.remove("retry"); if (task) it["running"] = iso(now) }
            out += Due(new)
            if (!task && over(new)) null else new
        }
        if (out.isNotEmpty() && !write()) { items = before; return emptyList() }
        return out
    }

    /** What should run now. Each is marked as run on disk before it is returned. */
    @Synchronized fun due(): List<Due> {
        if (paused) return emptyList()
        val now = clock()
        val limit = Duration.ofHours(rules().num("catch_up_hours")!!.toLong())
        val before = items
        val out = mutableListOf<Due>()
        items = items.mapNotNull { i ->
            if (!i.bool("on")) return@mapNotNull i
            val next = time(i["next"])
            val retry = time(i["retry"])
            val w = i.map("when")
            if (next != null && !next.isAfter(now)) {
                val late = Duration.between(latest(w, next, now), now)
                val task = i.str("kind") == "task"
                val missed = task && late > limit
                val new = i.toMutableMap().also { it.remove("retry"); it["tries"] = 0L; it["next"] = nextRun(w, now)?.let(::iso) }
                if (missed) new["last"] = last(now, false, "missed") else if (task) new["running"] = iso(now)
                out += Due(new, late, missed)
                if (over(new) && (!task || missed)) null else new
            } else if (retry != null && !retry.isAfter(now)) {
                val soon = Duration.between(retry, now) <= limit
                val new = i.toMutableMap().also { it.remove("retry"); if (soon) it["running"] = iso(now) }
                if (soon) out += Due(new)
                if (over(new) && !soon) null else new
            } else i
        }
        if (out.isNotEmpty() && !write()) { items = before; return emptyList() }  // not on disk: it could run twice
        return out
    }

    /** At start-up: runs that ended with the app. To tell you; they are not run again by themselves.
     *  [except]: these still wait for you to start them. */
    @Synchronized fun cutOff(except: Set<String> = emptySet()): List<String> {
        val lost = items.filter { it.str("kind") == "task" && it.str("id") !in except && ("running" in it || over(it)) }.map { it.str("id") }.toSet()
        if (lost.isEmpty()) return emptyList()
        val texts = items.filter { it.str("id") in lost }.map { it.str("text") }
        for (id in lost) change(id) { it.remove("running"); it["last"] = last(clock(), false, "cut off") }
        items = items.filterNot { it.str("id") in lost && over(it) }
        write()
        return texts
    }

    /** A scheduled task ended. [ok] null: you stopped or skipped it. Returns what happens next, for the notification. */
    @Synchronized fun finished(id: String, ok: Boolean?, note: String = "", again: Boolean = true): String {
        val i = (items.firstOrNull { it.str("id") == id } ?: return "").toMutableMap()
        val r = rules()
        val now = clock()
        var said = ""
        i.remove("running")
        i["last"] = last(now, ok, note)
        val tries = i.num("tries")?.toInt() ?: 0
        val waits = r.list("retry_minutes").map { (it as Number).toLong() }
        if (ok == true) { i["fails"] = 0L; i["tries"] = 0L }
        else if (ok == null) i["tries"] = 0L
        else if (again && tries < waits.size) {
            i["tries"] = tries + 1L
            i["retry"] = iso(now.plusMinutes(waits[tries]))
            said = "I'll try again in ${waits[tries]} minutes."
        } else {
            i["tries"] = 0L
            val fails = (i.num("fails")?.toLong() ?: 0L) + 1
            i["fails"] = fails
            if (fails >= r.num("give_up_after")!!.toLong() && !over(i)) {
                i["on"] = false
                said = "It failed $fails times in a row, so I turned this schedule off."
            }
        }
        items = items.mapNotNull { if (it.str("id") != id) it else if (over(i)) null else i }
        write()
        return said
    }

    private fun last(now: LocalDateTime, ok: Boolean?, note: String) = mapOf("at" to iso(now), "ok" to ok, "note" to Redact.apply(note).take(200))
    private fun over(i: Map<String, Any?>) = i["next"] == null && i["retry"] == null && i.map("when").let {
        it.str("type") == "once" || (it.str("type") in EVENTS && !it.bool("each") && i["fired"] != null)
    }

    private fun valid(i: Map<String, Any?>): Boolean = try {
        val w = i.map("when")
        listOf("next", "retry", "fired").forEach { k -> i[k]?.let { LocalDateTime.parse(it as String) } }
        describe(w, clock()); nextRun(w, clock())
        i.str("id").isNotEmpty() && Memory.words(i.str("text")).isNotEmpty() && i.str("kind") in setOf("task", "remind") &&
            w.str("type") in setOf("once", "every", "weekly") + EVENTS
    } catch (e: Exception) {
        false
    }

    private class Atom(val spec: Map<String, Any?>, val re: Regex) { val kind = spec.str("is") }
    private class Piece(val atom: Atom, val m: MatchResult) {
        /** A group, or null if it took no part in the match. */
        fun g(n: Int): String? = if (n < m.groups.size) m.groups[n]?.value else null
    }
    private class Wrong(val why: String)

    companion object {
        private val WS = Regex("\\s+")
        private val DAYS = listOf("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        private val MONTHS = listOf("January", "February", "March", "April", "May", "June", "July", "August", "September",
            "October", "November", "December")
        private val RECURRING = setOf("every", "every_part", "daily", "weekdays", "weekends", "every_day_of_week")
        /** What the phone notices by itself instead of going by the time. */
        val EVENTS = setOf("place", "notice")
        const val ASK_WHEN = "When? For example: “remind me at 6 pm to call Mum” or “remind me in 20 minutes to check the oven”."

        private fun nfc(v: Any?): Any? = when (v) {
            is String -> Normalizer.normalize(v, Normalizer.Form.NFC)
            is List<*> -> v.map(::nfc)
            is Map<*, *> -> v.entries.associate { (nfc(it.key) as String) to nfc(it.value) }
            else -> v
        }

        private val R: Map<String, Any?> by lazy { nfc(Spec.loadJson("schedule.json")).asMap()!! }
        fun rules(): Map<String, Any?> = R

        private val ATOMS: List<Atom> by lazy {
            val names = listOf("numbers" to "num", "units" to "unit", "days" to "day", "parts" to "part")
                .associate { (t, n) -> n to R.map(t).keys.sortedWith(compareByDescending<String> { it.length }.thenBy { it }).joinToString("|") }
            R.list("atoms").map { a0 ->
                val a = a0.asMap()!!
                var re = a.str("re")
                for ((n, keys) in names) re = re.replace("({$n})", "($keys)").replace("{$n}", "(?:$keys)")
                Atom(a, Rx.u("(?:$re)(?=[\\s,]|$)", ignoreCase = true))
            }
        }

        private val cache = HashMap<String, Regex>()
        private fun rx(p: String): Regex = synchronized(cache) { cache.getOrPut(p) { Rx.u(p, ignoreCase = true) } }
        private fun one(key: String, s: String): MatchResult? = rx(R.str(key)).find(s)
        private fun any(key: String, s: String): MatchResult? = R.strings(key).firstNotNullOfOrNull { rx(it).find(s) }

        fun iso(t: LocalDateTime): String {
            val s = t.truncatedTo(ChronoUnit.SECONDS).toString()
            return if (s.length == 16) "$s:00" else s
        }

        private fun time(v: Any?): LocalDateTime? = (v as? String)?.let(LocalDateTime::parse)

        // -------------------------------------------------------------- understanding the sentence

        private fun atom(s: String, at: Int): Piece? {
            var best: Piece? = null
            for (a in ATOMS) {
                val m = a.re.toPattern().matcher(s).apply { region(at, s.length); useTransparentBounds(true) }
                if (!m.lookingAt() || m.end() <= at) continue
                if (best == null || m.end() > best.m.range.last + 1) best = Piece(a, a.re.find(s, at)!!)
            }
            return best
        }

        private val GAP = Regex("[\\s,]*(?:and (?=at )|on (?=[\\p{L}\\p{N}]))?")
        private val PLAIN_GAP = Regex("[\\s,]*")

        private fun run(s: String, from: Int): Pair<List<Piece>, Int> {
            val out = mutableListOf<Piece>()
            var at = from
            var end = from
            while (true) {
                val got = atom(s, at) ?: break
                out += got
                end = got.m.range.last + 1
                at = GAP.find(s, end)!!.let { if (it.range.first == end) it.range.last + 1 else end }
                if (at >= s.length || at == end) break
                if (atom(s, at) == null) at = PLAIN_GAP.find(s, end)!!.range.last + 1  // "on" may belong to the day that follows
            }
            return out to end
        }

        private fun String.bare() = trim(' ', ',')

        private fun front(s: String): Pair<List<Piece>, String> = run(s, 0).let { (a, end) -> a to s.substring(end).bare() }

        /** The time at the end of the sentence: the earliest place from which only time follows. */
        private fun back(s: String): Pair<List<Piece>, String> {
            for (i in s.indices) {
                if (s[i].isWhitespace() || (i > 0 && !s[i - 1].isWhitespace() && s[i - 1] != ',')) continue
                val (a, end) = run(s, i)
                if (a.isNotEmpty() && s.substring(end).bare().isEmpty()) return a to s.substring(0, i).bare()
            }
            return emptyList<Piece>() to s
        }

        private fun number(t: String): Int = t.toIntOrNull() ?: R.map("numbers").num(t.lowercase())!!.toInt()

        /** When "morning" and the others are for you (Settings, Behaviour), by their English names. */
        @Volatile private var times: Map<String, String> = emptyMap()
        private val PART_OF = mapOf("09:00" to "morning", "14:00" to "afternoon", "18:00" to "evening", "21:00" to "night")
        fun useTimes(t: Map<String, String>) { times = t }

        private class At(val hour: Int, val minute: Int, val sure: Boolean, val nextDay: Boolean = false)

        private fun clockTime(hour: Int, minute: Int, half0: String, part: String): At? {
            if (hour > 23 || minute > 59) return null
            val half = half0.lowercase().replace(".", "")
            if (hour > 12 || hour == 0) return At(hour, minute, true)
            if (half == "am" || half == "pm") return At(hour % 12 + if (half == "pm") 12 else 0, minute, true)
            return when (R.map("parts").str(part)) {
                "09:00" -> At(hour % 12, minute, true)
                "14:00", "18:00" -> At(hour % 12 + 12, minute, true)
                "21:00" -> if (hour == 12 || hour < 5) At(hour % 12, minute, true, true) else At(hour + 12, minute, true)
                else -> At(hour, minute, false)
            }
        }

        private fun hhmm(s: String): Pair<Int, Int> = s.split(":").let { it[0].toInt() to it[1].toInt() }

        /** What the pieces mean together: a time (Map), what is wrong with it (Wrong), or null: no time to schedule by. */
        private fun whenOf(atoms: List<Piece>, now: LocalDateTime, asked: Boolean = false): Any? {
            val units = R.map("units")
            val dayNames = R.map("days")
            var every: Int? = null
            var days: List<Int>? = null
            var offset: Int? = null
            var weekday: Int? = null
            var delta: Int? = null
            var clock: Pair<Int, Int>? = null
            var part = ""
            var half = ""
            var vague = false
            var strong = asked
            for (p in atoms) {
                val kind = p.atom.kind
                val said = p.m.value.lowercase()
                if (kind in RECURRING && (every != null || days != null)) return null
                when (kind) {
                    "every" -> {
                        val n = p.g(1)?.let(::number) ?: 1
                        val unit = units.num(p.g(2)!!.lowercase())!!.toInt()
                        if (n < 1) return null
                        when (n * unit) {
                            1440 -> days = (0..6).toList()
                            10080 -> days = listOf(now.dayOfWeek.value - 1)
                            else -> every = n * unit
                        }
                        strong = true
                    }
                    "every_part" -> { days = (0..6).toList(); part = p.g(1)!!.lowercase(); strong = true }
                    "daily" -> { days = (0..6).toList(); vague = true }
                    "weekdays" -> { days = (0..4).toList(); strong = true }
                    "weekends" -> { days = listOf(5, 6); strong = true }
                    "every_day_of_week" -> {
                        days = Regex("[^\\s,&]+").findAll(said).mapNotNull { w ->
                            (dayNames.num(w.value) ?: dayNames.num(w.value.removeSuffix("s")))?.toInt()
                        }.toSortedSet().toList()
                        strong = true
                    }
                    "date" -> {
                        offset = p.atom.spec.num("days")!!.toInt()
                        p.atom.spec.str("part").takeIf { it.isNotEmpty() }?.let { part = it }
                        if (offset != 0) strong = true else vague = true
                    }
                    "day_of_week", "bare_day" -> {
                        weekday = dayNames.num(p.g(1)!!.lowercase())!!.toInt()
                        if (kind == "bare_day") vague = true
                        else if (listOf("next ", "this ", "coming ").none(said::startsWith)) strong = true
                    }
                    "part" -> { part = p.g(1)!!.lowercase(); vague = true }
                    "clock" -> {
                        val h = p.g(1)!!
                        clock = h.toInt() to (p.g(2)?.toInt() ?: 0)
                        half = p.g(3) ?: ""
                        strong = true
                        if (h.startsWith("0") && p.g(2) != null) half = if (clock.first != 0) "am" else ""  // "09:30" is written the 24-hour way
                    }
                    "clock_word" -> { clock = number(p.g(1)!!) to 0; half = p.g(3) ?: ""; strong = true }
                    "fixed" -> { clock = hhmm(p.atom.spec.str("time")); half = if (clock.first != 0) "pm" else "am"; strong = true }
                    "in" -> { delta = number(p.g(1)!!) * units.num(p.g(2)!!.lowercase())!!.toInt(); strong = true }
                    "in_minutes" -> { delta = p.atom.spec.num("minutes")!!.toInt(); strong = true }
                }
            }
            if (!strong || (vague && clock == null && part.isEmpty() && every == null && offset == null)) return null
            if (vague && clock == null && days != null && part.isEmpty()) return null     // "daily mix": not a time by itself
            if (delta != null) {
                if (every != null || days != null || clock != null || offset != null || weekday != null || delta < 1) return null
                return mapOf("type" to "once", "at" to iso(now.plusMinutes(delta.toLong())))
            }
            if (every != null && every < 1440) return if (clock != null || part.isNotEmpty() || offset != null || weekday != null) null
                else mapOf("type" to "every", "minutes" to every.toLong(), "from" to iso(now))
            if (weekday != null && days != null) return null

            val got = if (clock == null) hhmm(times[PART_OF[R.map("parts").str(part)]] ?: R.map("parts").str(part, R.str("default_time"))).let { At(it.first, it.second, true) }
                else clockTime(clock.first, clock.second,
                    if (half in setOf("baje", "बजे") || half.lowercase().startsWith("o")) "" else half, part) ?: return null
            val usual = if (got.sure) got.hour else if (got.hour == 12) 12 else if (got.hour < 7) got.hour + 12 else got.hour
            if (days != null) return mapOf("type" to "weekly", "days" to days.map { it.toLong() }, "time" to "%02d:%02d".format(java.util.Locale.ROOT, usual, got.minute))
            val today: LocalDate = now.toLocalDate()
            fun at(d: Int, h: Int) = today.plusDays(d.toLong()).atTime(h, got.minute)
            if (every != null) {
                val first = at(0, usual)
                return mapOf("type" to "every", "minutes" to every.toLong(), "from" to iso(if (first.isAfter(now)) first else first.plusDays(1)))
            }
            fun once(t: LocalDateTime) = mapOf("type" to "once", "at" to iso(t))
            if (weekday != null) return at(Math.floorMod(weekday - (now.dayOfWeek.value - 1), 7), usual).let { once(if (it.isAfter(now)) it else it.plusDays(7)) }
            if (offset != null && offset != 0) return once(at(offset + if (got.nextDay) 1 else 0, usual))
            // Today, or no day at all: the next time the clock shows it.
            for (d in 0..1) for (h in if (got.sure) listOf(got.hour) else listOf(got.hour % 12, got.hour % 12 + 12)) {
                val t = at(d, h)
                if (t.isAfter(now) && !(offset == 0 && d == 1 && !got.nextDay)) return once(t)
            }
            return Wrong("That time has already passed today. Say it with the day, like “tomorrow at 9 …”.")
        }

        private fun strip(t: String): String {
            var text = t.bare()
            while (true) {
                val m = one("connectors", text) ?: return text
                text = text.substring(m.range.last + 1).bare()
            }
        }

        /** A schedule command in your words, or null if this is something to do now. */
        fun parse(sentence: String, now: LocalDateTime): Command? {
            var s = Normalizer.normalize(sentence, Normalizer.Form.NFC).trim().split(WS).joinToString(" ").trimEnd(' ', '.', '!', '।', '?')
            s = s.substring(one("address", s)!!.range.last + 1).bare()
            if (s.isEmpty()) return null
            for (intent in listOf("list", "cancel_all", "cancel_last", "pause", "resume")) if (any(intent, s) != null) return Command(intent)
            any("cancel", s)?.let { return Command("cancel", text = it.groupValues[1].trim(' ', ',', '"', '“', '”')) }
            any("file", s)?.let { m ->
                val text = strip(m.groupValues[2])
                if (text.isNotEmpty()) return Command("add", text = text, whenAt = mapOf("type" to "file", "folder" to m.groupValues[1].trim(' ', ',', '"', '“', '”')))
            }
            any("start", s)?.let { m ->
                val text = strip(m.groupValues[1])
                if (text.isNotEmpty()) return Command("add", text = text, whenAt = mapOf("type" to "start"))
            }
            event(s)?.let { return it }
            any("remind", s)?.let { return reminder(it.groupValues.drop(1).filter(String::isNotEmpty).joinToString(" ").trim(), now) }

            var (atoms, text) = front(s)
            if (one("belongs", text) != null) return null                       // "kal ka match": part of a name
            text = strip(text)
            if (atoms.isNotEmpty() && atoms.none { it.atom.kind in RECURRING } && one("question", text) != null) return null
            if (atoms.isEmpty() || text.isEmpty()) {
                val b = back(s)
                atoms = b.first; text = b.second
                if (atoms.none { it.atom.kind in RECURRING } || one("question", text) != null) return null
            }
            if (Memory.words(text).isEmpty() || one("statement", text) != null || one("own_time", text) != null) return null
            val w = whenOf(atoms, now) ?: return null
            if (w is Wrong) return Command("unclear", text = w.why)
            val at = w.asMap()!!
            val least = R.num("min_task_minutes")!!.toInt()
            if (at.str("type") == "every" && at.num("minutes")!! < least) return Command("unclear", text = "I can repeat a task every $least minutes at most.")
            return Command("add", text = text, whenAt = at)
        }

        private class Event(val re: Regex, val take: List<String>, val phrase: Map<String, Any?>, val remind: Boolean)
        private val events: List<Event> by lazy {
            val e = R.map("events")
            e.list("shapes").flatMap { s0 ->
                val s = s0.asMap()!!
                e.list("phrases").map { p0 ->
                    val p = p0.asMap()!!
                    Event(Rx.u(s.str("re").replace("{if}", e.str("if")).replace("{phrase}", p.str("re"))
                        .replace("{name}", e.str(if (s.bool("word")) "word" else "name")), ignoreCase = true),
                        s.strings("take").flatMap { if (it == "phrase") p.strings("take") else listOf(it) }, p, s.bool("remind"))
                }
            }
        }

        /** "When I get home, …", "whenever a notification from … comes, …". */
        private fun event(s: String): Command? {
            val e = R.map("events")
            if (rx(e.str("gate")).find(s) == null) return null
            for (v in events) {
                val m = v.re.find(s) ?: continue
                val got = v.take.mapIndexed { i, k -> k to m.groupValues[i + 1].trim(' ', ',', '"', '“', '”') }.toMap()
                var text = strip(got.getValue("text"))
                var kind = if (v.remind) "remind" else "task"
                if (!v.remind) any("remind", text)?.let { r ->
                    text = strip(r.groupValues.drop(1).filter(String::isNotEmpty).joinToString(" ")); kind = "remind"
                }
                val name = got.getValue("name")
                if (Memory.words(text).isEmpty() || name.isEmpty()) continue
                val each = rx(e.str("each")).find(got.getValue("each")) != null
                if (v.phrase.str("type") == "notice")
                    return Command("add", kind, text, mapOf("type" to "notice", "app" to name, "words" to got["words"].orEmpty(), "each" to each))
                return Command("add", kind, text, mapOf("type" to "place", "place" to placeName(name), "on" to v.phrase.str("on"), "each" to each))
            }
            return null
        }

        /** "the office" and "work" are one place. */
        fun placeName(said: String): String = said.trim().let { n ->
            val low = n.lowercase().removePrefix("the ").removePrefix("my ")
            R.map("events").map("places").entries.firstOrNull { (k, v) -> low == k || n.lowercase() in v.asList().orEmpty() || low in v.asList().orEmpty() }?.key ?: n
        }

        private fun reminder(rest: String, now: LocalDateTime): Command? {
            if (one("not_a_reminder", rest) != null) return null
            val (first, middle) = front(strip(rest))
            var (last, text) = if (middle.isEmpty()) emptyList<Piece>() to "" else back(strip(middle))
            var w = if (first.isEmpty() && last.isEmpty()) null else whenOf(first + last, now, asked = true)
            if (w == null && first.isNotEmpty() && last.isNotEmpty()) {         // "at 5 …" and something that only looks like a time
                w = whenOf(first, now, asked = true); text = strip(middle)
            }
            text = strip(text)
            return when {
                w is Wrong -> Command("unclear", "remind", w.why)
                w == null -> Command("unclear", "remind", ASK_WHEN)
                Memory.words(text).isEmpty() -> Command("unclear", "remind", "What should I remind you of?")
                else -> Command("add", "remind", text, w.asMap()!!)
            }
        }

        // -------------------------------------------------------------- when it runs

        /** The first time after [after], or null (over). */
        fun nextRun(w: Map<String, Any?>, after: LocalDateTime): LocalDateTime? = when (w.str("type")) {
            "once" -> LocalDateTime.parse(w.str("at")).takeIf { it.isAfter(after) }
            "every" -> {
                val start = LocalDateTime.parse(w.str("from"))
                val step = maxOf(1, w.num("minutes")!!.toLong()) * 60
                if (start.isAfter(after)) start else start.plusSeconds(step * (Duration.between(start, after).seconds / step + 1))
            }
            "weekly" -> {
                val (h, m) = hhmm(w.str("time"))
                val days = w.list("days").map { (it as Number).toInt() }
                (0..7).map { after.toLocalDate().plusDays(it.toLong()).atTime(h, m) }.firstOrNull { it.isAfter(after) && it.dayOfWeek.value - 1 in days }
            }
            else -> null
        }

        /** The most recent run that fell due, when several were missed since [first]. */
        fun latest(w: Map<String, Any?>, first: LocalDateTime, now: LocalDateTime): LocalDateTime {
            if (w.str("type") == "every") {
                val step = maxOf(1, w.num("minutes")!!.toLong()) * 60
                return first.plusSeconds(step * (Duration.between(first, now).seconds / step))
            }
            var t = first
            while (true) t = nextRun(w, t)?.takeIf { !it.isAfter(now) } ?: return t
        }

        private fun clockText(h: Int, m: Int) = "${if (h % 12 == 0) 12 else h % 12}:${m.toString().padStart(2, '0')} ${if (h < 12) "am" else "pm"}"

        private fun dayText(t: LocalDateTime, now: LocalDateTime): String = when (ChronoUnit.DAYS.between(now.toLocalDate(), t.toLocalDate())) {
            0L -> "today"
            1L -> "tomorrow"
            in 2L..6L -> DAYS[t.dayOfWeek.value - 1]
            else -> "${t.dayOfMonth} ${MONTHS[t.monthValue - 1]}"
        }

        /** The time in words, as Jester understood it. */
        fun describe(w: Map<String, Any?>, now: LocalDateTime): String = when (w.str("type")) {
            "once" -> LocalDateTime.parse(w.str("at")).let { "${dayText(it, now)} at ${clockText(it.hour, it.minute)}" }
            "every" -> {
                val n = w.num("minutes")!!.toInt()
                val (num, unit) = if (n % 1440 == 0) n / 1440 to "day" else if (n % 60 == 0) n / 60 to "hour" else n to "minute"
                val from = LocalDateTime.parse(w.str("from"))
                (if (num == 1) "every $unit" else "every $num ${unit}s") + if (unit == "day") " at ${clockText(from.hour, from.minute)}" else ""
            }
            "weekly" -> {
                val days = w.list("days").map { (it as Number).toInt() }
                val names = days.map { DAYS[it] }
                val (h, m) = hhmm(w.str("time"))
                when (days) {
                    (0..6).toList() -> "every day"
                    (0..4).toList() -> "every weekday"
                    listOf(5, 6) -> "every weekend day"
                    else -> "every " + if (names.size == 1) names[0] else names.dropLast(1).joinToString(", ") + " and " + names.last()
                } + " at ${clockText(h, m)}"
            }
            "file" -> "when a new file appears in ${w.str("folder").substringAfterLast('/')}"
            "notice" -> "${if (w.bool("each")) "every time" else "the next time"} ${w.str("app")} shows a notification" +
                if (w.str("words").isEmpty()) "" else " with “${w.str("words")}”"
            "place" -> (if (w.bool("each")) "every time" else "the next time") + " you " +
                (if (w.str("on") == "leave") "leave" else if (w.str("place") == "home") "get" else "arrive at") + " " + w.str("place")
            else -> "when Jester starts"
        }
    }
}
