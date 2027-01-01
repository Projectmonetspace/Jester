package dev.jester.agent

import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.time.LocalDate
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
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
        for (bad in listOf("not json", "{}", """{"2026-12-20":-1}""")) {
            f.writeText(bad)
            val b = Budget(ledger = lg)
            assertFailsWith<BudgetExceeded> { b.reserve(0.1, 0.0) }
            b.reserve(0.0, 0.0).settle(0.0)
            assertEquals(bad, f.readText())
        }
    }

    @Test fun dailyCapHoldsAcrossTasksAndRestarts() {
        val f = File(tmp, "s.json")
        val limits = mapOf("max_cost_usd" to 0.05, "max_daily_usd" to 1.0)
        val b = Budget(limits, Ledger(f))
        b.check(0.01, 0.03)
        assertTrue("task" in assertThrows<BudgetExceeded> { b.check(0.03, 0.03) }.message!!)
        b.ledger.add(0.99)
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

    @Test fun twoRequestsAtOnceCannotPassTheCapTogether() {
        val led = Ledger(File(tmp, "at-once.json"))
        val got = java.util.Collections.synchronizedList(mutableListOf<Hold>())
        val go = java.util.concurrent.CountDownLatch(1)
        val ts = List(12) { kotlin.concurrent.thread {
            val b = Budget(mapOf("max_cost_usd" to 5.0, "max_daily_usd" to 1.0), led)
            go.await()
            try { got += b.reserve(0.3, 0.0) } catch (e: BudgetExceeded) { }
        } }
        go.countDown(); ts.forEach { it.join() }
        assertEquals(3, got.size); assertEquals(0.9, led.spentToday(), 1e-6)
        got.forEach { it.settle(0.01) }; got.forEach { it.settle(9.0) }          // only the first word counts
        assertEquals(0.03, led.spentToday(), 1e-6)
        val b = Budget(mapOf("max_cost_usd" to 0.10), Ledger(File(tmp, "task.json")))
        val h = b.reserve(0.06, 0.0)
        assertFailsWith<BudgetExceeded> { b.reserve(0.06, 0.0) }
        h.settle(0.01); b.reserve(0.06, 0.01).settle(0.0)
    }

    /** What you say during a task is decided by a router of its own. It is the same request: one limit, one count (H1 of the 0.12.1 audit). */
    @Test fun twoRoutersOfOneRequestShareItsLimitAndItsCount() {
        val p = Priced("paid", List(9) { "ok" })
        val task = router(mapOf("max_cost_usd" to 0.05), listOf(p), listOf("paid:mystery"))
        val beside = Router(task.cfg, task.usage, providers = mapOf("paid" to p.fake), budget = task.budget)
        task.complete("planner", say(3500)); beside.complete("planner", say(3500)); task.complete("planner", say(3500))      // $0.014 each
        assertThrows<BudgetExceeded> { beside.complete("planner", say(3500)) }
        assertThrows<BudgetExceeded> { task.complete("planner", say(3500)) }
        assertEquals(3, p.calls); assertEquals(3, task.usage.calls)
        assertEquals(task.usage.costUsd, task.budget.ledger.spentToday(), 1e-6)
    }

    /** One paid provider ($5 in, $15 out per million tokens, the price for a model nobody knows). */
    private fun paid(name: String, answer: () -> ModelResponse): Router {
        val p = object : Provider("paid") {
            override fun doComplete(req: ModelRequest) = answer()
        }
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("paid:mystery")), "limits" to mapOf("max_cost_usd" to 5.0, "max_daily_usd" to 5.0),
            "providers" to mapOf("paid" to mapOf("kind" to "fake"))))
        return Router(cfg, providers = mapOf("paid" to p), budget = Budget(cfg.limits, Ledger(File(tmp, "$name.json"))))
    }

    @Test fun aFailedCallCountsOnlyIfItMayBeBilled() {
        fun lost(cause: Throwable) = ProviderError("paid: failed", "paid").also { it.initCause(cause) }
        for ((name, e, counted) in listOf(Triple("host", lost(java.net.UnknownHostException()), false), Triple("busy", RateLimited("busy"), false),
            Triple("key", AuthError("bad"), false), Triple("500", ProviderError("down", status = 500), false),
            Triple("late", lost(java.net.SocketTimeoutException("timeout")), true), Triple("garbage", ProviderError("unexpected response shape"), true))) {
            val r = paid(name) { throw e }
            assertFailsWith<AllProvidersFailed> { r.complete("planner", listOf(Message("user", "hello"))) }
            assertEquals(counted, r.budget.ledger.spentToday() > 0, name)
            assertEquals(r.usage.costUsd, r.budget.ledger.spentToday(), 1e-6)
        }
    }

    @Test fun stopDuringACallStillCountsItAndNoTokenCountIsNotFree() {
        val go = java.util.concurrent.CountDownLatch(1)
        val r = paid("stop") { go.await(); ModelResponse("late", "paid", "mystery", TokenUsage(1000, 100, costUsd = 0.002)) }
        assertFailsWith<Cancelled> { r.complete("planner", listOf(Message("user", "hello")), cancel = { true }) }
        assertTrue(r.budget.ledger.spentToday() > 0.002)                         // set aside while nobody knows
        go.countDown()
        repeat(100) { if (r.usage.calls == 0) Thread.sleep(20) }
        Thread.sleep(50)
        assertEquals(0.002, r.budget.ledger.spentToday(), 1e-9)
        val silent = paid("silent") { ModelResponse("hi", "paid", "mystery") }
        silent.complete("planner", listOf(Message("user", "hello")))
        assertTrue(silent.usage.costUsd > 0 && silent.usage.unknownCostCalls == 1)
    }

    @Test fun cachedPromptsHaveTheirOwnPrice() {
        val u = UsageTracker()
        assertEquals(0.3, u.add(ModelResponse("", "a", "m", TokenUsage(1_000_000, 0, cacheRead = 1_000_000)), 3.0, 15.0)!!, 1e-9)
        assertEquals(3.75, u.add(ModelResponse("", "a", "m", TokenUsage(1_000_000, 0, cacheWrite = 1_000_000)), 3.0, 15.0)!!, 1e-9)
    }
}
