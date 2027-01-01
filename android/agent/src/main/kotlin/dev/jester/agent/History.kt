package dev.jester.agent

import java.io.File
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * What you asked and what Jester answered, on this phone and, if you want, on the paired computer too. Off until you choose how
 * long to keep it. The same rules as jester_core/history.py, from spec/history.json, checked against spec/fixtures/history.json.
 *
 * An exchange has a random id and never changes, and a deletion always wins, so it doesn't matter who tells first or how often.
 * Deletions go to the computer even when sharing is off: they are ids and times, no words. No model ever gets any of this.
 *
 * What is older than you chose is never given out: not shown, found, exported or shared, whoever holds this object and however
 * long. [prune] takes it off the disk too; [due] says when that is next.
 *
 * [keepDays] 0 = keep nothing, and forget what there was.
 */
class History(private val file: File, val keepDays: Int, private val clock: () -> Double = { System.currentTimeMillis() / 1000.0 }) {
    data class Entry(val id: String, val at: Double, val you: String, val reply: String, val ok: Boolean = true, val where: String = "") {
        fun map(): Map<String, Any?> = mapOf("id" to id, "at" to at, "you" to you, "reply" to reply, "ok" to ok, "where" to where)
    }

    private var all: List<Entry> = emptyList()           // what is on the disk, whatever its age
    /** Oldest first, and only what you still want kept at this moment. */
    val entries: List<Entry> get() = clock().let { now -> all.filter { wanted(it, now) } }
    private var gone: Map<String, Double> = emptyMap()
    var cleared = 0.0; private set

    init { load() }

    private fun wanted(e: Entry, now: Double) = now - e.at < keepDays * DAY

    /** When the next one becomes too old (seconds). In the past: something on the disk already is. Null: there is nothing. */
    fun due(): Double? = all.minOfOrNull { it.at }?.plus(keepDays * DAY)

    private fun load() {
        val d = try { Json.parse(Vault.read(file)).asMap() } catch (e: Exception) { null } ?: emptyMap()
        all = d.list("entries").mapNotNull(::entry)
        gone = goneIn(d)
        cleared = d.num("cleared") ?: 0.0
    }

    private fun tidy(now: Double) {
        all = all.filter { it.id !in gone && it.at > cleared && wanted(it, now) }.sortedBy { it.at }.takeLast(rule("max_entries"))
        gone = gone.filterValues { now - it < rule("gone_days") * DAY }       // after it did its work, however old
    }

    private fun write(): Boolean {
        if (all.isEmpty() && gone.isEmpty() && cleared == 0.0 && !file.exists()) return true
        return Vault.write(file, Json.write(mapOf("entries" to all.map { it.map() }, "gone" to gone, "cleared" to cleared)))
    }

    /** Another part of Jester may have written meanwhile: read, change, write, one at a time. */
    private fun <T> change(now: Double, todo: () -> T): T = synchronized(LOCK) { load(); todo().also { tidy(now) } }

    // ------------------------------------------------------------------ changes

    fun add(you: String, reply: String, ok: Boolean = true, where: String = "", now: Double = clock(), id: String = newId()): Boolean {
        val e = entry(mapOf("id" to id, "at" to now, "you" to you, "reply" to reply, "ok" to ok, "where" to where))
        if (keepDays <= 0 || e == null) return false
        return synchronized(LOCK) { change(now) { all = all + e }; write() }
    }

    fun delete(ids: Set<String>, now: Double = clock()): Boolean = synchronized(LOCK) {
        change(now) { gone = gone + all.filter { it.id in ids }.associate { it.id to now } }
        write()
    }

    /** Everything up to now, here and, once it hears of it, on the computer. */
    fun clear(now: Double = clock()): Boolean = synchronized(LOCK) {
        change(now) { cleared = maxOf(cleared, now) }
        write()
    }

    /** What is too old goes now, also from the disk. */
    fun prune(now: Double = clock()) = synchronized(LOCK) {
        val before = change(now) { all.size }
        if (all.size != before) write()
        Unit
    }

    // ------------------------------------------------------------------ the computer

    /** What the computer is told: the newest that fit, and every deletion. */
    fun share(goneOnly: Boolean = false): Map<String, Any?> {
        var room = if (goneOnly) 0 else rule("max_share_bytes")
        val out = entries.reversed().map { it.map() }.takeWhile { room -= Json.write(it).toByteArray().size; room >= 0 }
        return mapOf("entries" to out, "gone" to gone, "cleared" to cleared)
    }

    /** Take over what the computer has. [goneOnly]: just its deletions. True if that changed anything here. */
    fun merge(other: Map<String, Any?>, now: Double = clock(), goneOnly: Boolean = false): Boolean = synchronized(LOCK) {
        var before: Any? = null
        change(now) {
            before = Triple(all.map { it.id }, gone, cleared)
            gone = goneIn(other).mapValues { minOf(it.value, now) } + gone                      // a clock that is ahead
            other.num("cleared")?.let { cleared = maxOf(cleared, minOf(it, now)) }
            val have = all.map { it.id }.toMutableSet()
            val theirs = if (goneOnly) emptyList() else other["entries"].asList().orEmpty().take(rule("max_entries"))
            all = all + theirs.mapNotNull(::entry).filter { have.add(it.id) }.map { it.copy(at = minOf(it.at, now)) }
        }
        val changed = before != Triple(all.map { it.id }, gone, cleared)
        if (changed) write()
        changed
    }

    // ------------------------------------------------------------------ for you

    /** Newest first, with all these words. */
    fun find(words: String = ""): List<Entry> {
        val want = words.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }
        return entries.reversed().filter { e -> "${e.you} ${e.reply}".lowercase().let { t -> want.all { it in t } } }
    }

    /** All of it as a text file, oldest first. */
    fun text(): String = "# What you asked Jester\n\n" + entries.joinToString("") { e ->
        val day = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.ROOT).format(Date((e.at * 1000).toLong()))
        "## $day${if (e.where.isEmpty()) "" else ", ${e.where}"}${if (e.ok) "" else ", didn't finish"}\n\nYou: ${e.you}\n\nJester: ${e.reply.ifEmpty { "(no words)" }}\n\n"
    }

    companion object {
        private const val DAY = 86400.0
        private val LOCK = Any()
        private val ID = Regex("[a-z0-9]{1,16}")
        private val R: Map<String, Any?> by lazy { Spec.loadJson("history.json") }
        private fun rule(name: String) = R.num(name)!!.toInt()

        private fun newId() = ByteArray(8).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }
        private fun words(x: Any?) = Redact.apply(x?.toString().orEmpty()).trim().split(Regex("\\s+")).joinToString(" ").take(rule("max_chars"))
        private fun goneIn(d: Map<String, Any?>): Map<String, Double> =
            d["gone"].asMap().orEmpty().entries.mapNotNull { (k, v) -> (v as? Number)?.toDouble()?.takeIf { ID.matches(k) }?.let { k to it } }.toMap()

        /** Checked, whoever it came from. */
        private fun entry(raw: Any?): Entry? {
            val m = raw.asMap() ?: return null
            val id = (m["id"] as? String)?.takeIf(ID::matches) ?: return null
            val at = (m["at"] as? Number)?.toDouble() ?: return null
            val you = words(m["you"]); val reply = words(m["reply"])
            if (you.isEmpty() || Memory.sensitive(you).isNotEmpty() || Memory.sensitive(reply).isNotEmpty()) return null
            return Entry(id, at, you, reply, m["ok"] != false, words(m["where"]).take(40))
        }
    }
}
