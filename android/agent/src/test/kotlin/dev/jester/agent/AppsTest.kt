package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals

/** Which installed app a name means: the shared cases (port of core/tests/test_apps.py). */
class AppsTest {
    @TestFactory
    fun sharedCases(): List<DynamicTest> = Spec.loadJson("fixtures/apps.json").list("cases").map { c0 ->
        val c = c0.asMap()!!
        val have = c.strings("have")
        DynamicTest.dynamicTest("${c.str("say")} in $have") {
            assertEquals(Json.write(c["is"]), Json.write(Apps.choose(c.str("say"), have)?.let { listOf(have[it.index], it.whole) }))
        }
    }
}
