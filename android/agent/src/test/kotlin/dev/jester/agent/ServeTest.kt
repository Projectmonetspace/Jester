package dev.jester.agent

import org.junit.jupiter.api.Test
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** A program on the computer uses this phone: no model, the phone's own rules. */
class ServeTest {
    private class Rig(val dev: SimDevice, yes: Boolean = true, user: Map<String, Any?> = emptyMap()) {
        val asked = mutableListOf<String>()
        val control = AgentControl()
        val wishes = LinkedBlockingQueue<Wish>()
        val said = LinkedBlockingQueue<Did>()
        val ui = object : NullInteraction() {
            override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean { asked += prompt; return yes }
        }
        // A model that must never be asked.
        val fake = FakeProvider("fake", responder = { error("no model") })
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:m"))) + user)
        val agent = Agent(cfg, dev, ui, Router(cfg, providers = mapOf("fake" to fake)), control, settleS = 0.0)
        val thread = Thread { agent.serve("Codex", wishes, "dev.jester.app") }.apply { isDaemon = true; start() }
        fun ask(seen: Observation?, vararg steps: Map<String, Any?>): Did {
            wishes.offer(Wish(steps.toList(), seen) { said.offer(it) })
            return assertNotNull(said.poll(5, TimeUnit.SECONDS))
        }
        fun states() = synchronized(ui.states) { ui.states.map { it.str("state") to it.str("text") } }
    }

    private fun tap(id: Int) = mapOf("action" to "tap", "target" to mapOf("element" to id.toLong()))

    @Test fun looksAndActsWithoutAModel() {
        val r = Rig(SimDevice("android"))
        val first = r.ask(null)
        assertEquals("Launcher", first.screen!!.app)
        val did = r.ask(first.screen, tap(1))
        assertEquals(1, did.done); assertEquals("", did.why); assertEquals("Mail", did.screen!!.app); assertTrue(did.changed)
        assertEquals(0, r.agent.usage.calls); assertTrue(r.asked.isEmpty())
        assertTrue(r.states().any { it.second == "Codex can see and use this phone" })
        r.control.stop(); r.thread.join(3000); assertTrue(!r.thread.isAlive)
    }

    @Test fun whatLeavesAMarkIsAskedOnThePhone() {
        for (yes in listOf(true, false)) {
            val r = Rig(SimDevice("android", current = "compose"), yes)
            val seen = r.ask(null).screen
            val did = r.ask(seen, mapOf("action" to "type", "target" to mapOf("element" to 3L), "text" to "Hi"), tap(4))
            assertEquals(1, r.asked.size)
            assertEquals(if (yes) 2 else 1, did.done)
            assertEquals(if (yes) "sent" else "compose", r.dev.current)
            if (!yes) assertTrue("said no" in did.why, did.why)
            r.control.stop()
        }
    }

    @Test fun aStepForAnotherScreenIsntDone() {
        val r = Rig(SimDevice("android"))
        val seen = r.ask(null).screen
        r.dev.current = "settings"
        val did = r.ask(seen, tap(1))
        assertEquals(0, did.done); assertTrue("Look again" in did.why, did.why); assertEquals("settings", r.dev.current)
        // After "home" the numbers of the last look mean nothing.
        val now = r.ask(null).screen
        val two = r.ask(now, mapOf("action" to "home"), tap(1))
        assertEquals(1, two.done); assertTrue("Look again" in two.why, two.why)
        assertEquals(0, r.ask(now, mapOf("action" to "ask_user", "question" to "Password?")).done)
        r.control.stop()
    }

    @Test fun someAppsAreNeverShown() {
        for ((app, blocked) in listOf("dev.jester.app" to emptyList<String>(), "com.x8bit.bitwarden" to emptyList(), "com.bank.app" to listOf("com.bank"))) {
            val screens = mapOf("home" to SimScreen("home", app, mutableListOf(Element(1, "button", listOf(0.0, 0.0, 90.0, 90.0), name = "Open", clickable = true))))
            val r = Rig(SimDevice("android", screens), user = mapOf("safety" to mapOf("blocked_apps" to blocked)))
            val did = r.ask(null)
            assertNull(did.screen); assertTrue("doesn't share" in did.why)
            assertEquals(0, r.ask(r.dev.observe(), tap(1)).done)
            assertTrue(r.dev.performed.isEmpty())
            r.control.stop()
        }
    }

    @Test fun waitsWhileYouUseThePhoneAndEndsWhenYouStopIt() {
        val r = Rig(SimDevice("android"))
        val seen = r.ask(null).screen
        r.control.userActivity()
        val did = r.ask(seen, tap(1))
        assertEquals(0, did.done); assertTrue("Resume" in did.why); assertNull(did.screen); assertTrue(r.dev.performed.isEmpty())
        r.control.resume()
        assertEquals(1, r.ask(seen, tap(1)).done)
        assertEquals("it was cancelled", run { r.wishes.offer(Wish(listOf(tap(1)), r.dev.observe(), { true }) { r.said.offer(it) }); r.said.poll(5, TimeUnit.SECONDS)!!.why })
        r.control.stop(); r.thread.join(3000)
        assertTrue(!r.thread.isAlive)
    }
}
