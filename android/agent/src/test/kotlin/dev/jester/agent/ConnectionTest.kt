package dev.jester.agent

import okhttp3.Dns
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.util.concurrent.CopyOnWriteArrayList
import kotlin.concurrent.thread
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** What a phone's connection does to a request: half-working IPv6, a connection that died while the phone slept, a slow start. */
class ConnectionTest {
    private val open = mutableListOf<AutoCloseable>()

    @AfterEach fun over() { Net.reset(); open.asReversed().forEach { runCatching { it.close() } } }

    private fun server(delayMs: Long = 0): MockWebServer = MockWebServer().also {
        it.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                Thread.sleep(delayMs)
                return if ("\"stream\":true" in request.body.readUtf8()) MockResponse().setHeader("content-type", "text/event-stream")
                    .setBody("data: {\"choices\":[{\"delta\":{\"content\":\"OK\"}}]}\n\ndata: [DONE]\n\n")
                else MockResponse().setBody("""{"choices":[{"message":{"content":"OK"}}]}""")
            }
        }
        it.start(InetAddress.getByName("127.0.0.1"), 0)
        open += AutoCloseable { it.shutdown() }
    }

    /** Passes everything on to [to], until [freeze]: then the connections it has go silent, without a word, as when a phone changed
     *  networks or slept. New ones work. */
    private inner class Relay(to: Int) {
        private val sockets = CopyOnWriteArrayList<Array<Boolean>>()
        private val door = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1")).also { open += it }
        val port get() = door.localPort
        @Volatile var accepted = 0

        init {
            thread(isDaemon = true) {
                while (true) {
                    val a = try { door.accept() } catch (_: Exception) { break }
                    accepted++
                    val b = Socket("127.0.0.1", to)
                    val dead = arrayOf(false).also { sockets += it }
                    for ((x, y) in listOf(a to b, b to a)) thread(isDaemon = true) {
                        val buf = ByteArray(8192)
                        try { while (true) { val n = x.getInputStream().read(buf); if (n < 0) break; if (!dead[0]) { y.getOutputStream().write(buf, 0, n); y.getOutputStream().flush() } } } catch (_: Exception) {}
                        if (!dead[0]) { runCatching { a.close() }; runCatching { b.close() } }
                    }
                }
            }
        }

        fun freeze() = sockets.forEach { it[0] = true }
    }

    private fun asked(p: Provider): Double {
        val t0 = System.nanoTime()
        assertEquals("OK", p.complete(ModelRequest(listOf(Message("user", "hi")), "m", timeoutS = 15.0)).text)
        return (System.nanoTime() - t0) / 1e9
    }

    /** An address that takes no connection and doesn't say so: as many are waiting at its door as fit. */
    private fun deaf(port: Int): InetAddress {
        val at = InetAddress.getByName("127.0.0.2")
        val door = try { ServerSocket(port, 1, at) } catch (e: Exception) { assumeTrue(false, "this system has no second address: $e"); error("") }
        open += door
        repeat(4) { val s = Socket(); open += s; thread(isDaemon = true) { runCatching { s.connect(InetSocketAddress(at, port), 20_000) } } }
        Thread.sleep(200)
        val full = Socket().use { try { it.connect(InetSocketAddress(at, port), 400); false } catch (_: SocketTimeoutException) { true } }
        assumeTrue(full, "this system lets more in than asked")
        return at
    }

    @Test fun `an address that doesn't answer costs a quarter of a second and not six`() {
        val s = server()
        val deaf = deaf(s.port)
        Net.dns = Dns { listOf(deaf, InetAddress.getByName("127.0.0.1")) }
        val took = asked(OpenAICompatProvider("openrouter", "http://models.test:${s.port}", "k"))
        assertTrue(took < 2.0, "took $took s")
    }

    @Test fun `a connection from before a long pause is not trusted`() {
        val relay = Relay(server().port)
        var now = 1_000_000L
        Net.clock = { now }
        val p = OpenAICompatProvider("openrouter", "http://127.0.0.1:${relay.port}", "k")
        asked(p); now += 5_000; asked(p)
        assertEquals(1, relay.accepted)                // a moment later it is still the same one
        relay.freeze(); now += 60_000                  // the phone slept
        val took = asked(p)
        assertTrue(took < 2.0, "took $took s")
        assertEquals(2, relay.accepted)
    }

    @Test fun `after a change of network the next request has a new connection`() {
        val relay = Relay(server().port)
        val p = OpenAICompatProvider("openrouter", "http://127.0.0.1:${relay.port}", "k")
        asked(p)
        relay.freeze(); Net.fresh()
        assertTrue(asked(p) < 2.0)
    }

    @Test fun `the second model does not share the connection the first one hangs on`() {
        val relay = Relay(server().port)
        val p = OpenAICompatProvider("openrouter", "http://127.0.0.1:${relay.port}", "k")
        val r = Router(AgentConfig.load(mapOf("roles" to mapOf("planner" to listOf("openrouter:a", "openrouter:b")))), providers = mapOf("openrouter" to p))
        r.secondS = 0.3
        // Two connections are left over from before; both are dead by now.
        listOf(1, 2).map { thread { asked(p) } }.forEach { it.join() }
        relay.freeze()
        val t0 = System.nanoTime()
        val st = r.stream("planner", listOf(Message("user", "hi")))
        assertEquals("b", st.info.model)
        assertTrue((System.nanoTime() - t0) / 1e9 < 2.0)
        st.close(abort = true)
    }

    @Test fun `a speed test times the model and tells the connection apart`() {
        val s = server(delayMs = 300)
        Net.dns = Dns { Thread.sleep(700); listOf(InetAddress.getByName("127.0.0.1")) }
        val cfg = AgentConfig.load(mapOf("providers" to mapOf("openrouter" to mapOf("base_url" to "http://models.test:${s.port}"))), keys = { "k" })
        val got = Slots.test(Router(cfg), "openrouter:some/model")!!
        assertTrue(got.modelS in 0.25..0.65 && got.connectS in 0.65..1.2, "$got")
        assertEquals("", Slots.connection(0.2))
        assertEquals("Connecting took another 8.4 s. That is your network, not the model.", Slots.connection(8.44))
    }
}
