package dev.jester.agent

import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import kotlin.test.*

class MinimizeTest {
    @TempDir lateinit var root: File
    private class Phone : Device {
        override val platform = "android"
        var pkg = "com.android.chrome"
        var next = pkg
        val calls = mutableListOf<String>()
        override fun front() = Observation(platform, 0, 0, emptyList(), app = pkg).also { pkg = next }
        override fun observe(): Observation = error("No screenshot or planner")
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            calls += action.str("action")
            pkg = "launcher"
            return ActionResult(true)
        }
    }

    @Test fun onlyOnceAndLocalHistory() {
        val phone = Phone()
        val task = "Jester, minimize File Explorer, minimize Chrome, minimize Chat GPT."
        assertTrue(Agent(AgentConfig.load(), phone, logDir = root).run(task, "act").success)
        val folder = TaskHistory.recent(root).single()
        File(folder, "steps.jsonl").appendText("\ninvalid\n" + """{"kind":"model","message":"private reply"}""")
        val summary = TaskHistory.summary(folder)
        assertTrue(task in summary && "home" in summary && "foreground" in summary, summary)
        assertFalse("private reply" in summary)
        assertFalse(Agent(AgentConfig.load(), phone).run("minimize Chrome", "act").success)
        assertEquals(listOf("home"), phone.calls)
    }

    @Test fun blockedMovedOrMissing() {
        val phone = Phone()
        val cfg = AgentConfig.load(mapOf("safety" to mapOf("blocked_apps" to listOf("chrome"))))
        assertFalse(Agent(cfg, phone).run("minimize this app", "act").success)
        assertFalse(Agent(AgentConfig.load(), phone).run("minimize Firefox", "act").success)
        phone.next = "com.openai.chatgpt"
        assertFalse(Agent(AgentConfig.load(), phone).run("minimize Google Chrome", "act").success)
        assertTrue(phone.calls.isEmpty())
    }

    @Test fun leaveMixedRequestsAlone() {
        assertNull(Minimize.targets("minimize chrome and open mail"))
        assertNull(Minimize.targets("minimize chrome and tell me the time"))
        assertEquals(setOf("chrome", "chatgpt"), Minimize.targets("minimize Chrome and Chat GPT"))
        assertNull(Minimize.targets("don't minimize chrome"))
        assertNull(Minimize.targets("minimize chrome, minimize this"))
        assertTrue(Minimize.matches(Minimize.targets("minimise Chat GPT")!!, "com.openai.chatgpt", ""))
    }

    @Test fun aSumNeedsNoModelAndNoScreen() {
        for (mode in listOf("act", "point")) {
            val got = Agent(AgentConfig.load(), Phone()).run("What is 847 × 36?", mode)
            assertEquals("847 × 36 = 30,492", got.summary)
            assertTrue(got.success && got.usage.calls == 0)
        }
        assertNull(Direct.value("1/0")); assertNull(Direct.value("2^999")); assertNull(Direct.value("(1+2"))
        assertEquals("1/10" to "0.1", "1/10" to Direct.value("0.3-0.2")!!.places().first)
        assertEquals("1E-15" to false, Direct.value("1/10^15")!!.places())
    }
}
