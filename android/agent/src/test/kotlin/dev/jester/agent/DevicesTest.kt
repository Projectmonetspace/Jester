package dev.jester.agent

import java.io.DataInputStream
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.nio.file.Files
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable

class DevicesTest {
    private val fix = Spec.loadJson("fixtures/devices.json")

    @Test fun `what you say matches the shared cases`() {
        for (c in fix.list("say").map { it.asMap()!! }) {
            val got = Devices.parse(c.str("say"), c.str("side"), fix.strings("names"))
            val want = c["want"].asMap()
            assertEquals(want?.let { Devices.There(it.str("intent"), it.str("text"), it.str("where")) }, got, c.str("say"))
        }
    }

    @Test fun `codes and proofs match the shared cases`() {
        for (c in fix.list("codes").map { it.asMap()!! }) assertEquals(c.str("clean"), Devices.cleanCode(c.str("typed")))
        val k = fix.map("code_key")
        assertEquals(k.str("key"), Devices.codeKey(k.str("code"), k.str("salt")))
        val p = fix.map("proof")
        assertEquals(p.str("mac"), Devices.proof(p.str("key"), *p.strings("parts").toTypedArray()))
        assertEquals(fix.map("token").str("key"), Devices.tokenKey(fix.map("token").str("token")))
        for (c in fix.list("device_names").map { it.asMap()!! }) assertEquals(c.str("clean"), Devices.cleanName(c.str("raw"), "Phone"))
    }

    @Test fun `frames are read back, and anything else is refused`() {
        val id = "0123456789abcdef"
        val input = DataInputStream((Peer.frame(mapOf("t" to "note", "text" to "नमस्ते")) + Peer.chunk(id, byteArrayOf(0, -1, 5))).inputStream())
        assertEquals("नमस्ते", Peer.read(input).asMap()!!.str("text"))
        val (from, data) = Peer.read(input) as Pair<*, *>
        assertEquals(id, from)
        assertEquals(listOf<Byte>(0, -1, 5), (data as ByteArray).toList())
        for (bad in listOf(byteArrayOf(0x7f, 0, 0, 0, 0), byteArrayOf(0, 0, 0, 2, 0, '['.code.toByte(), ']'.code.toByte()), "HTTP/1.1 200".toByteArray()))
            assertFailsWith<PeerError> { Peer.read(DataInputStream(bad.inputStream())) }
    }
}

/** The phone's link against the computer's real one. CI sets JESTER_PEER_SERVER to the command that starts it. */
@EnabledIfEnvironmentVariable(named = "JESTER_PEER_SERVER", matches = ".+")
class LinkTest {
    private val folder = Files.createTempDirectory("peer").toFile()
    private val said = LinkedBlockingQueue<Map<String, Any?>>()
    private var pc = startPc(0)
    private var port = 0
    private var peer: Peer? = null
    private val states = LinkedBlockingQueue<Boolean>()
    private val messages = LinkedBlockingQueue<Map<String, Any?>>()
    private val chunks = LinkedBlockingQueue<ByteArray>()
    @Volatile private var forgotten = false

    private fun startPc(port: Int): Process {
        val p = ProcessBuilder(System.getenv("JESTER_PEER_SERVER").split(" ") + listOf(folder.path, "$port")).redirectError(ProcessBuilder.Redirect.INHERIT).start()
        Thread { p.inputStream.bufferedReader().forEachLine { Json.parseOrNull(it).asMap()?.let(said::add) } }.apply { isDaemon = true; start() }
        return p
    }

    private fun tell(line: String) { pc.outputStream.write((line + "\n").toByteArray()); pc.outputStream.flush() }
    private fun event(name: String, where: (Map<String, Any?>) -> Boolean = { true }): Map<String, Any?> {
        while (true) { val m = said.poll(20, TimeUnit.SECONDS) ?: error("no $name"); if (m.str("event") == name && where(m)) return m }
    }

    private fun pair(): Computer {
        port = event("ready").num("port")!!.toInt()
        tell("pair")
        return Peer.pair("127.0.0.1", port, event("code").str("code"), "Pixel 8")
    }

    private fun connect(c: Computer) = Peer(c, "Pixel 8", object : Peer.Listener {
        override fun onMessage(msg: Map<String, Any?>) { messages += msg }
        override fun onChunk(fileId: String, data: ByteArray) { chunks += data }
        override fun onState(connected: Boolean) { states += connected }
        override fun onForgotten() { forgotten = true }
    }).also { it.start(); peer = it; assertEquals(true, states.poll(20, TimeUnit.SECONDS)) }

    @AfterEach fun stop() { peer?.close(); pc.destroy(); folder.deleteRecursively() }

    @Test fun `pair, talk both ways, and send files both ways while talking`() {
        val c = pair()
        assertEquals("Test PC", c.name)
        val p = connect(c)
        p.send(mapOf("t" to "echo", "text" to "नमस्ते"), keepS = 60)
        assertEquals("नमस्ते", messages.poll(10, TimeUnit.SECONDS)!!.str("text"))
        val bytes = ByteArray(3_000_000) { (it * 7).toByte() }
        p.sendFile("a.bin", bytes.size.toLong(), bytes.inputStream())
        p.send(mapOf("t" to "echo", "text" to "during"))
        assertEquals("during", messages.poll(10, TimeUnit.SECONDS)!!.str("text"))
        val got = event("file")
        assertEquals(3_000_000.0, got.num("size"))
        assertEquals((bytes.sumOf { (it.toInt() and 0xff).toLong() } % 65521).toDouble(), got.num("sum"))
        val f = folder.resolve("b.bin").apply { writeBytes(bytes) }
        tell("file ${f.path}")
        assertEquals("b.bin", messages.poll(10, TimeUnit.SECONDS)!!.str("name"))
        assertEquals(true, messages.poll(20, TimeUnit.SECONDS)!!["ok"])
        assertTrue(chunks.fold(ByteArray(0)) { a, b -> a + b }.contentEquals(bytes))
    }

    @Test fun `what matters arrives after the computer comes back, and only once`() {
        val p = connect(pair())
        pc.destroy(); pc.waitFor()
        assertEquals(false, states.poll(20, TimeUnit.SECONDS))
        assertEquals(false, p.send(mapOf("t" to "echo", "text" to "kept"), keepS = 60))
        p.send(mapOf("t" to "echo", "text" to "not kept"))
        pc = startPc(port)
        event("ready"); p.nudge()
        assertEquals(true, states.poll(20, TimeUnit.SECONDS))
        assertEquals("kept", messages.poll(10, TimeUnit.SECONDS)!!.str("text"))
        tell("drop")
        assertEquals(false, states.poll(20, TimeUnit.SECONDS)); assertEquals(true, states.poll(20, TimeUnit.SECONDS))
        assertNull(messages.poll(1, TimeUnit.SECONDS))
    }

    @Test fun `a wrong code, no code, and a computer that isn't yours`() {
        port = event("ready").num("port")!!.toInt()
        assertEquals("closed", assertFailsWith<PeerError> { Peer.pair("127.0.0.1", port, "AAAAA-AAAAA", "x") }.why)
        tell("pair")
        val code = event("code").str("code")
        assertEquals("code", assertFailsWith<PeerError> { Peer.pair("127.0.0.1", port, "AAAAA-AAAAA", "x") }.why)
        val c = Peer.pair("127.0.0.1", port, code, "x")
        assertEquals("closed", assertFailsWith<PeerError> { Peer.pair("127.0.0.1", port, code, "x") }.why)  // used up
        assertFailsWith<Exception> { Peer.connect("127.0.0.1", port, "0".repeat(64)) }
        assertEquals(c.print, Peer.connect("127.0.0.1", port, c.print).also { it.first.close() }.second)
    }

    @Test fun `why nobody answered`() {
        val home = listOf("192.168.1.7" to 24)
        val silent = SocketTimeoutException("failed to connect to /192.168.1.103 (port 47832) after 5000ms")
        fun why(e: Exception, mine: List<Pair<String, Int>> = home, host: String = "192.168.1.103") = Peer.noAnswer(e, host, 47832, mine)
        assertTrue("firewall" in why(silent) && "Let my phone in" in why(silent))
        assertTrue("isn't waiting" in why(java.net.ConnectException("failed to connect to /192.168.1.103 (port 47832): connect failed: ECONNREFUSED (Connection refused)")))
        assertTrue("another network (192.168.0.7)" in why(silent, listOf("192.168.0.7" to 24)))
        assertTrue("another network" in why(silent, listOf("10.120.3.4" to 30)))                     // mobile data only
        assertTrue("isn't on a network" in why(silent, emptyList()))
        assertTrue("firewall" in why(silent, listOf("10.8.0.2" to 32, "192.168.1.7" to 24)))       // a VPN beside the Wi-Fi
        assertTrue("firewall" in why(silent, listOf("192.168.0.7" to 16)))
        assertTrue("firewall" in why(silent, host = "100.101.102.103"))                                // Tailscale: no saying which network
        assertTrue("no computer called" in why(java.net.UnknownHostException("my-pc"), host = "my-pc"))
        val gone = java.net.ServerSocket(0).use { it.localPort }                                       // nobody listens there
        assertTrue("isn't waiting" in assertFailsWith<PeerError> { Peer.pair("127.0.0.1", gone, "AAAAA-AAAAA", "x") }.message!!)
    }

    @Test fun `it is found again at a new address, and only by its own phone`() {
        val here = listOf(InetAddress.getByName("127.0.0.1"))
        port = event("ready").num("port")!!.toInt()
        assertTrue(Peer.nearby(600, port, here).isEmpty())
        tell("pair")
        val code = event("code").str("code")
        assertEquals(listOf(Triple("Test PC", "127.0.0.1", port)), Peer.nearby(600, port, here))
        val c = Peer.pair("127.0.0.1", port, code, "Pixel 8")
        assertEquals("127.0.0.1" to port, assertNotNull(Peer.find(c, 2000, here)))
        assertNull(Peer.find(c.copy(token = "stolen"), 600, here))
    }

    @Test fun `away from home it is reached at the address the computer told, and only there`() {
        val c = pair()
        assertEquals(emptyList<String>(), c.away)
        val first = connect(c)
        tell("away 127.0.0.1:${c.port}")                                      // you turned it on: the phone connects again and is told
        assertEquals(false, states.poll(10, TimeUnit.SECONDS)); assertEquals(true, states.poll(10, TimeUnit.SECONDS))
        assertEquals(listOf("127.0.0.1:${c.port}"), first.computer.away)
        first.close()
        while (states.poll(500, TimeUnit.MILLISECONDS) != null) { }
        connect(first.computer.copy(port = 9)).close()                        // another network: nobody answers at the home address
        while (states.poll(500, TimeUnit.MILLISECONDS) != null) { }
        // Somebody else at that address: another certificate, so not even the phone's secret is sent.
        val fooled = Peer(first.computer.copy(port = 9, print = "00".repeat(32)), "Pixel 8", object : Peer.Listener {
            override fun onMessage(msg: Map<String, Any?>) {}
            override fun onChunk(fileId: String, data: ByteArray) {}
            override fun onState(connected: Boolean) { states += connected }
        }).also { it.start() }
        assertNull(states.poll(4, TimeUnit.SECONDS))
        fooled.close()
    }

    @Test fun `forgetting ends it on both sides`() {
        connect(pair())
        tell("forget")
        assertEquals(false, states.poll(20, TimeUnit.SECONDS))
        Thread.sleep(200)
        assertTrue(forgotten)
    }
}
