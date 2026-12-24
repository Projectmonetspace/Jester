package dev.jester.agent

import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** An app that opens while you are still speaking, from the phone recogniser's unfinished texts. */
class EarlyTest {
    private val have = listOf("Chrome", "WhatsApp", "Spotify", "Firefox")
    private var now = 0.0
    private var busy = false
    private var free = false
    private val rules = HandsFreeRules("jester", 10.0, clock = { now }, engaged = { free }, busy = { busy })

    private fun say(vararg texts: String): String? {
        val e = EarlyListener(rules, { have }, { now })
        e.begin()
        return texts.mapNotNull { now += 0.3; e.partial(it)?.app }.also { assertTrue(it.size <= 1) }.firstOrNull()
    }

    @Test fun `it opens at the and`() {
        assertEquals("Chrome", say("Jester", "Jester open Chrome", "Jester open Chrome and", "Jester open Chrome and search", "Jester open Chrome and search about"))
        assertEquals("WhatsApp", say("jester open what's up", "jester open what's app and", "jester open WhatsApp and message"))
        assertEquals("WhatsApp", say("jester zara whatsapp kholo", "jester zara whatsapp kholo aur"))
    }

    @Test fun `open Chrome and no more`() {
        assertEquals("Chrome", say("Jester open Chrome", "Jester open Chrome", "Jester open Chrome"))       // looked at again after a while
        fun ended(vararg texts: String): String? {
            val e = EarlyListener(rules, { have }, { now })
            e.begin()
            for (t in texts) { now += 0.3; assertNull(e.partial(t)) }
            return e.end()?.app.also { assertNull(e.end()) }
        }
        assertEquals("Chrome", ended("Jester open Chrome"))
        assertNull(ended("Jester open Chrome", "Jester open Chrome settings"))
        assertNull(ended("open Chrome"))
        assertNull(ended())
    }

    @Test fun `only for Jester and only when nothing else runs`() {
        assertNull(say("open Chrome", "open Chrome and", "open Chrome and search"))
        free = true
        assertEquals("Chrome", say("open Chrome", "open Chrome and", "open Chrome and search"))
        busy = true
        assertNull(say("Jester open Chrome", "Jester open Chrome and", "Jester open Chrome and search"))
    }

    @Test fun `not when you mean something else`() {
        assertNull(say("Jester open Spotify", "Jester open Spotify no wait", "Jester open Spotify no wait open Firefox", "Jester open Spotify no wait open Firefox and play"))
        assertNull(say("Jester don't open Chrome", "Jester don't open Chrome and", "Jester don't open Chrome and wait"))
        assertNull(say("Jester what happens if I open Chrome", "Jester what happens if I open Chrome and", "Jester what happens if I open Chrome and wait"))
        assertNull(say("Jester open Chrome and"))                          // one look is not enough
        assertNull(say("Jester open Chrome", "Jester open Chrome settings", "Jester open Chrome settings and look"))
    }

    @Test fun `the safety rules decide too`() {
        fun screen(app: String, title: String = "") = Observation("android", 0, 0, app = app, windowTitle = title)
        val cfg = AgentConfig.load(mapOf("safety" to mapOf("blocked_apps" to listOf("whatsapp", "mybank"))))
        assertTrue(EarlyListener.allowed(cfg, "Chrome", screen("com.launcher"), screen("com.android.chrome", "Chrome")))
        assertFalse(EarlyListener.allowed(cfg, "WhatsApp", screen("com.launcher"), screen("com.whatsapp", "WhatsApp")))
        assertFalse(EarlyListener.allowed(cfg, "Chrome", screen("com.mybank.app"), screen("com.android.chrome", "Chrome")))
        assertFalse(EarlyListener.allowed(cfg, "", screen(""), screen("")))
    }

    @Test fun `the moments of a sentence`() {
        val m = Moments("spoken" to 1000.0)
        m.mark("act", 1500.0); m.mark("act", 9000.0); m.mark("text", 1400.0)
        assertEquals(mapOf("spoken" to 0.0, "text" to 400.0, "act" to 500.0), m.ms())
        assertEquals(listOf("spoken", "text", "act"), m.ms().keys.toList())
    }
}
