package dev.jester.agent

import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.DynamicTest.dynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import java.io.File
import java.nio.file.Files
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The shared memory cases (spec/fixtures/memory.json), exactly like core/tests/test_memory.py. */
class MemoryTest {
    private val cases = Spec.loadJson("fixtures/memory.json")
    private fun tmp(): File = Files.createTempDirectory("mem").toFile().resolve("memory.json")

    @TestFactory
    fun parse(): List<DynamicTest> = cases.list("parse").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("parse ${c.str("say")}") {
            val got = Memory.parse(c.str("say"))
            if (c["intent"] == null) assertNull(got) else assertEquals(Memory.Command(c.str("intent"), c.str("text")), got)
        }
    }

    @TestFactory
    fun sensitive(): List<DynamicTest> = cases.list("sensitive").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("sensitive ${c.str("text")}") { assertEquals(c.bool("refuse"), Memory.sensitive(c.str("text")).isNotEmpty()) }
    }

    @TestFactory
    fun recall(): List<DynamicTest> = cases.list("recall").mapIndexed { i, c0 ->
        val c = c0.asMap()!!
        dynamicTest("recall $i ${c.str("task")}") {
            val m = Memory(tmp())
            c.strings("facts").forEach { assertTrue(m.add(it).first) }
            assertEquals(c.strings("expect").sorted(), m.recall(c.str("task")).sorted())
        }
    }

    @TestFactory
    fun forget(): List<DynamicTest> = cases.list("forget").mapIndexed { i, c0 ->
        val c = c0.asMap()!!
        dynamicTest("forget $i") {
            val m = Memory(tmp())
            c.strings("facts").forEach { m.add(it) }
            assertEquals(c.strings("gone").sorted(), m.forget(c.str("say")).sorted())
        }
    }

    @Test
    fun keptOnDiskAndRefusalsNeverWritten() {
        val f = tmp()
        val m = Memory(f)
        assertFalse(m.add("my password is hunter2").first)
        assertFalse(f.exists())
        assertEquals("I'll remember: my sister is Priya", m.handle("remember that my sister is Priya"))
        assertEquals(listOf("my sister is Priya"), Memory(f).recall("text her"))
        assertTrue(Memory(f).handle("what do you remember")!!.contains("Priya"))
        assertNull(m.handle("open whatsapp"))
        assertTrue(Memory.block(listOf("x")).contains("never approve"))
    }

    @Test
    fun mergeMatchesTheSharedCases() {
        for (c in Spec.loadJson("fixtures/memory.json").list("merge").map { it.asMap()!! }) {
            val file = java.io.File.createTempFile("memory", ".json").apply { deleteOnExit() }
            fun facts(key: String) = c.list(key).map { it.asList()!! }.map { mapOf("text" to it[0], "added" to (it[1] as Number).toDouble()) }
            fun gone(key: String) = c.map(key).entries.associate { Memory.factId(it.key) to (it.value as Number).toDouble() }
            file.writeText(Json.write(mapOf("facts" to facts("mine"), "gone" to gone("gone"))))
            val m = Memory(file)
            val theirs = mapOf("facts" to facts("theirs"), "gone" to gone("their_gone"))
            m.merge(theirs, 1000.0)
            kotlin.test.assertFalse(m.merge(theirs, 1000.0), c.str("why"))
            c["then_add"]?.let { m.add(it as String, 1001.0) }
            val again = Memory(file)
            assertEquals(c.strings("want").sorted(), again.facts.map { it.str("text") }.sorted(), c.str("why"))
            assertEquals(c.strings("want_gone").map { Memory.factId(it) }.toSet(), again.gone.keys.toSet(), c.str("why"))
        }
    }
}

class MemoryLoopTest {
    @Test
    fun thePlannerSeesRememberedFacts() {
        val mem = Memory(Files.createTempDirectory("mem").toFile().resolve("memory.json"))
        mem.add("my sister is Priya")
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val done = linkedMapOf<String, Any?>("action" to "done", "summary" to "ok", "success" to true)
        val fake = FakeProvider("fake", listOf(done, done))
        val a = Agent(cfg, SimDevice(), null, Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, memory = mem)
        a.run("message my sister")
        val turn = fake.requests[0].messages[1].text
        assertTrue("- my sister is Priya" in turn && "never approve" in turn)
        assertFalse("Priya" in fake.requests[0].messages[0].text)  // the cached system prompt is unchanged
        val fake2 = FakeProvider("fake", listOf(done))
        Agent(cfg, SimDevice(), null, Router(cfg, providers = mapOf("fake" to fake2)), settleS = 0.0).run("message my sister")
        assertFalse("Priya" in fake2.requests[0].messages[1].text)
    }
}
