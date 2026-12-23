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

/** What was spent per day, on disk. Thread-safe; tolerant of a missing or broken file. A null file: memory only. */
class Ledger(private val file: File? = null, private val today: () -> LocalDate = LocalDate::now) {
    private var mem: Map<String, Double> = emptyMap()

    private fun read(): Map<String, Double> {
        if (file == null) return mem
        return try {
            Json.parse(file.readText()).asMap()!!.mapValues { (it.value as Number).toDouble() }
        } catch (e: Exception) { emptyMap() }
    }

    @Synchronized fun spentToday(): Double = read()[today().toString()] ?: 0.0

    @Synchronized fun add(usd: Double) {
        if (usd <= 0) return
        val day = today()
        val data = read().toSortedMap()
        data[day.toString()] = pyRound((data[day.toString()] ?: 0.0) + usd, 8)
        val oldest = day.minusDays(KEEP_DAYS).toString()
        mem = data.filterKeys { it >= oldest }
        if (file != null) writeAtomically(file, Json.write(mem))
    }

    private companion object { const val KEEP_DAYS = 31L }
}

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
            if (today + estimate > dailyCap)
                throw BudgetExceeded("stopped before $what: up to ${usd(estimate, 4)} more would pass today's " +
                    "${usd(dailyCap, 2)} limit (spent ${usd(today, 4)} today)")
        }
    }

    fun record(usd: Double) = ledger.add(usd)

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
    if (!tmp.renameTo(file)) { file.delete(); tmp.renameTo(file) } else true
} catch (e: Exception) { false }
