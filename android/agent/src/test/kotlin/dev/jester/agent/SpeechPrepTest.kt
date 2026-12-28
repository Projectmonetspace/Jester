package dev.jester.agent

import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Exercise the same single transcription queue as ListenService using synthetic audio on loopback. */
class SpeechPrepTest {
    private fun trial(delay: Long): Double {
        val worker = Executors.newSingleThreadExecutor()
        val server = MockWebServer()
        server.start()
        try {
            val cfg = AgentConfig.load(mapOf("providers" to mapOf(
                "groq" to mapOf("base_url" to server.url("/v1").toString()))),
                keys = { if (it == "GROQ_API_KEY") "local-test" else null })
            val speech = CloudSpeech(cfg)
            val clip = Segmenter.tone(0.3, 3000)
            server.enqueue(MockResponse().setHeadersDelay(delay, TimeUnit.MILLISECONDS))
            server.enqueue(MockResponse().setBody("""{"text":"hello"}"""))
            worker.execute { speech.warm() }
            val head = server.takeRequest(5, TimeUnit.SECONDS)!!
            assertEquals("HEAD", head.method)
            assertEquals(0L, head.bodySize)
            assertEquals(null, head.getHeader("Authorization"))
            val start = System.nanoTime()
            val text = worker.submit<String> { speech.transcribe(clip) }.get(5, TimeUnit.SECONDS)
            val ms = (System.nanoTime() - start) / 1_000_000.0
            assertEquals("hello", text)
            assertEquals("POST", server.takeRequest(5, TimeUnit.SECONDS)!!.method)
            assertEquals(2, server.requestCount)
            return ms
        } finally {
            worker.shutdownNow()
            server.shutdown()
        }
    }

    @Test fun delayedProbe() {
        val output = System.getenv("JESTER_SPEECH_BENCH")?.let { File(it) }
        if (output == null) {
            assertTrue(trial(350) >= 0)
            return
        }
        check(output.createNewFile())
        output.appendText("round,head_delay_ms,queued_to_transcript_ms,ok\n")
        for (round in 0..6) {
            for (delay in if (round % 2 == 0) listOf(0L, 350L) else listOf(350L, 0L)) {
                var result: Double? = null
                try { result = trial(delay) }
                finally { output.appendText("$round,$delay,${result ?: ""},${result != null}\n") }
            }
        }
    }

    @Test fun pendingProbeNeverHoldsTheQueueOrRestartsAfterShutdown() {
        val server = MockWebServer()
        val worker = Executors.newSingleThreadExecutor()
        val release = java.util.concurrent.CountDownLatch(1)
        val received = java.util.concurrent.CountDownLatch(1)
        server.dispatcher = object : okhttp3.mockwebserver.Dispatcher() {
            override fun dispatch(request: okhttp3.mockwebserver.RecordedRequest): MockResponse {
                received.countDown()
                release.await(5, TimeUnit.SECONDS)
                return MockResponse()
            }
        }
        server.start()
        try {
            val cfg = AgentConfig.load(mapOf("providers" to mapOf(
                "groq" to mapOf("base_url" to server.url("/v1").toString()))),
                keys = { if (it == "GROQ_API_KEY") "local-test" else null })
            val speech = CloudSpeech(cfg)
            worker.execute { speech.warm() }
            assertTrue(received.await(5, TimeUnit.SECONDS))
            worker.submit { speech.warm() }.get(1, TimeUnit.SECONDS)
            assertEquals(1, server.requestCount)
            speech.stopWarmup()
            speech.warm()
            assertEquals(1, server.requestCount)
        } finally {
            release.countDown()
            worker.shutdownNow()
            server.shutdown()
        }
    }
}
