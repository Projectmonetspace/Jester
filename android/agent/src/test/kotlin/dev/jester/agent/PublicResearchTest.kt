package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals

class PublicResearchTest {
    @TestFactory
    fun sharedRoutes() = listOf("team", "single").flatMap { label ->
        Spec.loadJson("fixtures/research.json").strings(label).mapIndexed { index, text ->
            DynamicTest.dynamicTest("$label $index") {
                assertEquals(label == "team", PublicResearch.matches(text), text)
            }
        }
    }
}
