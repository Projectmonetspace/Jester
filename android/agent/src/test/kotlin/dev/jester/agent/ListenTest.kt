package dev.jester.agent

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Hands-free voice: the same rules as the desktop (desktop/tests/test_listen.py, core/tests/test_voice.py). */
class ListenTest {
    private fun blocks(pcm: ByteArray, block: Int = 960): List<ByteArray> = pcm.toList().chunked(block).map { it.toByteArray() }
    private fun sentence(speechS: Double = 0.8, amp: Int = 4000) =
        Segmenter.tone(0.6, 40) + Segmenter.tone(speechS, amp) + Segmenter.tone(1.0, 40)

    /** Talking: loud syllables with soft gaps between them (real speech rises and falls). */
    private fun speech(seconds: Double, amp: Int = 4000): ByteArray {
        var out = ByteArray(0)
        while (out.size / 2.0 / 16000 < seconds) out += Segmenter.tone(0.15, amp) + Segmenter.tone(0.09, amp / 8)
        return out
    }

    // ------------------------------------------------------------------ Segmenter

    @Test fun findsOneSentenceWithALittleLeadIn() {
        val seg = Segmenter(pauseS = 0.7)
        val got = blocks(sentence()).mapNotNull { seg.feed(it) }
        assertEquals(1, got.size)
        val secs = got[0].size / 2.0 / 16000
        assertTrue(secs in 0.8..(0.8 + 0.3 + 0.75 + 0.06), "$secs")
        assertFalse(seg.speaking)
    }

    @Test fun ignoresClicksAndHearsAQuietVoice() {
        val seg = Segmenter()
        val click = Segmenter.tone(0.6, 40) + Segmenter.tone(0.09, 6000) + Segmenter.tone(1.0, 40)
        assertTrue(blocks(click).mapNotNull { seg.feed(it) }.isEmpty())
        val quiet = Segmenter.tone(0.6, 30) + Segmenter.tone(1.0, 500) + Segmenter.tone(1.0, 30)
        assertEquals(1, blocks(quiet).mapNotNull { seg.feed(it) }.size)
    }

    @Test fun cutsVeryLongSpeech() {
        val seg = Segmenter(maxS = 2.0)
        assertTrue(blocks(Segmenter.tone(0.3, 40) + speech(5.0)).mapNotNull { seg.feed(it) }.size >= 2)
    }

    @Test fun aSteadyHumIsNotSentAndBecomesTheBackground() {
        val seg = Segmenter(maxS = 3.0)
        assertTrue(blocks(Segmenter.tone(0.3, 40) + Segmenter.tone(8.0, 1500)).mapNotNull { seg.feed(it) }.isEmpty())
        assertTrue(seg.dropped >= 1 && seg.threshold() > 1000)
        assertEquals(1, blocks(speech(1.2, 9000) + Segmenter.tone(1.0, 1500)).mapNotNull { seg.feed(it) }.size)
    }

    @Test fun keepsEveryBlockEvenWhenTheCallerReusesOneBuffer() {
        // The phone reads the microphone into one buffer over and over: the sentence must hold each block, not the last one.
        val seg = Segmenter()
        val pcm = Segmenter.tone(0.6, 40) + speech(1.0, 4000) + Segmenter.tone(1.0, 40)
        for (i in 0 until pcm.size / 960) { pcm[i * 960] = (i and 0xFF).toByte(); pcm[i * 960 + 1] = 0 } // tell blocks apart
        val buf = ByteArray(960)
        var got: ByteArray? = null
        for (block in blocks(pcm)) { block.copyInto(buf); seg.feed(buf, block.size)?.let { got = it } }
        val out = got!!
        val distinct = out.toList().chunked(960).map { it.hashCode() }.toSet().size
        assertTrue(distinct > out.size / 960 / 2, "only $distinct different blocks in ${out.size / 960}")
    }

    @Test fun aQuietRecordingIsMadeLouderBeforeItIsSent() {
        val quiet = Segmenter.tone(0.5, 800)
        val out = CloudSpeech.normalize(quiet)
        assertTrue(Segmenter.rms(out) > Segmenter.rms(quiet) * 7)
        val loud = Segmenter.tone(0.5, 20000)
        assertTrue(CloudSpeech.normalize(loud).contentEquals(loud))   // already loud: untouched
    }

    @Test fun feedHonoursAPartlyFilledBuffer() {
        val seg = Segmenter()
        val buf = ByteArray(1920)
        Segmenter.tone(0.03, 4000).copyInto(buf)
        seg.feed(buf, 960)
        assertTrue(seg.level > 0.3)
    }

    // ------------------------------------------------------------------ wake word and phrases

    @Test fun wakeWordVariants() {
        assertEquals("open Chrome", Wake.strip("Hey Jester, open Chrome"))
        assertEquals("open my mail", Wake.strip("okay jestor open my mail"))
        assertEquals("Play music.", Wake.strip("Chester. Play music."))
        assertEquals("open YouTube", Wake.strip("open YouTube, Jester."))
        assertEquals("youtube kholo", Wake.strip("जेस्टर youtube kholo"))
        assertEquals("", Wake.strip("Jester")); assertEquals("", Wake.strip("hey jester!"))
        assertNull(Wake.strip("the court jester was funny"))
        assertNull(Wake.strip("open chrome"))
        assertEquals("open chrome", Wake.strip("open chrome", ""))
    }

    @Test fun sleepDismissAndStopPhrases() {
        assertTrue(Wake.isSleep("Stop listening.") && Wake.isSleep("mic off") && Wake.isSleep("sunna band karo"))
        assertFalse(Wake.isSleep("stop the music"))
        assertTrue(Wake.isDismiss("Thanks!") && Wake.isDismiss("okay thank you Jester") && Wake.isDismiss("that's all"))
        assertFalse(Wake.isDismiss("thanks, now open my email"))
        assertTrue(Wake.isStop("stop") && Wake.isStop("ruko") && Wake.isStop("stop everything") && Wake.isStop("No!"))
        assertFalse(Wake.isStop("stop the video and open my email"))
    }

    // ------------------------------------------------------------------ which sentences count

    private fun rules(engaged: Boolean = false, busy: Boolean = false, wake: String = "jester", now: DoubleArray = doubleArrayOf(100.0)) =
        HandsFreeRules(wake, 10.0, clock = { now[0] }, engaged = { engaged }, busy = { busy }, clear = { it == "open YouTube" })

    @Test fun awayItWaitsForTheWakeWord() {
        val r = rules()
        assertEquals("ignored", r.hear("so what are we having for dinner").kind)
        assertEquals(HandsFreeRules.Heard("command", "open my email"), r.hear("Hey Jester, open my email"))
        assertEquals(HandsFreeRules.Heard("command", "play some music"), r.hear("play some music, Jester"))
    }

    @Test fun aFollowUpNeedsNoWakeWordForAFewSeconds() {
        val now = doubleArrayOf(100.0)
        val r = rules(now = now)
        r.hear("Jester open chrome")
        now[0] += 5
        assertEquals("command", r.hear("and search for flights to Goa").kind)
        now[0] += 11
        assertEquals("ignored", r.hear("this is the TV talking").kind)
    }

    @Test fun aClearOrderNeedsNoWakeWordWhileATaskRuns() {
        assertEquals(HandsFreeRules.Heard("command", "open YouTube"), rules(busy = true).hear("open YouTube"))
        assertEquals("ignored", rules(busy = true).hear("open the door").kind)
        assertEquals("ignored", rules().hear("open YouTube").kind)            // nothing runs: it waits for its name as before
    }

    @Test fun waitingPillAndWakeAlone() {
        assertEquals("command", rules(engaged = true).hear("open the downloads folder").kind)
        val now = doubleArrayOf(100.0)
        val r = rules(now = now)
        assertEquals("wake", r.hear("Hey Jester.").kind)
        now[0] += 3
        assertEquals("command", r.hear("what's the weather").kind)
    }

    @Test fun aBareStopAlwaysWorksWhileATaskRuns() {
        val r = rules(busy = true)
        assertEquals(HandsFreeRules.Heard("stop", "stop"), r.hear("stop"))
        assertEquals("stop", r.hear("ruko").kind)
        assertEquals("ignored", r.hear("stop the video and open my email please").kind)
    }

    @Test fun targetedStopKeepsItsSubjectWhileBusy() {
        val r = rules(busy = true)
        for (s in listOf("stop task two", "stop orchestrator", "cancel swarm", "stop the background task", "stop everything"))
            assertEquals(HandsFreeRules.Heard("command", s), r.hear("Jester, $s"))
    }

    @Test fun stopAnywhereInAShortSentenceStopsTheTask() {
        val r = rules(busy = true)
        for (said in listOf("Jester stop", "no no wait", "arre ruko yaar", "Jester, that's wrong, stop it", "band karo", "रुको"))
            assertEquals(HandsFreeRules.Heard("stop", "stop"), r.hear(said), said)
        assertEquals("ignored", rules(busy = false).hear("no no wait").kind)
    }

    @Test fun wakeWordAfterOtherSoundCounts() {
        assertEquals("pause the video", Wake.strip("la la la. Hey Jester, pause the video"))
        assertNull(Wake.strip("so what are we having for dinner"))
        assertEquals("open notepad", Wake.strip("Hey Jester open notepad"))
    }

    @Test fun madeUpTranscriptsAreDropped() {
        val r = rules(engaged = true)
        assertEquals("suspicious", r.hear("Thanks for watching!", 2.0).kind)
        assertEquals("suspicious", r.hear("Jester set an alarm Jester set an alarm Jester set an alarm Jester set an alarm", 1.0).kind)
        assertEquals("suspicious", r.hear("open open open open open", 2.0).kind)
        assertEquals("empty", r.hear("NONE").kind)
        assertEquals("", CloudSpeech.clean("(no speech)"))
        assertEquals("command", r.hear("open notepad", 1.2).kind)
        assertFalse(CloudSpeech.PROMPT.contains("command", ignoreCase = true))
    }

    @Test fun holdWaitsUntilReleaseOrStop() {
        val c = AgentControl()
        c.waitHold()
        c.hold(5.0); assertTrue(c.held)
        Thread { Thread.sleep(100); c.release() }.start()
        val t0 = System.nanoTime(); c.waitHold()
        assertTrue((System.nanoTime() - t0) / 1e9 < 2.0 && !c.held)
        c.hold(5.0)
        Thread { Thread.sleep(100); c.stop() }.start()
        c.waitHold(); assertTrue(c.stopped)
    }

    @Test fun stopListeningThanksNoiseAndNoWakeWord() {
        val r = rules(engaged = true)
        assertEquals("dismiss", r.hear("thanks").kind)
        assertEquals("sleep", r.hear("Jester, stop listening").kind)
        assertEquals("command", rules(engaged = true, busy = true).hear("thanks").kind) // mid-task: just a remark
        assertEquals("empty", r.hear(" ... ").kind)
        assertEquals("command", rules(wake = "").hear("open notepad").kind)
    }

    // ------------------------------------------------------------------ cloud speech

    private lateinit var server: MockWebServer
    @BeforeEach fun up() { server = MockWebServer(); server.start(); Reasoning.reset() }
    @AfterEach fun down() { server.shutdown() }

    private fun cfg(keys: Map<String, String>) = AgentConfig.load(mapOf("providers" to mapOf(
        "openrouter" to mapOf("base_url" to server.url("/v1").toString()),
        "groq" to mapOf("base_url" to server.url("/v1").toString()))), keys = { keys[it] })

    private fun chat(text: String) = MockResponse().setResponseCode(200).setBody(Json.write(mapOf("choices" to listOf(mapOf("message" to mapOf("content" to text))))))

    @Test fun openRouterSendsWavAndAsksASecondModelWhenTheFirstHearsNothing() {
        server.enqueue(chat("")); server.enqueue(chat("\"open chrome\""))
        val s = CloudSpeech(cfg(mapOf("OPENROUTER_API_KEY" to "sk-or-v1-abcdefghijklmnop")))
        assertEquals("openrouter", s.engine)
        assertEquals("open chrome", s.transcribe(Segmenter.tone(0.5, 3000)))
        val first = Json.parse(server.takeRequest().body.readUtf8()).asMap()!!
        val second = Json.parse(server.takeRequest().body.readUtf8()).asMap()!!
        assertEquals(CloudSpeech.OPENROUTER[0], first["model"]); assertEquals(CloudSpeech.OPENROUTER[1], second["model"])
        val audio = first.list("messages")[0].asMap()!!.list("content")[1].asMap()!!.map("input_audio")
        assertEquals("wav", audio["format"])
        assertTrue(java.util.Base64.getDecoder().decode(audio.str("data")).copyOfRange(0, 4).contentEquals("RIFF".toByteArray()))
    }

    @Test fun groqWhenItIsTheOnlyKeyAndNoneWithoutKeys() {
        server.enqueue(MockResponse().setResponseCode(200).setBody("""{"text":" hello "}"""))
        val s = CloudSpeech(cfg(mapOf("GROQ_API_KEY" to "gsk_abcdefghijklmnop")))
        assertEquals("groq", s.engine)
        assertEquals("hello", s.transcribe(Segmenter.tone(0.3, 3000)))
        assertEquals("/v1/audio/transcriptions", server.takeRequest().path)
        assertNull(CloudSpeech(cfg(emptyMap())).engine)
    }
}
