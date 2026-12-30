package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals

class PublicResearchTest {
    @TestFactory
    fun sharedRoutes() = listOf("research", "research_extra", "research_pairs").flatMap { fixture ->
        listOf("team", "single").flatMap { label ->
            Spec.loadJson("fixtures/$fixture.json").strings(label).mapIndexed { index, text ->
                DynamicTest.dynamicTest("$fixture $label $index") {
                    assertEquals(label == "team", PublicResearch.matches(text), text)
                }
            }
        }
    }
}
