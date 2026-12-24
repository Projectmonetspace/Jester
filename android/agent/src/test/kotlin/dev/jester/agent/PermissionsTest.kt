package dev.jester.agent

import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Same cases as core/tests/test_permissions.py: task scope, never-categories, blocked apps. */
class PermissionsTest {
    private fun obs(app: String = "com.google.android.gm", title: String = "") = Observation("android", 1080, 2400, listOf(
        Element(1, "button", listOf(10.0, 10.0, 80.0, 30.0), name = "Send", clickable = true),
        Element(2, "button", listOf(100.0, 10.0, 80.0, 30.0), name = "Delete", clickable = true),
        Element(3, "button", listOf(200.0, 10.0, 80.0, 30.0), name = "Open", clickable = true),
        Element(4, "button", listOf(300.0, 10.0, 80.0, 30.0), name = "Submit", clickable = true),
    ), app = app, windowTitle = title)

    private fun tap(id: Int, risk: String? = null): Map<String, Any?> =
        mapOf("action" to "tap", "target" to mapOf("element" to id.toLong())) + (risk?.let { mapOf("risk" to it) } ?: emptyMap())

    @Test
    fun withoutATaskTheOldRulesApply() {
        val g = RiskGate()
        assertEquals("approve", g.evaluate(tap(1), obs()).decision)
        assertEquals("allow", g.evaluate(tap(3), obs()).decision)
    }

    @Test
    fun aSendTheTaskNeverAskedForIsBlocked() {
        val g = RiskGate()
        g.setTask("read my latest email")
        assertEquals("block", g.evaluate(tap(1), obs()).decision)
        assertEquals("block", g.evaluate(tap(2), obs()).decision)
        assertEquals("allow", g.evaluate(tap(3), obs()).decision)
        val sub = g.evaluate(tap(4), obs())
        assertEquals("approve", sub.decision); assertTrue(sub.prompt.startsWith("Your task doesn't mention this"))
        assertEquals("block", g.evaluate(tap(3, "purchase"), obs()).decision)
        for (task in listOf("email Sam the notes", "Sam ko message bhejo", "find the invoice and email it to accounts")) {
            g.setTask(task)
            assertEquals("approve", g.evaluate(tap(1), obs()).decision, task)
        }
        g.setTask("open my inbox")
        g.widen("haan, spam wala mail delete karo")
        assertEquals("approve", g.evaluate(tap(2), obs()).decision)
    }

    @Test
    fun neverAndBlockedApps() {
        val g = RiskGate(never = setOf("delete"), blockedApps = listOf("com.bank.app"))
        g.setTask("delete the old screenshots")
        assertEquals("block", g.evaluate(tap(2), obs()).decision)
        val b = g.evaluate(tap(3), obs(app = "com.bank.app"))
        assertEquals("block", b.decision); assertEquals("blocked_app", b.category)
        assertEquals("allow", g.evaluate(mapOf("action" to "back"), obs(app = "com.bank.app")).decision)
    }
}
