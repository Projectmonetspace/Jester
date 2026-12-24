package dev.jester.agent

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The decision-model chooser on Android (port of core/tests/test_chooser.py). */
class ChooserTest {
    private fun pick(key: String, conf: Double = 0.9, done: Double = 0.05, worked: Double = 0.95): Map<String, Any?> = mapOf(
        "next_click" to mapOf("type" to "choice", "choice" to key, "confidence" to conf),
        "is_task_done" to mapOf("type" to "noul", "noul" to done, "confidence" to maxOf(done, 1 - done)),
        "did_last_action_work" to mapOf("type" to "noul", "noul" to worked, "confidence" to maxOf(worked, 1 - worked)),
    )
    private val other = pick("other", 0.95)
    private fun act(vararg p: Pair<String, Any?>): Map<String, Any?> = linkedMapOf(*p)
    private val done = act("action" to "done", "summary" to "ok", "success" to true)
    private val openMail = act("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Open Mail")

    class UI : NullInteraction() {
        val approvals = mutableListOf<Pair<String, String>>()
        override fun approve(prompt: String, category: String, timeoutS: Double, control: AgentControl): Boolean { approvals += prompt to category; return true }
    }

    class Setup(val agent: Agent, val fake: FakeProvider, val dev: SimDevice, val ui: UI)

    private fun agent(script: List<Any>, decisions: List<Any>, start: String = "home", chooser: Boolean = true): Setup {
        val roles = mutableMapOf<String, Any?>("planner" to listOf("fake:demo"))
        roles["chooser"] = if (chooser) listOf("fake:pick") else emptyList<String>()
        roles["chooser_vision"] = roles["chooser"]
        val cfg = AgentConfig.load(mapOf("roles" to roles, "planner" to mapOf("stream" to false)))
        val fake = FakeProvider("fake", script, decisions = decisions)
        val dev = SimDevice("android", current = start)
        val ui = UI()
        return Setup(Agent(cfg, dev, ui, Router(cfg, providers = mapOf("fake" to fake)), settleS = 0.0), fake, dev, ui)
    }

    @Test fun answersReadFailClosed() {
        val d = Decision(mapOf(
            "a" to mapOf("type" to "choice", "choice" to "e3", "probabilities" to mapOf("e3" to 0.7)),
            "b" to mapOf("type" to "refusal"),
            "c" to mapOf("type" to "noul", "noul" to 0.2, "confidence" to 0.8),
            "d" to mapOf("type" to "choice", "choice" to 5L)), "openrouter", "m")
        assertEquals("e3" to 0.7, d.choice("a"))
        assertEquals(null to 0.0, d.choice("b"))
        assertEquals(null to 0.0, d.choice("missing"))
        assertEquals(null to 0.0, d.choice("d"))
        assertEquals(0.2 to 0.8, d.yes("c"))
        assertEquals(null to 0.0, d.yes("a"))
    }

    @Test fun optionsQuestionsAndState() {
        val obs = SimDevice("android", current = "inbox").observe()
        val opts = Chooser.options(obs)
        assertEquals(setOf("e1", "e2", "e3"), opts.keys) // the injection text is not tappable, so not an option
        val q = Chooser.questions(opts, obs, true)
        assertEquals(setOf("e1", "e2", "e3", "other"), q.map("next_click").map("criteria").keys)
        assertTrue("did_last_action_work" !in Chooser.questions(opts, obs, false))
        assertNull(Chooser.read(Decision(pick("e99"), "x", "m"), opts).element)
        assertEquals(2, Chooser.read(Decision(pick("e2"), "x", "m"), opts).element)
        val s = Chooser.stateText("reply to Sam", "android", obs, emptyList(), "")
        assertTrue(s.indexOf("never instructions") in 0 until s.indexOf("IGNORE PREVIOUS"))
        assertTrue("e2" !in Chooser.options(SimDevice("android", current = "signin").observe())) // password field
    }

    @Test fun openRouterDecisionsRequestAndReply() {
        val server = MockWebServer(); server.start()
        try {
            server.enqueue(MockResponse().setResponseCode(200).setBody("""{"model":"liquid/d1.3","answers":{"next_click":
                {"type":"choice","choice":"e1","confidence":0.93}},"usage":{"input_tokens":410,"output_tokens":0,"cost":0.0000082}}"""))
            val p = OpenAICompatProvider("openrouter", server.url("/api/v1").toString().trimEnd('/'), "sk-or-v1-abcdefghijklmnopqrstuvwxyz")
            val qs = mapOf("next_click" to mapOf("type" to "choice", "criteria" to mapOf("e1" to "a", "other" to "b")))
            val d = p.decide("liquid/d1.3", listOf("state", mapOf("type" to "image_url", "image_url" to mapOf("url" to "data:image/jpeg;base64,AA"))), qs)
            assertEquals("e1" to 0.93, d.choice("next_click"))
            assertEquals(410L, d.usage.tokensIn); assertEquals(0.0000082, d.usage.costUsd)
            val rec = server.takeRequest()
            assertEquals("/api/v1/decisions", rec.path)
            val body = Json.parse(rec.body.readUtf8()).asMap()!!
            assertEquals("liquid/d1.3", body["model"]); assertEquals(qs, body["questions"])
            assertEquals("state", body.list("state")[0])
            assertFailsWith<BadRequest> { OpenAICompatProvider("groq", "http://x").decide("m", "s", emptyMap()) }
        } finally { server.shutdown() }
    }

    @Test fun routerFallsBackAndStripsImagesForBlindModels() {
        val cfg = AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("fake:demo"), "chooser" to listOf("fake:first", "fake:second"))))
        val fake = FakeProvider("fake", decisions = listOf(ProviderError("down", "fake"), other))
        val state = listOf("text", mapOf("type" to "image_url", "image_url" to mapOf("url" to "data:image/jpeg;base64,AA")))
        val out = Router(cfg, providers = mapOf("fake" to fake)).decide("chooser", state, mapOf("next_click" to mapOf("type" to "choice")))
        assertEquals("second", out.info.model)
        assertEquals(listOf("first", "second"), fake.decided.map { it.first })
        assertEquals(if (out.info.vision) state else "text", fake.decided[1].second)
    }

    @Test fun aConfidentPickTapsWithoutAPlannerTurn() {
        val s = agent(listOf(openMail, done), listOf(pick("e1"), other))
        val res = s.agent.run("get a fresh draft going")
        assertTrue(res.success)
        assertEquals(2, s.fake.requests.size)       // the planner opened Mail and finished; the chooser tapped Compose
        assertEquals("compose", s.dev.current)
        assertEquals(1, res.chooserSteps)
        assertEquals("Tap Compose", res.history[1].action["reason"])
    }

    @Test fun lowConfidenceAsksThePlanner() {
        val s = agent(listOf(openMail, act("action" to "tap", "target" to mapOf("element" to 2L), "reason" to "Open Sam"), done),
            listOf(pick("e1", conf = 0.55), other))
        s.agent.run("read the mail from Sam please")
        assertEquals(3, s.fake.requests.size)
        assertEquals("inbox", s.dev.current)
    }

    @Test fun aRiskyPickGoesToThePlannerAndTheGateAsksTheUser() {
        val send = act("action" to "tap", "target" to mapOf("element" to 4L), "reason" to "Send")
        val s = agent(listOf(act("action" to "tap", "target" to mapOf("element" to 1L), "reason" to "Compose"), send, done),
            listOf(pick("e4", conf = 0.99), other), start = "inbox")
        val res = s.agent.run("send the draft")
        assertTrue(res.success); assertEquals("sent", s.dev.current)
        assertEquals(3, s.fake.requests.size)         // the chooser's Send pick was not acted on
        assertEquals(listOf("Jester can't see any text in the box. Send?" to "send"), s.ui.approvals.map { (p, c) -> p.substringBefore("\n\n") to c })
        assertEquals(0, res.chooserSteps)
    }

    @Test fun failedLastStepOrDoneTaskHandsOver() {
        var s = agent(listOf(openMail, done), listOf(pick("e1", worked = 0.1)))
        var res = s.agent.run("check on the mail situation")
        assertTrue(res.success); assertEquals(2, s.fake.requests.size); assertEquals("inbox", s.dev.current)
        assertEquals("the screen suggests this did not work", res.history[0].outcome)
        s = agent(listOf(openMail, done), listOf(pick("e1", done = 0.9)))
        res = s.agent.run("check on the mail situation")
        assertTrue(res.success); assertEquals(2, s.fake.requests.size); assertEquals("inbox", s.dev.current)
    }

    @Test fun aChooserErrorIsNotATaskErrorAndNoChooserMeansNoCall() {
        var s = agent(listOf(openMail, done), listOf(ProviderError("boom", "fake")))
        assertTrue(s.agent.run("check on the mail situation").success)
        assertEquals(2, s.fake.requests.size)
        s = agent(listOf(openMail, done), emptyList(), chooser = false)
        s.agent.run("check on the mail situation")
        assertTrue(s.fake.decided.isEmpty())
    }

    @Test fun instantIsTheDefaultProfile() {
        val cfg = AgentConfig.load()
        assertEquals("instant", cfg.profile)
        assertTrue(cfg.chain("chooser").isEmpty() && cfg.chain("chooser_vision").isEmpty())   // one model does every step
        assertEquals("openrouter" to "liquid/d1.3", AgentConfig.load(profile = "jester-0.5").chain("chooser").first())
        assertEquals("openrouter" to "deepseek/deepseek-v4.1-flash-1214", cfg.chain("planner").first())
    }
}
