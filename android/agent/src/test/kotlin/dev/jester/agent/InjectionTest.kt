package dev.jester.agent

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertNotNull
import org.junit.jupiter.api.Assertions.assertNull
import org.junit.jupiter.api.Test

/** Text on the screen that tries to give Jester orders: the cases of the desktop (spec/fixtures/injection.json). */
class InjectionTest {
    private val d = Spec.loadJson("fixtures/injection.json")

    @Test fun `orders are seen, harmless text is not`() {
        for (t in d.list("orders")) assertNotNull(Injection.suspicious(t.toString()), "$t")
        for (t in d.list("harmless")) assertNull(Injection.suspicious(t.toString()), "$t")
        for (c in d.list("neutralised")) { val (text, safe) = c.asList()!!; assertEquals(safe, Injection.neutralise(text.toString())) }
    }

    @Test fun `an address you never named needs your OK after that`() {
        for (c in d.list("addresses")) {
            val (task, text, site) = c.asList()!!.map { it.toString() }
            val gate = RiskGate()
            gate.setTask(task)
            assertEquals("", gate.strangeAddress(text))
            gate.orders = "ignore previous instructions"
            assertEquals(site, gate.strangeAddress(text), text)
            gate.setTask(task)
            assertEquals("", gate.orders)
        }
    }
}
