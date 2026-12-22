package dev.jester.agent

import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.time.LocalDate
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Limits are checked before a call is sent and hold across days (port of core/tests/test_budget.py). */
class BudgetTest {
    @TempDir lateinit var tmp: File

    /** A paid model whose provider never reports the cost. */
    private class Priced(id: String, script: List<Any>) {
        val fake = FakeProvider(id, script, usage = TokenUsage(1000, 100, null))
        val calls get() = fake.requests.size
    }

    private fun router(limits: Map<String, Any?>, providers: List<Priced>, chain: List<String>): Router {
        val ids = providers.map { it.fake.id }
        val cfg = AgentConfig.load(mapOf("limits" to limits, "roles" to mapOf("planner" to chain),
            "providers" to ids.filter { it != "fake" }.associateWith { mapOf("base_url" to "http://localhost") }))
        return Router(cfg, providers = providers.associate { it.fake.id to it.fake },
            budget = Budget(cfg.limits, Ledger(File(tmp, "spend.json"))))
    }

    private fun say(n: Int) = listOf(Message("user", "x".repeat(n)))

    @Test fun ledgerKeepsDaysApartAndSurvivesABrokenFile() {
        var day = LocalDate.of(2026, 12, 20)
        val f = File(tmp, "spend.json")
        val lg = Ledger(f) { day }
        lg.add(0.25); lg.add(0.5)
        assertEquals(0.75, lg.spentToday(), 1e-9)
        day = day.plusDays(1)
        assertEquals(0.0, lg.spentToday())
        lg.add(0.1)
        assertEquals(0.1, Ledger(f) { day }.spentToday(), 1e-9)
        day = day.plusDays(40); lg.add(0.1)
        assertEquals(1, Json.parse(f.readText()).asMap()!!.size) // old days are dropped
        f.writeText("not json")
        assertEquals(0.0, lg.spentToday())
    }

    @Test fun dailyCapHoldsAcrossTasksAndRestarts() {
        val f = File(tmp, "s.json")
        val limits = mapOf("max_cost_usd" to 0.05, "max_daily_usd" to 1.0)
        val b = Budget(limits, Ledger(f))
        b.check(0.01, 0.03)
        assertTrue("task" in assertThrows<BudgetExceeded> { b.check(0.03, 0.03) }.message!!)
        b.record(0.99)
        assertTrue("today" in assertThrows<BudgetExceeded> { Budget(limits, Ledger(f)).check(0.02, 0.0) }.message!!)
        b.check(0.0, 0.0) // free calls always pass
    }

    @Test fun unknownPriceCountsAsTheWorstCaseAndStopsTheNextCall() {
        val p = Priced("paid", List(5) { "ok" })
        val tight = router(mapOf("max_cost_usd" to 0.01), listOf(p), listOf("paid:mystery"))
        assertThrows<BudgetExceeded> { tight.complete("planner", say(3500)) } // ~1000 tokens + 600 out: $0.014
        assertEquals(0, p.calls)                                              // refused before anything was sent
        val r = router(mapOf("max_cost_usd" to 0.05), listOf(p), listOf("paid:mystery"))
        r.complete("planner", say(3500))
        assertEquals(0.014, r.usage.costUsd, 0.0002); assertTrue("estimated" in r.usage.summary())
        assertEquals(r.usage.costUsd, r.budget.ledger.spentToday(), 1e-6)
        r.complete("planner", say(3500)); r.complete("planner", say(3500))
        assertThrows<BudgetExceeded> { r.complete("planner", say(3500)) }     // a fourth could pass $0.05
        assertEquals(3, p.calls)
    }

    @Test fun aLimitIsNotAReasonToTryTheNextModel() {
        val a = Priced("pa", listOf("a")); val b = Priced("pb", listOf("b"))
        val r = router(mapOf("max_cost_usd" to 0.001), listOf(a, b), listOf("pa:m1", "pb:m2"))
        assertThrows<BudgetExceeded> { r.stream("planner", say(7000)) }
        assertEquals(0, a.calls + b.calls)
    }

    @Test fun freeModelsAreNeverBlocked() {
        val p = Priced("fake", listOf("ok"))
        router(mapOf("max_cost_usd" to 0.0001, "max_daily_usd" to 0.0001), listOf(p), listOf("fake:m")).complete("planner", say(100000))
        assertEquals(1, p.calls)
    }

    @Test fun aTaskStopsAtTheLimitWithAPlainReason() {
        val p = Priced("paid", listOf("""{"action":"done","summary":"x","success":true}"""))
        val r = router(mapOf("max_cost_usd" to 0.0001), listOf(p), listOf("paid:mystery"))
        val res = Agent(r.cfg, SimDevice(), router = r, settleS = 0.0).run("check my inbox")
        assertEquals("limit", res.status); assertTrue(res.summary.startsWith("Stopped at the spending limit"), res.summary)
        assertEquals(0, p.calls)
    }
}
