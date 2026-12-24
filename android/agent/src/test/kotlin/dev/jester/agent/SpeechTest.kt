package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.TestFactory
import kotlin.test.assertEquals

/** The shared speech cases (spec/fixtures/speech.json), exactly like core/tests/test_speech.py. */
class SpeechTest {
    private val cases = Spec.loadJson("fixtures/speech.json")

    @TestFactory
    fun clean(): List<DynamicTest> = cases.list("clean").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("clean ${c.str("in").take(30)}") { assertEquals(c.str("out"), Speech.clean(c.str("in"))) }
    }

    @TestFactory
    fun language(): List<DynamicTest> = cases.list("language").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("language ${c.str("in")}") { assertEquals(c.str("out"), Speech.language(c.str("in"))) }
    }

    @TestFactory
    fun echo(): List<DynamicTest> = cases.list("echo").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("echo ${c.str("heard")}") { assertEquals(c.bool("echo"), Speech.isEcho(c.str("heard"), c.str("spoken"))) }
    }

    @TestFactory
    fun `your part of what was heard`(): List<DynamicTest> = cases.list("yours").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("yours ${c.str("heard")}") { assertEquals(c.str("out"), Speech.yours(c.str("heard"), c.str("spoken"))) }
    }
}
