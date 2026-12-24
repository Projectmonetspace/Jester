package dev.jester.agent

import dev.jester.agent.LocalEars.Heard
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.DynamicTest
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.TestFactory
import org.junit.jupiter.api.assertThrows
import org.junit.jupiter.api.io.TempDir
import java.io.ByteArrayOutputStream
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The on-device wake word: the same words and rules as the desktop (core/tests/test_wake.py), by the shared fixture. */
class WakeTest {
    private val cases = Spec.loadJson("fixtures/wake.json")

    private class Guesses(vararg said: List<Any?>, val heard: List<Pair<String, Double>> = emptyList()) : WakeEngine {
        private val said = said.toMutableList()
        override fun knows(word: String) = word != "sahayak"
        override fun recognizer(phrases: Collection<String>, guesses: Int): Any = guesses
        override fun words(rec: Any, pcm: ByteArray) = heard
        override fun guesses(rec: Any, pcm: ByteArray) = (if (said.isEmpty()) emptyList() else said.removeAt(0))
            .map { it.asList()!!.let { (t, c) -> "$t" to (c as Number).toDouble() } }
        override fun free(rec: Any) {}
        override fun close() {}
    }

    @TestFactory fun whatASentenceWas() = cases.list("heard").map { it.asMap()!! }.map { c ->
        DynamicTest.dynamicTest(c.str("said").ifEmpty { "nothing" }) {
            val words = c.str("said").split(" ").filter { it.isNotEmpty() }.mapIndexed { i, w -> w to i * 0.5 }
            assertEquals(Heard(c.str("kind"), c.num("start")!!, c["named"] == true), LocalEars.decide(words))
        }
    }

    @TestFactory fun aSentenceThatIsStillGoingOn() = cases.list("begins").map { it.asMap()!! }.map { c ->
        DynamicTest.dynamicTest(c.str("said").ifEmpty { "nothing" }) {
            val said = c.str("said").split(" ").filter { it.isNotEmpty() }.mapIndexed { i, w -> w to i * 0.5 }
            val ears = LocalEars(engine = Guesses(heard = said))
            assertEquals(c["called"] == true, ears.spot(ByteArray(2)))
            ears.close()
            assertFalse(ears.spot(ByteArray(2)))
        }
    }

    @TestFactory fun aShortStop() = cases.list("short_stop").map { it.asMap()!! }.map { c ->
        DynamicTest.dynamicTest(c.str("name")) {
            val ears = LocalEars(engine = Guesses(c.list("en")), hindi = if (c["hindi"] == true) Guesses(c.list("hi"), c.list("twice")) else null)
            assertEquals(c["stop"] == true, ears.hear(Segmenter.tone(c.num("seconds")!!, 1)).kind == "stop")
        }
    }

    @TestFactory fun jesterStop() = cases.list("named_stop").map { it.asMap()!! }.map { c ->
        DynamicTest.dynamicTest(c.str("name")) {
            val said = c.str("said").split(" ").mapIndexed { i, w -> w to i * 0.5 }
            val heard = LocalEars(engine = Guesses(c.list("en"), heard = said)).hear(Segmenter.tone(c.num("seconds")!!, 1))
            assertEquals(c.str("kind") to true, heard.kind to heard.named)
        }
    }

    @Test fun aWordTheEngineDoesNotKnowIsRefused() {
        assertThrows<WakeUnavailable> { LocalEars("Sahayak", Guesses()) }
    }

    @Test fun aNameTheSpeechModelSpellsItsOwnWay() {
        assertEquals("open Chrome", Wake.stripCalled("Jessta, open Chrome"))
        assertEquals("open Chrome", Wake.stripCalled("Hey Jasper, open Chrome"))
        assertEquals("open Chrome", Wake.stripCalled("open Chrome"))
        assertEquals(0.6667, Wake.alike("jessta", "jester"), 0.001)       // what Python's difflib says
    }

    // ------------------------------------------------------------------ what is sent, counted in web requests

    private val server = MockWebServer()
    @Volatile private var reply = ""

    @BeforeEach fun up() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest) = MockResponse().setBody("""{"text":"$reply"}""")
        }
        server.start()
    }

    @AfterEach fun down() = server.shutdown()

    private class Said(vararg heard: Any) : Ears {
        private val todo = heard.toMutableList()
        override fun hear(pcm: ByteArray): Heard {
            val h = if (todo.isEmpty()) Heard("") else todo.removeAt(0)
            return if (h is Throwable) throw h else h as Heard
        }
        override fun close() {}
    }

    /** A phone in a room: what the listening service does with the microphone, without the microphone. */
    private inner class Room(vararg heard: Any, val again: () -> Ears = { Said(RuntimeException("boom")) }) {
        var now = 1000.0
        var running = false
        var waiting = false
        val rules = HandsFreeRules("jester", 20.0, { now }, { waiting }, { running })
        private val cfg = AgentConfig.load(mapOf("providers" to mapOf("groq" to mapOf("base_url" to server.url("/v1").toString()))),
            keys = { if (it == "GROQ_API_KEY") "gsk_abcdefghijklmnop" else null })
        val ears = PrivateListener(PrivateGate(Said(*heard), rules, { running }) { again() }, rules, CloudSpeech(cfg))
        private val seg = Segmenter()

        private fun play(pcm: ByteArray): HandsFreeRules.Heard {
            var began: PrivateGate.Began? = null
            for (b in pcm.toList().chunked(960)) {
                val was = seg.speaking
                val sentence = seg.feed(b.toByteArray())
                if (!was && seg.speaking) began = ears.begin()
                if (sentence != null) return ears.hear(sentence, began)
                if (was && !seg.speaking) return seg.short?.let { ears.hear(it, null) } ?: HandsFreeRules.Heard("noise")
            }
            error("no sentence")
        }

        fun say(text: String = ""): HandsFreeRules.Heard { reply = text; return play(Segmenter.tone(0.6, 40) + Segmenter.tone(0.8, 4000) + Segmenter.tone(1.0, 40)) }
        fun quick() = play(Segmenter.tone(0.6, 0) + Segmenter.tone(0.2, 4000) + Segmenter.tone(1.0, 0))
    }

    private val call = Heard("wake", 0.0, true)
    private val sent get() = server.requestCount

    @Test fun beforeTheWakeWordNoRequestAtAll() {
        val r = Room()
        repeat(4) { assertEquals("private", r.say("we are having pasta").kind) }
        assertEquals("private", r.quick().kind)
        assertEquals(0, sent)
    }

    @Test fun whileYouStillSpeakItOnlyLooksAndNeverSends() {
        var looks = mutableListOf<Int>()
        class Early(val named: List<Boolean>) : Ears {
            override fun hear(pcm: ByteArray) = Heard("")
            override fun spot(pcm: ByteArray): Boolean { looks.add(pcm.size); return named.getOrNull(looks.size - 1) ?: throw RuntimeException("boom") }
            override fun close() {}
        }
        fun speak(named: List<Boolean>, free: Boolean = false): Int {
            looks = mutableListOf()
            val r = Room()
            r.waiting = free
            val ears = PrivateListener(PrivateGate(Early(named), r.rules, { false }) { error("no") }, r.rules, CloudSpeech(AgentConfig.load(emptyMap())))
            val seg = Segmenter()
            var called = 0
            for (b in (Segmenter.tone(0.6, 40) + Segmenter.tone(2.6, 4000)).toList().chunked(960)) {
                val was = seg.speaking
                seg.feed(b.toByteArray())
                if (!was && seg.speaking) ears.begin()
                if (seg.speaking && ears.called(seg)) called++
            }
            return called
        }
        assertEquals(1 to 2, speak(listOf(false, true)) to looks.size)
        assertEquals(0 to 3, speak(listOf(false, false, false, true)) to looks.size)
        assertEquals(0 to 1, speak(emptyList()) to looks.size)                  // it broke: the end of the sentence decides
        assertEquals(0 to 0, speak(listOf(true), free = true) to looks.size)    // no wake word needed: you already see "Listening…"
        assertEquals(0, sent)
    }

    @Test fun itsNameEndsItsVoiceAndOnlyWhatFollowsIsYourSentence() {
        val given = mutableListOf<Int>(); val looks = mutableListOf<Int>()
        fun speak(saying: String, at: Double?): Pair<Int, Int> {
            given.clear(); looks.clear()
            val r = Room()
            val over = object : Ears {
                override fun hear(pcm: ByteArray): Heard { given.add(pcm.size); return Heard("wake", 0.0, true) }
                override fun within(pcm: ByteArray): Double? { looks.add(pcm.size); return at.takeIf { looks.size >= 3 } }
                override fun close() {}
            }
            val ears = PrivateListener(PrivateGate(over, r.rules, { false }) { error("no") }, r.rules, CloudSpeech(AgentConfig.load(emptyMap())))
            val seg = Segmenter()
            var called = 0; var kept = 0
            for (b in (Segmenter.tone(0.6, 40) + Segmenter.tone(3.0, 4000) + Segmenter.tone(1.0, 40)).toList().chunked(960)) {
                val sentence = seg.feed(b.toByteArray())
                if (seg.speaking && called == 0 && ears.calledOver(seg, saying)) { called++; kept = seg.size }
                if (sentence != null) return called to sentence.size
            }
            return called to kept
        }
        val alarm = "Your alarm is set for seven thirty."
        val (called, size) = speak(alarm, 0.5)
        assertEquals(1, called); assertEquals(3, looks.size); assertTrue(looks.max() <= 41_700)
        assertTrue(size / 32000.0 in 2.4..3.6, "$size")                           // of about 4 seconds
        assertEquals(0, speak(alarm, null).first); assertTrue(looks.size > 5)
        assertEquals(0, speak("Say Jester, and what you want.", 0.5).first); assertEquals(0, looks.size)
    }

    @Test fun aNameHeardUnderItsVoiceCountsAlsoWithItsLastWordsInFront() {
        val r = Room()
        val gate = PrivateGate(Said(Heard(""), Heard("")), r.rules, { false }) { error("no") }
        assertEquals(PrivateGate.Answer.Stay, gate.check(ByteArray(32000), gate.begin()))
        assertTrue((gate.check(ByteArray(32000), gate.begin(over = true)) as PrivateGate.Answer.Send).named)
    }

    @Test fun itsNameAnywhereUnderItsOwnVoice() {
        for ((said, at) in listOf("[unk] set for seven jester open" to 2.0, "jester" to 0.0, "your tester is here" to null, "" to null)) {
            val ears = LocalEars(engine = Guesses(heard = said.split(" ").filter { it.isNotEmpty() }.mapIndexed { i, w -> w to i * 0.5 }))
            assertEquals(at, ears.within(ByteArray(0)))
            ears.close()
            assertNull(ears.within(ByteArray(0)))
        }
    }

    @Test fun aFalseWakeSendsThatOneSentenceAndNothingAfterIt() {
        val r = Room(call)
        assertEquals("ignored", r.say("he said yes to her offer").kind)
        assertEquals(1, sent)
        repeat(3) { assertEquals("private", r.say("and then they left").kind) }
        assertEquals(1, sent)
        assertFalse(r.rules.listeningFreely())
    }

    @Test fun talkRightAfterAFalseWakeStaysHereToo() {
        val r = Room(call)
        val gate = PrivateGate(Said(call), r.rules, { false }) { error("no") }
        val one = gate.check(ByteArray(32000), gate.begin()) as PrivateGate.Answer.Send
        r.now += 1
        val two = gate.begin()                                  // begun while the speech model was still answering
        assertTrue(two.free)
        gate.answered(one, "ignored")
        assertEquals(PrivateGate.Answer.Stay, gate.check(ByteArray(32000), two))
    }

    @Test fun followUpTimeSendsEachSentenceUntilItIsOver() {
        val r = Room(call)
        assertEquals("open my email", r.say("Jester, open my email").text)
        assertEquals("command", r.say("and read the first one").kind)
        r.now += 19
        assertEquals("command", r.say("the second too").kind)
        assertEquals(3, sent)
        r.now += 21
        assertEquals("private", r.say("dinner is ready").kind)
        assertEquals(3, sent)
    }

    @Test fun whileATaskRunsOnlyWhatFollowsTheWakeWordIsSent() {
        val r = Room(Heard(""), Heard("stop"), Heard("stop"), call)
        r.running = true
        assertEquals("private", r.say("people talking").kind)
        assertEquals("stop", r.say().kind)
        assertEquals("stop", r.quick().kind)
        assertEquals(0, sent)
        assertEquals("use the other account", r.say("Jester, use the other account").text)
        assertEquals(1, sent)
    }

    @Test fun aStopInTheFollowUpTimeIsNotSentAndEndsIt() {
        val r = Room(Heard("stop"))
        r.running = true
        r.rules.openWindow()
        assertEquals("stop", r.say().kind)
        assertEquals("private", r.say().kind)
        assertEquals(0, sent)
    }

    @Test fun whenTheDetectorCrashesNothingIsSentAndASecondCrashTurnsItOff() {
        for (waiting in listOf(false, true)) {
            val r = Room(RuntimeException("boom"))
            r.waiting = waiting                                 // also in the follow-up time: it could have been a "stop"
            assertEquals("private", r.say("anything").kind)
            assertEquals("broken", r.say("anything").kind)
        }
        assertEquals(0, sent)
    }

    @Test fun afterOneCrashTheNewDetectorGoesOn() {
        lateinit var r: Room
        r = Room(UnsatisfiedLinkError("boom"), again = { Said(Heard(""), call) })
        assertEquals("private", r.say("anything").kind)
        assertEquals("private", r.say("anything").kind)
        assertEquals(0, sent)
        assertEquals("open my email", r.say("Jester, open my email").text)
        assertEquals(1, sent)
    }

    // ------------------------------------------------------------------ the files

    @TempDir lateinit var tmp: File

    private fun sha(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    private fun zip(vararg files: Pair<String, ByteArray>) = ByteArrayOutputStream().also { o ->
        ZipOutputStream(o).use { z -> for ((n, b) in files) { z.putNextEntry(ZipEntry(n)); z.write(b); z.closeEntry() } }
    }.toByteArray()

    private fun fst(vararg words: String): ByteArray {
        val b = ByteBuffer.allocate(4096).order(ByteOrder.LITTLE_ENDIAN)
        fun s(t: String) { b.putInt(t.length); b.put(t.toByteArray()) }
        b.putInt(2125659606); s("ngram"); s("standard"); b.putInt(4).putInt(3).putLong(0).putLong(0).putLong(0).putLong(0)
        b.putInt(2125658996); s("words"); b.putLong(words.size.toLong()).putLong(words.size.toLong())
        words.forEachIndexed { i, w -> s(w); b.putLong(i.toLong()) }
        return b.array().copyOf(b.position()) + "the graph itself".toByteArray()
    }

    private val so = "a library".toByteArray()
    private val aar = zip("jni/arm64-v8a/libvosk.so" to so, "classes.jar" to ByteArray(3))
    private val model = zip("m/am/final.mdl" to "am".toByteArray(), "m/graph/Gr.fst" to fst("a", "jester"), "m/../../evil" to ByteArray(1))
    private val web = mutableMapOf("https://maven.example/v.aar" to aar, "https://model.example/m.zip" to model)
    private val asked = mutableListOf<String>()

    private val spec: Map<String, Any?> by lazy {
        val ready = File(tmp, "ready")
        WakeFiles.unpack(File(tmp, "m.zip").apply { writeBytes(model) }, ready, "m", listOf("am/final.mdl", "graph/Gr.fst", "graph/words.txt"))
        assertEquals("a 0\njester 1\n", File(ready, "graph/words.txt").readText())
        val files = listOf("am/final.mdl", "graph/Gr.fst", "graph/words.txt").associateWith { sha(File(ready, it).readBytes()) }
        fun m(folder: String) = mapOf("name" to "m", "folder" to folder, "url" to "https://model.example/m.zip", "bytes" to model.size, "sha256" to sha(model), "files" to files)
        mapOf("models" to mapOf("en" to m("wake-model"), "hi" to m("wake-model-hindi")),
            "android_library" to mapOf("url" to "https://maven.example/v.aar", "mirror" to "https://mirror.example/v.aar", "bytes" to aar.size,
                "sha256" to sha(aar), "files" to mapOf("arm64-v8a" to sha(so))))
    }

    /** The internet, as [web] has it: a value that is text is where a redirect points. */
    private fun files() = WakeFiles(File(tmp, "wake"), listOf("arm64-v8a", "armeabi-v7a"), OkHttpClient.Builder().addInterceptor { c ->
        val url = c.request().url.toString()
        asked += url
        val body = web[url]
        val to = body?.toString(Charsets.UTF_8)?.takeIf { it.startsWith("http") }
        Response.Builder().request(c.request()).protocol(Protocol.HTTP_1_1).message("").code(if (to != null) 302 else if (body == null) 503 else 200)
            .apply { if (to != null) header("Location", to) }.body((body ?: ByteArray(0)).toResponseBody("application/zip".toMediaType())).build()
    }.build(), spec)

    private val open = { _: File, _: File -> Guesses() as WakeEngine }

    @Test fun theDetectorIsFetchedCheckedAndOpened() {
        val f = files()
        assertFalse(f.here())
        assertThrows<WakeUnavailable> { f.open("jester", false, engine = open) }
        val seen = mutableListOf<Double>()
        f.fetch(false) { seen += it }
        assertTrue(f.here() && !f.here(true) && seen.last() == 1.0 && seen == seen.sorted())
        assertFalse(File(tmp, "wake/libvosk.so").canWrite() && System.getProperty("user.name") != "root")
        f.fetch(true)
        assertTrue(f.here(true))
        f.open("jester", true, engine = open).close()
        assertEquals(setOf("libvosk.so", "wake-model", "wake-model-hindi"), File(tmp, "wake").list()!!.toSet())
        f.delete()
        assertFalse(f.here())
    }

    @Test fun aChangedOrFailedDownloadLeavesNothing() {
        val f = files()
        for ((url, bad) in listOf("https://maven.example/v.aar" to aar.copyOf().also { it[40] = 1 }, "https://maven.example/v.aar" to aar + 0,
                "https://maven.example/v.aar" to aar.copyOf(20), "https://model.example/m.zip" to model.copyOf().also { it[40] = 1 })) {
            val good = web[url]!!
            web[url] = bad
            assertThrows<WakeUnavailable> { f.fetch(false) }
            assertFalse(f.here(), "loaded a changed file")
            assertFalse(File(tmp, "wake/new").exists())
            web[url] = good
        }
        web.remove("https://model.example/m.zip")
        assertTrue("failed" in assertThrows<WakeUnavailable> { f.fetch(false) }.message!!)
    }

    @Test fun onlyHttpsAlsoAfterARedirect() {
        val f = files()
        web["https://maven.example/v.aar"] = "http://maven.example/v.aar".toByteArray()
        web["http://maven.example/v.aar"] = aar
        assertTrue("https" in assertThrows<WakeUnavailable> { f.fetch(false) }.message!!)
        assertFalse(asked.any { it.startsWith("http://") })
        web["https://maven.example/v.aar"] = "https://cdn.example/v.aar".toByteArray()
        web["https://cdn.example/v.aar"] = aar
        f.fetch(false)
        assertTrue(f.here())
    }

    @Test fun aServerThatDoesNotAnswerMeansTheMirror() {
        web["https://mirror.example/v.aar"] = web.remove("https://maven.example/v.aar")!!
        files().fetch(false)
        assertTrue(asked.any { "mirror" in it } && files().here())
    }

    @Test fun aFileChangedLaterIsNeverLoaded() {
        var loaded = 0
        val f = files()
        for (which in listOf("libvosk.so", "wake-model/graph/words.txt")) {
            f.fetch(false)
            File(tmp, "wake/$which").apply { setWritable(true); writeBytes("x".toByteArray()) }
            assertTrue("changed" in assertThrows<WakeUnavailable> { f.open("jester", false) { _, _ -> loaded++; Guesses() } }.message!!)
            assertFalse(f.here())
        }
        f.fetch(false); f.fetch(true)
        File(tmp, "wake/wake-model-hindi/am/final.mdl").writeText("x")
        assertThrows<WakeUnavailable> { f.open("jester", true) { _, _ -> loaded++; Guesses() } }
        assertTrue(f.here() && !f.here(true) && loaded == 0)
    }

    // ------------------------------------------------------------------ the real engine

    /** With JESTER_TEST_VOSK (a libvosk for this computer) and JESTER_TEST_WAKE_MODEL: the desktop's recordings, through Kotlin. */
    @Test fun theRealEngineOnRecordings() {
        val lib = System.getenv("JESTER_TEST_VOSK"); val model = System.getenv("JESTER_TEST_WAKE_MODEL"); val data = System.getenv("JESTER_TEST_WAVS")
        assumeTrue(lib != null && model != null && data != null)
        val hindi = System.getenv("JESTER_TEST_WAKE_MODEL_HINDI")?.let { Vosk(File(lib!!), File(it)) }
        LocalEars("jester", Vosk(File(lib!!), File(model!!)), hindi).use { ears ->
            assertEquals(listOf("wake", "stop", ""), listOf("wake", "stop", "talk").map {
                ears.hear(File(data!!, "$it.wav").readBytes().drop(44).toByteArray()).kind })
            assertTrue(ears.spot(File(data!!, "wake.wav").readBytes().copyOfRange(44, 44 + 44_800)))      // while you still speak
        }
        val engine = Vosk(File(lib), File(model))
        val rec = engine.recognizer(listOf("jester", "hey jester"))
        val pcm = File(data!!, "wake.wav").readBytes().drop(44).toByteArray()
        val times = List(3) { engine.words(rec, pcm).first().second }
        assertTrue(times.max() < 1.5 && times.max() - times.min() < 0.3, "$times")     // counted from this sentence, not from the first one ever
        engine.free(rec); engine.close()
    }
}
