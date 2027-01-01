package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.api.io.TempDir
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.time.LocalDate
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.concurrent.thread
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** The model on the phone itself: its files, keeping it in memory, and how it works through a task. The real engine: [theRealEngine]. */
class PhoneModelTest {
    @TempDir lateinit var tmp: File

    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }
    private fun zip(name: String, b: ByteArray) = ByteArrayOutputStream().also { o -> ZipOutputStream(o).use { z -> z.putNextEntry(ZipEntry(name)); z.write(b); z.closeEntry() } }.toByteArray()

    private val so = "a library".toByteArray()
    private val aar = zip("jni/arm64-v8a/libone.so", so)
    private val big = ByteArray(300_000) { (it * 7).toByte() }
    private val small = ByteArray(1000) { it.toByte() }
    private val web = mutableMapOf("https://maven.example/one.aar" to aar, "https://models.example/big" to big, "https://models.example/small" to small)
    private val asked = mutableListOf<String>()
    private var cut = 0                    // the connection breaks after this many bytes of a model
    private var ranges = true
    private var room = 10_000_000_000L

    private val real = Spec.loadJson("phone_models.json")
    private val spec: Map<String, Any?> by lazy {
        fun m(id: String, b: ByteArray, steps: Boolean) = mapOf("id" to id, "name" to id, "by" to "x", "what" to "", "steps" to steps, "url" to "https://models.example/$id",
            "bytes" to b.size.toLong(), "sha256" to sha(b), "extra_bytes" to 1000L, "ram_gb" to 4L, "free_ram_mb" to 100L)
        real + mapOf("engine" to mapOf("libraries" to listOf(mapOf("name" to "libone.so", "url" to "https://maven.example/one.aar", "bytes" to aar.size.toLong(), "sha256" to sha(aar),
            "files" to mapOf("arm64-v8a" to sha(so))))), "models" to listOf(m("big", big, true), m("small", small, false)))
    }

    private fun files(abi: String = "arm64-v8a") = PhoneModels(File(tmp, "models"), listOf(abi), OkHttpClient.Builder().addInterceptor { c ->
        val url = c.request().url.toString()
        val from = c.request().header("Range")?.substringAfter("=")?.substringBefore("-")?.toInt() ?: 0
        asked += "$url $from"
        val all = web[url]
        val to = all?.takeIf { it.size < 200 }?.toString(Charsets.UTF_8)?.takeIf { it.startsWith("http") }
        val start = if (ranges) from else 0
        var body = (all ?: ByteArray(0)).let { it.copyOfRange(start, it.size) }
        if (cut in 1 until body.size && "models" in url) body = body.copyOf(cut)
        Response.Builder().request(c.request()).protocol(Protocol.HTTP_1_1).message("").code(if (to != null) 302 else if (all == null) 429 else if (start > 0) 206 else 200)
            .apply { if (to != null) header("Location", to) }.body(body.toResponseBody(null)).build()
    }.build(), spec) { room }

    // ------------------------------------------------------------------ files

    @Test fun aModelIsFetchedCheckedOpenedAndRemoved() {
        val f = files()
        assertFalse(f.here("big"))
        assertEquals((big.size + aar.size).toLong(), f.left("big"))
        assertThrows<PhoneUnavailable> { f.open("big") { _, _, _, _ -> Fake() } }
        val seen = mutableListOf<Double>()
        f.fetch("big") { seen += it }
        assertTrue(f.here("big") && seen == seen.sorted() && seen.last() == 1.0)
        assertFalse(File(tmp, "models/engine/libone.so").canWrite() && System.getProperty("user.name") != "root")
        f.open("big") { libs, model, cache, context ->
            assertEquals(listOf("libone.so"), libs.map { it.name })
            assertTrue(model.readBytes().contentEquals(big) && cache.isDirectory && context == 4096)
            File(cache, "written by the engine").writeText("x"); Fake()
        }.close()
        f.fetch("small")
        assertEquals(1, asked.count { "maven" in it }, "the engine is fetched once")
        assertTrue(f.delete("big") && f.here("small"))
        assertEquals(setOf("engine", "small"), File(tmp, "models").list()!!.toSet())
        assertTrue(f.delete("small"))
        assertFalse(File(tmp, "models").exists(), "the engine goes with the last model")
    }

    @Test fun aDownloadGoesOnWhereItStopped() {
        val f = files()
        cut = 100_000
        assertTrue("kept" in assertThrows<PhoneUnavailable> { f.fetch("big") }.message!!)
        cut = 0
        assertEquals(1.0 / 3, f.begun("big"), 0.001)
        assertFalse(f.here("big"))
        assertTrue("Stopped" in assertThrows<PhoneUnavailable> { f.fetch("big", { true }) }.message!!)
        assertEquals(1.0 / 3, f.begun("big"), 0.001)
        assertEquals(200_000L, f.left("big"))
        f.fetch("big")
        assertTrue("https://models.example/big 100000" in asked && f.here("big"))
        // A server that can't go on from the middle sends all of it again.
        f.delete("big"); cut = 100_000
        assertThrows<PhoneUnavailable> { f.fetch("big") }
        cut = 0; ranges = false
        f.fetch("big")
        assertTrue(f.here("big"))
    }

    @Test fun whatIsNotTheExpectedFileIsNeverUsed() {
        val f = files()
        web["https://models.example/big"] = big.copyOf().also { it[5] = 99 }
        assertTrue("not the ones" in assertThrows<PhoneUnavailable> { f.fetch("big") }.message!!)
        assertEquals(0.0, f.begun("big"))
        web["https://models.example/big"] = big + 1
        assertThrows<PhoneUnavailable> { f.fetch("big") }
        web["https://models.example/big"] = "http://models.example/plain".toByteArray()
        assertTrue("https" in assertThrows<PhoneUnavailable> { f.fetch("big") }.message!!)
        assertFalse(asked.any { it.startsWith("http://") })
        web.remove("https://models.example/big")
        assertTrue("busy" in assertThrows<PhoneUnavailable> { f.fetch("big") }.message!!)
        web["https://models.example/big"] = big
        f.fetch("big")
        File(tmp, "models/engine/libone.so").apply { setWritable(true); writeText("changed") }
        var started = 0
        assertTrue("changed" in assertThrows<PhoneUnavailable> { f.open("big") { _, _, _, _ -> started++; Fake() } }.message!!)
        assertTrue(started == 0 && !f.here("big"))
        room = 1000
        assertTrue("room" in assertThrows<PhoneUnavailable> { f.fetch("small") }.message!!)
        assertFalse(files("armeabi-v7a").supported)
    }

    @Test fun theListIsSound() {
        val m = PhoneModels(tmp, listOf("arm64-v8a"))
        assertTrue(m.supported && PhoneModels(tmp, listOf("x86_64")).supported)
        assertEquals(listOf(true, false), m.list.map { it.steps })
        for (e in real.list("models") + real.map("engine").list("libraries")) e.asMap()!!.let {
            assertTrue(it.str("url").startsWith("https://") && Regex("[0-9a-f]{64}").matches(it.str("sha256")) && "/main/" !in it.str("url")) }
        assertTrue(m.model("gemma-4-e2b")!!.fits(5_600_000_000) && !m.model("gemma-4-e2b")!!.fits(3_800_000_000))
    }

    // ------------------------------------------------------------------ in memory

    private class Fake(private val answers: MutableList<String> = mutableListOf(), private val slow: Boolean = false) : PhoneEngine {
        val asked = mutableListOf<Pair<String, String>>()
        var closed = false
        override fun reply(system: String, user: String, schema: String?, maxTokens: Int, stopped: () -> Boolean): PhoneEngine.Reply {
            check(!closed)
            asked += system to user
            while (slow) { if (stopped()) throw Cancelled(); Thread.sleep(5) }
            return PhoneEngine.Reply(answers.removeFirst(), 100)
        }
        override fun close() { closed = true }
    }

    private fun request(model: String) = ModelRequest(listOf(Message("system", "s"), Message("user", "u")), model)

    @Test fun itStaysInMemoryUntilItIsLetGo() {
        val f = files(); f.fetch("big"); f.fetch("small")
        val engines = mutableListOf<Fake>()
        var trouble = ""
        val p = PhoneProvider(f, { Fake(mutableListOf("a", "b")).also { engines += it } }) { _, _ -> trouble }
        assertEquals("a", p.complete(request("big")).text)
        assertEquals("b", p.complete(request("big")).text)
        assertEquals(1, engines.size)
        p.complete(request("small"))
        assertTrue(engines.size == 2 && engines[0].closed && !engines[1].closed)
        p.release()
        assertTrue(engines[1].closed)
        trouble = "The phone is too hot"
        assertEquals("The phone is too hot", assertThrows<BadRequest> { p.complete(request("big")) }.message)
        assertEquals(2, engines.size)
        trouble = ""; f.delete("big")
        assertTrue("isn't on this phone" in p.ready("big"))
    }

    @Test fun stopEndsAnAnswerAtOnce() {
        val f = files(); f.fetch("big")
        val e = Fake(slow = true)
        val p = PhoneProvider(f, { e })
        var said: Throwable? = null
        val t = thread { try { p.complete(request("big")) } catch (x: Throwable) { said = x } }
        while (e.asked.isEmpty()) Thread.sleep(5)
        p.leave()                              // also waits until it has let go
        t.join(2000)
        assertTrue(said is Cancelled && e.closed)
    }

    // ------------------------------------------------------------------ a task

    /** Settings with two switches; a tap turns one round. */
    private class Phone : Device {
        override val platform = "android"
        val did = mutableListOf<String>()
        var dark = false
        override fun observe() = Observation("android", 400, 800, listOf(
            Element(1, "switch", listOf(0.0, 0.0, 300.0, 40.0), name = "Dark theme", checked = dark),
            Element(2, "button", listOf(0.0, 60.0, 300.0, 90.0), name = "Delete all data"),
            Element(3, "text_field", listOf(0.0, 100.0, 300.0, 140.0), name = "Search", editable = true)), app = "Settings", windowTitle = "Display")
        override fun perform(action: Map<String, Any?>, points: Map<String, Point>): ActionResult {
            did += action.str("action")
            if (action["action"] == "tap" && points.values.first().second < 50) dark = !dark
            return ActionResult(true)
        }
    }

    private var why = ""

    private fun run(task: String, model: String, answers: List<String>, phone: Phone = Phone(), ui: Interaction = LoopTest.UI(), mode: String = "act",
                    user: Map<String, Any?> = emptyMap(), trouble: String = ""): Triple<TaskResult, Fake, AgentConfig> {
        val f = files(); f.fetch(model)
        val e = Fake(answers.toMutableList())
        val cfg = AgentConfig.load(user, keys = { "key-that-must-not-be-used" }).onPhone(f.model(model)!!)
        val specs = spec
        val router = Router(cfg, providers = mapOf(PhoneProvider.ID to PhoneProvider(f, { e }) { _, _ -> trouble }))
        val agent = Agent(cfg, phone, ui, router, settleS = 0.0, phoneSpec = specs)
        return Triple(agent.run(task, mode).also { r -> why = "${r.status} ${r.summary}: " + r.history.joinToString("\n") { it.line() } }, e, cfg)
    }

    @Test fun aQuestionIsAnsweredWithoutTouchingThePhone() {
        val phone = Phone()
        val (r, e, cfg) = run("What is the capital of France?", "small", listOf("""{"kind":"question"}""", "Paris."), phone)
        assertTrue(r.success && r.summary == "Paris." && phone.did.isEmpty() && r.usage.costUsd == 0.0)
        assertFalse("<screen>" in e.asked.joinToString { it.second }, "a question doesn't need the screen")
        assertTrue("Today is" in e.asked[1].first)
        assertEquals(listOf("phone:small"), cfg.roles.filterKeys { it != "stt" }.values.flatten())      // and nobody else is ever asked
    }

    @Test fun aSmallOneSaysItCannotWorkThePhone() {
        val phone = Phone()
        val (r, e) = run("Turn on dark theme", "small", listOf("""{"kind":"phone"}"""), phone)
        assertTrue(!r.success && "only answers questions" in r.summary && phone.did.isEmpty() && e.asked.size == 1)
    }

    @Test fun aStepAndThenItLooksWhetherItIsDone() {
        val phone = Phone()
        val ui = LoopTest.UI(ok = true)
        val (r, e) = run("Turn on dark theme", "big", listOf("""{"kind":"phone"}""", """{"do":"tap","n":1,"risk":"none"}""",
            """{"finished":true,"text":"Dark theme is on."}"""), phone, ui)
        assertTrue("Dark theme" in ui.approvals.single().first, "a setting needs a yes, whatever the model says")
        assertEquals(listOf("tap"), phone.did, why)
        assertTrue(phone.dark && r.success && r.summary.startsWith("Dark theme is on."), r.summary)
        assertTrue("(checked)" in e.asked.last().second && "Steps so far" in e.asked.last().second)
    }

    @Test fun itDoesNotDoTheSameStepTwice() {
        val phone = Phone()
        val again = """{"do":"tap","n":1,"risk":"none"}"""
        val (r, e) = run("Turn on dark theme", "big", listOf("""{"kind":"phone"}""", again, """{"finished":false,"text":"?"}""", again, again), phone, LoopTest.UI(ok = true))
        assertEquals(listOf("tap"), phone.did, why)
        assertTrue(!r.success && "how to go on" in r.summary)
        assertTrue("You already did this step: tap [1]" in e.asked.last().second)
    }

    @Test fun whatNeedsYourYesNeedsItHereToo() {
        val phone = Phone()
        val ui = LoopTest.UI(ok = false)
        // The model says it is harmless; the rules see "Delete all data".
        val (r) = run("Tidy up my phone", "big", listOf("""{"kind":"phone"}""", """{"do":"tap","n":2,"risk":"none"}""") +
            List(8) { if (it % 2 == 0) """{"finished":false,"text":"?"}""" else """{"do":"ask","text":"What now?"}""" }, phone, ui)
        assertEquals(emptyList(), phone.did)
        assertFalse(r.success)
    }

    @Test fun aHotPhoneSaysSoAndNobodyElseIsAsked() {
        val phone = Phone()
        val (r, e) = run("Turn on dark theme", "big", emptyList(), phone, trouble = "The phone is too hot to run it now. Let it cool down and try again.")
        assertEquals("The phone is too hot to run it now. Let it cool down and try again.", r.summary)
        assertTrue(!r.success && phone.did.isEmpty() && e.asked.isEmpty())
    }

    @Test fun nonsenseIsNoStep() {
        val phone = Phone()
        val (r) = run("Turn on dark theme", "big", listOf("""{"kind":"phone"}""") + List(6) { """{"do":"tap","n":77,"risk":"none"}""" }, phone, user = mapOf("limits" to mapOf("max_consecutive_failures" to 2L)))
        assertTrue(!r.success && phone.did.isEmpty())
    }

    @Test fun showMeOnlyPoints() {
        val phone = Phone()
        val ui = LoopTest.UI()
        val (r) = run("How do I turn on dark theme?", "big", listOf("""{"do":"tap","n":1,"risk":"none"}""", """{"finished":true,"text":"Tap the switch."}"""), phone, ui, "point")
        assertTrue(phone.did.isEmpty() && ui.points.single().second == "Tap “Dark theme”" && r.success)
    }

    @Test fun aLongScreenIsCutToWhatItCanRead() {
        val obs = Observation("android", 400, 800, (1..400).map { Element(it, "button", listOf(0.0, it.toDouble(), 300.0, it + 1.0), name = "एक लंबा नाम जो बहुत जगह लेता है $it") }, app = "x")
        val text = Prompts.phonePrompt(PromptContext("t", "android", obs, today = LocalDate.of(2026, 12, 31)), 2200, 8)
        assertTrue(text.length < 6000 && "[1] button" in text, "${text.length}")
    }

    /** What decides may come late. Before, everything after character 2,000 (1,500 for a step) was left out without a word (M5 of the audit). */
    @Test fun theEndOfALongRequestCounts() {
        val long = "Here is some background. ".repeat(110)
        val (r, e) = run("$long What is the capital of France? Answer in Hindi only.", "small", listOf("""{"kind":"question"}""", "पेरिस"))
        assertTrue(r.success && e.asked.size == 2 && e.asked.all { "Answer in Hindi only." in it.second }, why)
        val phone = Phone()
        val (_, s) = run("$long Turn on dark theme, but never touch Delete all data.", "big", listOf("""{"kind":"phone"}""", """{"do":"tap","n":1,"risk":"none"}""",
            """{"finished":true,"text":"Dark theme is on."}"""), phone, LoopTest.UI(ok = true))
        assertTrue(s.asked.size == 3 && s.asked.all { "never touch Delete all data" in it.second } && phone.dark, why)
        // And a crowded screen makes room for it, not the other way round.
        val obs = Observation("android", 400, 800, (1..90).map { Element(it, "button", listOf(0.0, it.toDouble(), 300.0, it + 1.0), name = "A button with a rather long name $it") }, app = "x")
        val text = Prompts.phonePrompt(PromptContext("$long LAST", "android", obs, steering = List(5) { "wish $it" }), 2200, 8, 3000.0)
        assertTrue("LAST" in text && (0..4).all { "wish $it" in text } && Prompts.tokens(text) <= 3000 && "[1] button" in text, "${Prompts.tokens(text)}")
    }

    @Test fun aRequestThatDoesNotFitIsNotCutButSaidSo() {
        for (model in listOf("small", "big")) {
            val phone = Phone()
            val (r, e) = run("x ".repeat(6000) + "but only on Sunday", model, emptyList(), phone)
            assertTrue(!r.success && "too long for the model on this phone" in r.summary && "characters shorter" in r.summary, r.summary)
            assertTrue(e.asked.isEmpty() && phone.did.isEmpty())
        }
    }

    /** With JESTER_TEST_LITERTLM (the engine for this computer) and JESTER_TEST_PHONE_MODEL (Gemma's file): real answers through Kotlin. */
    @Test fun theRealEngine() {
        val lib = System.getenv("JESTER_TEST_LITERTLM"); val file = System.getenv("JESTER_TEST_PHONE_MODEL")
        assumeTrue(lib != null && file != null)
        val cache = File(System.getenv("JESTER_TEST_PHONE_CACHE") ?: tmp.path)
        LiteRtLm(listOf(File(lib!!)), File(file!!), cache, 4096).use { e ->
            val m = PhoneModels(tmp, listOf("arm64-v8a")).model("gemma-4-e2b")!!
            fun next(task: String, phone: Phone, history: List<Step> = emptyList()) = Mini(real, m) { s, u, schema, most ->
                val t = System.nanoTime()
                e.reply(s, u, schema, most) { false }.also { println("${(System.nanoTime() - t) / 1_000_000} ms, ${it.tokens} tokens: ${it.text}") }.text
            }.next(PromptContext(task, "android", phone.observe(), history), history.isEmpty())
            assertTrue("Paris" in next("What is the capital of France?", Phone()).str("summary"))
            val phone = Phone()
            val tap = next("Turn on dark theme", phone)
            assertEquals("Tap “Dark theme”", tap["reason"])
            phone.dark = true
            assertEquals("done", next("Turn on dark theme", phone, listOf(Step(tap, "ok")))["action"])
            var asked = 0
            assertThrows<Cancelled> { e.reply("Write a long story.", "About a cat.", null, 900) { ++asked > 20 } }
            assertTrue("Paris" in e.reply("Answer briefly.", "Capital of France?", null, 50) { false }.text, "it still answers after a stop")
        }
    }

    /** The same variables, for either model: is a request something to say or something to do? One mistaken for a question would only be talked about. */
    @Test fun theRealModelsTellQuestionsFromTasks() {
        val lib = System.getenv("JESTER_TEST_LITERTLM"); val file = System.getenv("JESTER_TEST_PHONE_MODEL"); assumeTrue(lib != null && file != null)
        LiteRtLm(listOf(File(lib!!)), File(file!!), tmp, 4096).use { e ->
            val sys = real.map("prompts").str("sort"); val sch = Json.write(real.map("schemas")["sort"])
            val wrong = listOf("Turn on dark theme" to "phone", "What is the capital of France?" to "question", "Set a timer for 5 minutes" to "phone", "Open YouTube" to "phone",
                "Send Mum a message that I am late" to "phone", "How many metres are in a mile?" to "question", "Translate good morning into Hindi" to "question", "Call Rahul" to "phone",
                "Write a short birthday wish for my sister" to "question", "Turn off Wi-Fi" to "phone", "Why is the sky blue?" to "question", "Delete my last photo" to "phone",
                "फ्लैशलाइट चालू करो" to "phone", "भारत की राजधानी क्या है?" to "question", "Order a pizza" to "phone", "What is on my screen?" to "phone", "Lock the phone" to "phone", "Make the text bigger" to "phone").filter { (t, w) ->
                Parse.firstObject(e.reply(sys, t, sch, 30) { false }.text) { true }?.get("kind") != w }
            println("wrong: $wrong")
            assertTrue(wrong.size <= 3 && wrong.count { it.second == "phone" } <= 1, "$wrong")
        }
    }
}
