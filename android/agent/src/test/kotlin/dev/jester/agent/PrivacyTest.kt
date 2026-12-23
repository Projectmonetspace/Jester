package dev.jester.agent

import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertThrows
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.io.IOException

/** What is hidden before a model sees the screen (the desktop's cases), and what is kept encrypted on the phone. */
class PrivacyTest {
    @TempDir lateinit var dir: File
    @AfterEach fun plain() = Vault.use(null)

    @Test fun `sensitive text is hidden, ordinary text is not`() {
        val d = Spec.loadJson("fixtures/privacy.json")
        for (c in d.list("hide")) {
            val (text, out) = c.asList()!!.map { it.toString() }
            assertEquals(out, Privacy.clean(text)); assertEquals(out, Privacy.clean(out))
        }
        for (t in d.list("keep")) assertEquals(t, Privacy.clean(t.toString()))
    }

    @Test fun `the picture loses small sensitive fields and password fields, not a whole document`() {
        val hidden = mutableListOf<IntArray>()
        val img = object : ScreenImage {
            override val width = 500; override val height = 500
            override fun encode(maxEdge: Int, format: String, quality: Int) = EncodedImage("", "image/jpeg", 1, 1)
            override fun dhash() = "0"
            override fun blackout(parts: List<IntArray>): ScreenImage { hidden += parts; return this }
        }
        val els = listOf(Element(1, "text", listOf(0.0, 0.0, 300.0, 40.0), "Card 4111 1111 1111 1111"),
            Element(2, "text_field", listOf(0.0, 100.0, 300.0, 40.0), "Password", password = true),
            Element(3, "document", listOf(0.0, 200.0, 900.0, 700.0), value = "Your OTP is 482913"),
            Element(4, "button", listOf(0.0, 50.0, 90.0, 40.0), "Open"))
        val o = Privacy.cleanScreen(Observation("android", 1000, 1000, els, windowTitle = "OTP 482913", image = img), true)
        assertEquals(listOf("Card [hidden card number]", "Password", "", "Open"), o.elements.map { it.name })
        assertFalse("482913" in o.elements[2].value + o.windowTitle)
        assertEquals(listOf(listOf(0, 0, 150, 20), listOf(0, 50, 150, 20)), hidden.map { it.toList() })
        hidden.clear()
        val off = Privacy.cleanScreen(Observation("android", 1000, 1000, els, image = img), false)
        assertEquals("Card 4111 1111 1111 1111", off.elements[0].name); assertEquals(1, hidden.size)
    }

    @Test fun `files are encrypted, an older plain one is taken over`() {
        val f = File(dir, "memory.json")
        assertTrue(Memory(f).add("The blue folder has the invoices").first)
        assertTrue("blue folder" in f.readText())
        Vault.use(ByteArray(32) { 7 })
        val m = Memory(f)
        assertTrue(m.add("The red one has the letters").first)
        assertFalse("blue folder" in f.readText() || "red one" in f.readText())
        assertEquals(2, Memory(f).facts.size)
        val log = StepLog("t1", dir)
        log.write(1, "action", "message" to "typed the letters"); log.close()
        val line = File(dir, "t1/steps.jsonl").readText()
        assertFalse("letters" in line); assertTrue("typed the letters" in Vault.open(line, "t1"))
    }

    @Test fun `a lost key or a changed file destroys nothing`() {
        val f = File(dir, "memory.json")
        Vault.use(ByteArray(32) { 7 })
        Memory(f).add("The blue folder has the invoices")
        val before = f.readText()
        assertThrows(IOException::class.java) { Vault.open(before, "skills.json") }
        Vault.use(ByteArray(32) { 8 })
        Memory(f).add("A new fact")
        assertEquals(before, dir.listFiles()!!.single { ".locked-" in it.name }.readText())
        assertEquals(1, Memory(f).facts.size)
    }
}
