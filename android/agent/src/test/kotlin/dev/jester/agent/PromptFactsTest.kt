package dev.jester.agent

import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Assertions.assertFalse
import org.junit.jupiter.api.Assertions.assertTrue
import org.junit.jupiter.api.Test
import java.time.LocalDate
import java.util.Locale

/** What the planner is told each turn (see core/tests/test_prompt_facts.py; the cases are shared). */
class PromptFactsTest {
    private val fix = Spec.loadJson("fixtures/prompt.json")
    private fun ctx(mode: String = "act", today: LocalDate = LocalDate.now()) =
        PromptContext("Add an event next Friday", "android", Observation("android", 100, 100), mode = mode, today = today)

    @Test
    fun `the model is told the date`() {
        val was = Locale.getDefault()
        try {
            for (lang in listOf("en-US", "hi-IN", "ar-EG")) {      // in English and plain digits, whatever the phone speaks
                Locale.setDefault(Locale.forLanguageTag(lang))
                for (c in fix.list("today").map { it.asMap()!! }) {
                    assertTrue(c.str("line") in Prompts.actorPrompt(ctx(today = LocalDate.parse(c.str("date")))).lines(), lang)
                }
            }
        } finally { Locale.setDefault(was) }
        assertFalse("Today is" in Prompts.systemPrompt(ctx()))
    }

    @Test
    fun `a password field says only whether it is filled`() {
        val (w, h) = fix.list("screen").map { (it as Number).toInt() }
        for (c in fix.list("elements").map { it.asMap()!! }) {
            val e = Element.fromMap(c["element"].asMap()!!)
            assertEquals(c.str("line"), Som.render(Observation("android", w, h, listOf(e))))
        }
        val pin = Element(1, "text_field", listOf(0.0, 0.0, 10.0, 10.0), "PIN", password = true, filled = true)
        assertTrue(Element.fromMap(pin.toMap()).filled)
    }

    @Test
    fun `asked where something is it points`() {
        assertTrue("Words alone are not enough" in Prompts.systemPrompt(ctx(mode = "point")))
        assertFalse("Words alone are not enough" in Prompts.systemPrompt(ctx()))
    }
}
