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

/** The shared skill cases (spec/fixtures/skills.json), exactly like core/tests/test_skills.py. */
class SkillsTest {
    private val cases = Spec.loadJson("fixtures/skills.json")
    private fun tmp(): File = Files.createTempDirectory("skills").toFile().resolve("skills.json")

    private fun store() = Skills(tmp()).also { s ->
        cases.list("skills").map { it.asMap()!! }.forEach { assertTrue(s.save(it.str("name"), it.str("task"), it.strings("steps"), it.str("guide")).first) }
    }

    @TestFactory
    fun parse(): List<DynamicTest> = cases.list("parse").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("parse ${c.str("say")}") {
            val got = Skills.parse(c.str("say"))
            if (c["intent"] == null) assertNull(got) else assertEquals(Skills.Command(c.str("intent"), c.str("name"), c.str("extra")), got)
        }
    }

    @TestFactory
    fun resolve(): List<DynamicTest> = cases.list("resolve").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("resolve ${c.str("task")}") {
            val (task, s) = store().resolve(c.str("task"))
            assertEquals(c["skill"], s?.str("name"))
            assertEquals(c.str("becomes"), task)
        }
    }

    @TestFactory
    fun describe(): List<DynamicTest> = cases.list("describe").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("describe ${c.str("text")}") { assertEquals(c.str("text"), Skills.describe(c["action"].asMap()!!, c.str("label"))) }
    }

    @TestFactory
    fun shown(): List<DynamicTest> = cases.list("block").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("shown: ${c.str("name")}") { assertEquals(c.str("text"), Skills.block(c["skill"].asMap()!!)) }
    }

    @TestFactory
    fun whatShowedThatItWorked(): List<DynamicTest> = cases.list("seen").map { c0 ->
        val c = c0.asMap()!!
        dynamicTest("seen: ${c.str("evidence")}") { assertEquals(c.str("check"), Skills.checkFrom(c.str("evidence"))) }
    }

    private fun run(task: String, skills: Skills, vararg done: Map<String, Any?>): Pair<TaskResult, FakeProvider> {
        val open = mapOf("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Opening Mail")
        val fake = FakeProvider("fake", script = listOf(open) + done)
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        return Agent(cfg, SimDevice("android"), router = Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, skills = skills).run(task) to fake
    }

    @Test
    fun aSavedSkillKnowsHowToCheckThatItWorked() {
        val s = Skills(tmp())
        val plain = mapOf("action" to "done", "summary" to "ok", "success" to true)
        val sure = plain + ("evidence" to "Lunch on Friday?")
        var (res, fake) = run("check my mail", s, sure)
        assertTrue(res.verified == true && res.evidence == "Lunch on Friday?")
        s.handle("save this as a skill called morning mail", Triple("check my mail", res.history, res.evidence))
        assertTrue("Lunch on Friday?" in s.items[0].str("check"))
        run("morning mail", s, plain, sure).let { res = it.first; fake = it.second }        // it forgets to check: reminded once
        assertTrue("How to check that skill “morning mail” worked" in fake.requests[0].messages[1].text)
        assertTrue(res.verified == true && "says how to check that it worked" in fake.requests[2].messages[1].text)
        run("morning mail", s, plain, plain).let { res = it.first; fake = it.second }       // and then nobody claims it was confirmed
        assertTrue(res.success && res.verified == null && fake.requests.size == 3)
        val no = plain + ("evidence" to "Nothing like it")
        res = run("check my mail", s, no, no).first
        assertTrue(res.verified == false && res.evidence.isEmpty())
        assertFalse(s.save("bank", "log in", check = "my password is hunter2 and it works").first)
    }

    @Test
    fun savedFromAFinishedTaskAndRunByName() {
        val f = tmp()
        val s = Skills(f)
        val history = listOf(Step(mapOf("action" to "tap", "reason" to "x"), "ok", "Mail"), Step(mapOf("action" to "look"), "ok"),
            Step(mapOf("action" to "tap", "reason" to "Oops"), "no visible change", "Nope"))
        assertTrue(s.handle("save this as a skill called weekly mail")!!.contains("Do the task with me once"))
        assertTrue(s.handle("save this as a skill called weekly mail", Triple("email Sam the numbers", history, ""))!!.contains("Saved the skill"))
        val again = Skills(f)
        assertEquals(listOf("tap “Mail”"), again.items.single().strings("steps"))
        val fake = FakeProvider("fake", script = listOf(mapOf("action" to "done", "summary" to "ok", "success" to true)))
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"))))
        val a = Agent(cfg, SimDevice("android"), router = Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0, skills = again)
        a.run("weekly mail")
        assertEquals("email Sam the numbers", a.said)
        val prompt = fake.requests[0].messages[1].text
        assertTrue(prompt.contains("Task: email Sam the numbers") && prompt.contains("1. tap “Mail”"))
        assertNull(again.handle("run the weekly mail skill"))
        assertTrue(again.handle("run the cooking skill")!!.contains("don't have"))
        assertTrue(again.handle("delete the weekly mail skill")!!.contains("Deleted"))
        assertTrue(Skills(f).items.isEmpty())
        assertFalse(again.save("bank", "log in, my password is hunter2").first)
    }
}
