package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.Test
import kotlin.test.assertEquals

/** Which installed app a name means: the shared cases (port of core/tests/test_apps.py). */
class AppsTest {
    @TestFactory
    fun sharedCases(): List<DynamicTest> = Spec.loadJson("fixtures/apps.json").list("cases").map { c0 ->
        val c = c0.asMap()!!
        val have = c.strings("have")
        DynamicTest.dynamicTest("${c.str("say")} in $have") {
            val expected = Apps.choose(c.str("say"), have)?.takeIf { it.whole }?.index
            assertEquals(expected, Apps.WholeNames(have).find(c.str("say")))
            assertEquals(Json.write(c["is"]), Json.write(Apps.choose(c.str("say"), have)?.let { listOf(have[it.index], it.whole) }))
        }
    }

    @Test fun wholeNamesAcrossReorderedAmbiguousAndDuplicateLabels() {
        val names = listOf("Chrome", "Google Chrome", "Chrome Setup", "Google Help", "Firefox Web Browser",
            "Microsoft Word", "Word Browser", "Safe Mode", "फ़ाइल", "Tool Name", "Tool-Name", "New Editor",
            "Desktop", "ToolName", "★", "新建", "Visual Studio Code", "Readme", "Browser")
        repeat(100) { seed ->
            val have = names.shuffled(kotlin.random.Random(seed)).take(seed % (names.size + 1))
            val index = Apps.WholeNames(have)
            for (say in names + listOf("word", "firefox", "editor", "tool", "unknown", "google", "new")) {
                val expected = Apps.choose(say, have)?.takeIf { it.whole }?.index
                repeat(2) { assertEquals(expected, index.find(say)) }
            }
        }
    }
}
