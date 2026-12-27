package dev.jester.agent

import java.io.File
import java.time.LocalDate

/*
 * Spending limits checked before a request is sent, not after. Port of jester_core/budget.py, same rules:
 * every paid call asks [Budget.check] first with a worst-case estimate (prompt size plus the full reply at the
 * model's price). A model nobody has a price for is charged at limits.unknown_price_per_m, deliberately high.
 *  - the task cap (limits.max_cost_usd): what one task may spend;
 *  - the daily cap (limits.max_daily_usd, 0 = none): everything Jester spends in a day, kept in spend.json.
 */

/** A call was not sent because it could pass a spending limit. Never a reason to try the next model. */
class BudgetExceeded(message: String) : AllProvidersFailed(message)

/** What was spent per day, on disk. Only a new file starts at zero. A null file: memory only. */
class Ledger(private val file: File? = null, private val today: () -> LocalDate = LocalDate::now) {
    private var mem: Map<String, Double> = emptyMap()
    private var unsaved = false                  // full storage doesn't make it free

    private fun read(): Map<String, Double> {
        if (file == null || unsaved) return mem
        return try {
            if (!file.exists() && mem.isEmpty()) return emptyMap()
            val data = Json.parse(file.readText()).asMap()!!
            require(data.isNotEmpty())
            data.mapValues { (day, value) ->
                require(LocalDate.parse(day).toString() == day)
                (value as Number).toDouble().also { require(it.isFinite() && it >= 0) }
            }
        } catch (e: Exception) {
            throw BudgetExceeded("Cannot verify spend.json. Restore a valid spending log before using paid models. Free models still work.")
        }
    }

    @Synchronized fun spentToday(): Double = read()[today().toString()] ?: 0.0

    fun add(usd: Double) { if (usd > 0) take(usd, null) }

    /** Count [usd] for today unless that passes [cap]: looked at and written in one step. The day it was counted for, or null,
     *  and what was spent before. */
    @Synchronized fun take(usd: Double, cap: Double?): Pair<String?, Double> {
        val day = today().toString()
        val current = read()
        val before = current[day] ?: 0.0
        if (cap != null && before + usd > cap) return null to before
        write(day, usd, current, reserving = true)
        return day to before
    }

    /** The real cost is known: change what was counted for that day by this much. */
    @Synchronized fun correct(day: String, usd: Double) { if (usd != 0.0) write(day, usd) }

    private fun write(day: String, usd: Double, current: Map<String, Double> = read(), reserving: Boolean = false) {
        val data = current.toSortedMap()
        data[day] = maxOf(0.0, pyRound((data[day] ?: 0.0) + usd, 8))
        val oldest = today().minusDays(KEEP_DAYS).toString()
        val updated = data.filterKeys { it >= oldest }
        if (file != null) {
            val saved = writeAtomically(file, Json.write(updated))
            if (!saved && reserving) throw BudgetExceeded("Cannot save spending. Check storage before using paid models.")
            unsaved = !saved
        }
        mem = updated
    }

    private companion object { const val KEEP_DAYS = 31L }
}

/** Money set aside for one call. [settle] once with what it really cost (0 if it cost nothing). */
class Hold internal constructor(private var budget: Budget? = null, val usd: Double = 0.0, private val day: String = "") {
    @Synchronized fun settle(cost: Double) {
        val b = budget ?: return
        budget = null
        b.free(usd, cost, day)
    }
}

/** Could a failed call still cost money? Not when it was refused or never reached the provider; a reply that was lost on the
 *  way back, or that made no sense, may be on the bill. */
fun maybeBilled(e: Throwable): Boolean = e !is RateLimited && e !is AuthError && e !is BadRequest && e !is AllProvidersFailed &&
    (e as? ProviderError)?.status == null && generateSequence(e) { it.cause }.none {
        it is java.net.ConnectException || it is java.net.UnknownHostException || it is java.net.NoRouteToHostException ||
        (it is java.net.SocketTimeoutException && it.message.orEmpty().startsWith("failed to connect")) }

/** The task cap and the daily cap for one [Router]. */
class Budget(limits: Map<String, Any?> = emptyMap(), val ledger: Ledger = Ledger(), taskLimited: Boolean = true) {
    private val taskCap = if (taskLimited) JesterSettings.limit(limits, "max_cost_usd") else null      // null: no limit. 0: free models only
    private val dailyCap = JesterSettings.limit(limits, "max_daily_usd")
    private val unknown: Pair<Double, Double> = limits["unknown_price_per_m"].asList()?.mapNotNull { (it as? Number)?.toDouble() }
        ?.takeIf { it.size == 2 }?.let { it[0] to it[1] } ?: DEFAULT_UNKNOWN

    /** Throws [BudgetExceeded] if [estimate] more could pass a cap. Free calls (0) always pass. */
    fun check(estimate: Double, taskSpent: Double, what: String = "this call") {
        if (estimate <= 0) return
        if (taskCap == 0.0 || dailyCap == 0.0) throw BudgetExceeded("stopped before $what: your limit is \$0, so only free models may be used")
        if (taskCap != null && taskSpent + estimate > taskCap)
            throw BudgetExceeded("stopped before $what: up to ${usd(estimate, 4)} more would pass this task's " +
                "${usd(taskCap, 2)} limit (spent ${usd(taskSpent, 4)})")
        if (dailyCap != null) {
            val today = ledger.spentToday()
            if (today + estimate > dailyCap) tooMuchToday(estimate, today, what)
        }
    }

    private fun tooMuchToday(estimate: Double, today: Double, what: String): Nothing =
        throw BudgetExceeded("stopped before $what: up to ${usd(estimate, 4)} more would pass today's " +
            "${usd(dailyCap ?: 0.0, 2)} limit (spent ${usd(today, 4)} today)")

    private var held = 0.0                       // set aside for calls of this task that are still running

    /** [check] and set the money aside, in one step: two calls at once can't pass a cap together. */
    @Synchronized fun reserve(estimate: Double, taskSpent: Double, what: String = "this call"): Hold {
        if (estimate <= 0) return Hold()
        check(estimate, taskSpent + held, what)
        val (day, today) = ledger.take(estimate, dailyCap)
        if (day == null) tooMuchToday(estimate, today, what)
        held += estimate
        return Hold(this, estimate, day)
    }

    internal fun free(usd: Double, cost: Double, day: String) {
        synchronized(this) { held -= usd }
        try { ledger.correct(day, cost - usd) }
        catch (_: BudgetExceeded) { /* Keep the reservation. Never replay an already billed call. */ }
    }

    fun worstCase(tokensIn: Int, maxOut: Int, priceIn: Double?, priceOut: Double?): Double =
        (tokensIn * (priceIn ?: unknown.first) + maxOut * (priceOut ?: unknown.second)) / 1_000_000

    companion object {
        private const val CHARS_PER_TOKEN = 3.5  // a cautious average for English
        private const val IMAGE_TOKENS = 1600    // a ~1280 px screenshot on most vision models
        val DEFAULT_UNKNOWN = 5.0 to 15.0        // $ per 1M tokens in / out for a model whose price nobody knows

        fun estimateTokens(texts: List<String>, images: Int = 0): Int =
            (texts.sumOf { it.length } / CHARS_PER_TOKEN).toInt() + images * IMAGE_TOKENS

        private fun usd(v: Double, digits: Int) = "$" + "%.${digits}f".format(java.util.Locale.ROOT, v)
    }
}

/** A temporary file, then a rename: a crash mid-write leaves the previous contents. False if it couldn't be saved. */
internal fun writeAtomically(file: File, text: String): Boolean = try {
    file.parentFile?.mkdirs()
    val tmp = File(file.path + ".tmp")
    tmp.writeText(text)
    tmp.renameTo(file)
} catch (e: Exception) { false }
