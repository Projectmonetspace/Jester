package dev.jester.agent

/** Token and cost accounting per task. */
class UsageTracker {
    var tokensIn = 0L; private set
    var tokensOut = 0L; private set
    var costUsd = 0.0; private set
    var unknownCostCalls = 0; private set
    /** The part of [costUsd] that is a worst-case estimate (calls with no known price). */
    var estimatedUsd = 0.0; private set
    var calls = 0; private set
    val byModel = LinkedHashMap<String, MutableMap<String, Double>>()
    /** What really ran, per job and model, from the replies. */
    val ran = LinkedHashMap<String, Ran>()
    /** Jobs no model answered: {role: {model: why}}. */
    val failed = LinkedHashMap<String, Map<String, String>>()

    /** Record one call, from any thread: what you say meanwhile is decided beside the task. Returns its cost, or null when neither the provider nor the catalogue knows it. */
    @Synchronized fun add(resp: ModelResponse, priceIn: Double?, priceOut: Double?, role: String = "", asked: String = "",
            skipped: Map<String, String> = emptyMap()): Double? {
        val u = resp.usage
        var cost = u.costUsd
        if (cost == null && priceIn != null && priceOut != null) cost = ((u.tokensIn - 0.9 * u.cacheRead + 0.25 * u.cacheWrite) * priceIn + u.tokensOut * priceOut) / 1_000_000
        calls++
        tokensIn += u.tokensIn
        tokensOut += u.tokensOut
        if (cost == null) unknownCostCalls++ else costUsd += cost
        val m = byModel.getOrPut("${resp.provider}:${resp.model}") {
            mutableMapOf("calls" to 0.0, "tokens_in" to 0.0, "tokens_out" to 0.0, "cost_usd" to 0.0)
        }
        m["calls"] = m.getValue("calls") + 1
        m["tokens_in"] = m.getValue("tokens_in") + u.tokensIn
        m["tokens_out"] = m.getValue("tokens_out") + u.tokensOut
        m["cost_usd"] = m.getValue("cost_usd") + (cost ?: 0.0)
        if (role.isNotEmpty()) ran.getOrPut("$role ${resp.provider}:${resp.model}") {
            Ran(role, resp.provider, resp.model, asked.ifEmpty { resp.model }) }.let { r ->
            r.calls++; r.tokensIn += u.tokensIn; r.tokensOut += u.tokensOut; r.thinking += u.reasoning
            r.costUsd += cost ?: 0.0; r.unknownCost = r.unknownCost || cost == null; r.insteadOf += skipped
        }
        return cost
    }

    /** Nobody could say what a call cost: count the worst case, so an unknown price never slips past a limit. */
    @Synchronized fun addEstimate(usd: Double) { costUsd += usd; estimatedUsd += usd }

    val tokens: Long get() = tokensIn + tokensOut

    fun summary(): String {
        var cost = "$" + "%.4f".format(java.util.Locale.ROOT, costUsd)
        if (unknownCostCalls > 0) cost += if (estimatedUsd > 0)
            " (incl. $" + "%.4f".format(java.util.Locale.ROOT, estimatedUsd) + " estimated for $unknownCostCalls call(s) with unknown price)"
            else " (+$unknownCostCalls call(s) with unknown price)"
        return "$calls model call(s), $tokensIn in / $tokensOut out tokens, $cost"
    }
}
