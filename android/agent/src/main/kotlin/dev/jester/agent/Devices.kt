package dev.jester.agent

import java.io.DataInputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import java.net.SocketTimeoutException
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.crypto.Mac
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import javax.crypto.spec.SecretKeySpec
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

/**
 * Your computer and your phone together: what both sides agree on. The same as jester_core/devices.py, from
 * spec/devices.json, checked against spec/fixtures/devices.json. How the two trust each other is explained there.
 */
object Devices {
    const val JSON = 0
    const val CHUNK = 1
    const val ID = 16

    fun rules(): Map<String, Any?> = Spec.loadJson("devices.json")
    fun int(key: String): Int = rules().num(key)!!.toInt()

    /** "On my computer, …": what to do, and on which device ("" = the one you have). intent: do, continue, send, stop. */
    data class There(val intent: String, val text: String = "", val where: String = "") {
        /** It began with the device, so it can mean nothing else. */
        var leading = false; internal set
    }

    /** What you typed, however you typed it: O is 0, I and L are 1, and spaces and dashes don't matter. */
    fun cleanCode(typed: String): String {
        val alphabet = rules().str("code_alphabet")
        return typed.uppercase().replace('O', '0').replace('I', '1').replace('L', '1').filter { it in alphabet }
    }

    fun codeKey(code: String, salt: String): String {
        val spec = PBEKeySpec(cleanCode(code).toCharArray(), unhex(salt), int("code_iterations"), 256)
        return hex(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded)
    }

    /** Shows that you know the key, bound to all of [parts]. */
    fun proof(key: String, vararg parts: String): String {
        val mac = Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(unhex(key), "HmacSHA256")) }
        return hex(mac.doFinal(parts.joinToString("\n").toByteArray()))
    }

    fun same(a: String, b: String): Boolean = MessageDigest.isEqual(a.toByteArray(), b.toByteArray())
    fun tokenKey(token: String): String = hex(sha256(token.toByteArray()))
    fun fingerprint(certDer: ByteArray): String = hex(sha256(certDer))

    /** A device's name: one short line, whatever the other side sent. */
    fun cleanName(name: String, other: String): String =
        name.replace(Regex("[\\x00-\\x1f\\x7f<>{}`]"), " ").trim().split(Regex("\\s+")).joinToString(" ")
            .take(int("name_length")).trim().ifEmpty { other }

    fun random(bytes: Int): String = hex(ByteArray(bytes).also { SecureRandom().nextBytes(it) })
    private fun sha256(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b)
    internal fun hex(b: ByteArray): String = b.joinToString("") { "%02x".format(it.toInt() and 0xff) }
    internal fun unhex(s: String): ByteArray = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }

    /** [side]: which kind of device the other one is ("phone" or "computer"); [names]: what yours are called. */
    fun parse(sentence: String, side: String, names: List<String>): There? {
        val s = sentence.trim().split(Regex("\\s+")).joinToString(" ")
        val r = rules()
        val known = names.sortedByDescending { it.length }.map { Regex.escape(it) }
        val device = "(?:" + (listOf(r.str(side)) + known.map { "(?:my )?$it" }).joinToString("|") + ")"
        val hindi = "(?:" + (listOf(r.str("${side}_hi")) + known).joinToString("|") + ")"
        for (intent in listOf("stop", "continue", "send", "do")) {
            for (p in r.strings("${intent}_there")) {
                // Named groups by hand: Android's Regex has no portable way to ask for one that a pattern may lack.
                val order = Regex("\\(\\?<(\\w+)>").findAll(p).map { it.groupValues[1] }.toList()
                val plain = p.replace(Regex("\\(\\?<\\w+>"), "(").replace("{device_hi}", hindi).replace("{device}", device)
                val m = Rx.u(plain, ignoreCase = true).matchEntire(s) ?: continue
                val got = order.zip(m.groupValues.drop(1)).toMap()
                val text = (got["task"] ?: got["file"] ?: "").trim(' ', ',')
                if (intent in setOf("do", "send") && (text.isEmpty() || text.lowercase() in r.strings("not_a_task"))) continue
                val said = got["where"].orEmpty().replace(Regex("^my ", RegexOption.IGNORE_CASE), "").lowercase()
                val at = order.indexOf("task").takeIf { it >= 0 }?.let { m.groups[it + 1]?.range?.first } ?: 0
                val dev = order.indexOf("where").takeIf { it >= 0 }?.let { m.groups[it + 1]?.range?.first } ?: 0
                return There(intent, text, names.firstOrNull { it.lowercase() == said } ?: "").also { it.leading = dev < 24 && dev <= at }
            }
        }
        return null
    }
}

/** A paired computer. [token] is the secret that lets this phone in; [print] is the certificate it must show. */
data class Computer(val id: String, val token: String, val print: String, val name: String, val host: String, val port: Int,
                    /** Where it is when this phone isn't at home ("host:port"), if you turned that on there. */
                    val away: List<String> = emptyList())

/** Why it didn't work, in words for you. */
class PeerError(message: String, val why: String = "") : Exception(message)

/** The phone's end of the link. The computer's is desktop/jester_desktop/peer.py, which explains the messages. */
class Peer(@Volatile var computer: Computer, private val myName: String, private val listener: Listener) {
    /** Called from the link's own threads. */
    interface Listener {
        fun onMessage(msg: Map<String, Any?>)
        fun onChunk(fileId: String, data: ByteArray)
        fun onState(connected: Boolean)
        /** It moved to another address, or changed its name. */
        fun onComputer(computer: Computer) {}
        /** The computer doesn't know this phone any more: pair again. */
        fun onForgotten() {}
    }

    private class Outgoing(val id: String, val size: Long, val stream: InputStream) { var sent = 0L }

    private val lock = Object()
    private var conn: Conn? = null
    private var closed = false
    private var nudged = false
    @Volatile private var idle = false
    private val kept = LinkedHashMap<String, Pair<Long, Map<String, Any?>>>()
    private val seen = LinkedHashSet<String>()
    private var thread: Thread? = null

    val connected: Boolean get() = synchronized(lock) { conn != null }

    fun start() = synchronized(lock) {
        if (thread == null) thread = Thread({ keepConnected() }, "jester-computer").apply { isDaemon = true; start() }
    }

    /** Stop for good. */
    fun close(goodbye: Boolean = false) {
        val c = synchronized(lock) { closed = true; lock.notifyAll(); conn }
        if (goodbye && c != null) c.put(mapOf("t" to "bye"))
        c?.finish()
    }

    /** Something changed (the screen came on, a new network): try now instead of later. */
    fun nudge() = synchronized(lock) { nudged = true; lock.notifyAll() }

    /** The screen is off: keep in touch, but rarely. */
    fun idle(on: Boolean) { idle = on; if (!on) nudge(); synchronized(lock) { conn }?.poke() }

    /** Send now, and if it matters keep it for up to [keepS] until it has arrived. True if it is on its way now. */
    fun send(msg: Map<String, Any?>, keepS: Long = 0): Boolean = synchronized(lock) {
        val m = if (keepS > 0) msg + ("m" to Devices.random(8)) else msg
        if (keepS > 0) kept[m.str("m")] = (now() + keepS * 1000) to m
        val c = conn ?: return false
        c.put(m)
        true
    }

    fun dropKept(wanted: (Map<String, Any?>) -> Boolean): Int = synchronized(lock) {
        val gone = kept.filterValues { wanted(it.second) }.keys.toList()
        gone.forEach { kept.remove(it) }
        gone.size
    }

    /** Its id, or null if the computer isn't connected. The stream is closed when it is done. */
    fun sendFile(name: String, size: Long, stream: InputStream): String? {
        val c = synchronized(lock) { conn } ?: return null
        val f = Outgoing(Devices.random(8), size, stream)
        c.file(f, name)
        return f.id
    }

    // ------------------------------------------------------------------ staying connected

    private fun keepConnected() {
        var tries = 0
        while (true) {
            synchronized(lock) { if (closed) return; nudged = false }
            try {
                val c = open()
                tries = 0
                c.run()
            } catch (e: PeerError) {
                if (e.why == "unknown") { listener.onForgotten(); return }
            } catch (_: Exception) {
                // away, asleep, another network: try again below
            }
            val wait = if (idle) 300_000L else WAITS[minOf(tries++, WAITS.lastIndex)]
            synchronized(lock) {
                val until = now() + wait
                while (!closed && !nudged && now() < until) lock.wait(maxOf(1L, until - now()))
                if (nudged) tries = 0
            }
        }
    }

    /** The address away from home that worked last; null at home. */
    @Volatile private var via: String? = null

    private fun connectAway(at: String, c: Computer): SSLSocket = connect(at.substringBeforeLast(':'), at.substringAfterLast(':').toInt(), c.print).first

    private fun away(c: Computer): SSLSocket? = c.away.firstNotNullOfOrNull { try { connectAway(it, c).also { _ -> via = it } } catch (_: Exception) { null } }

    private fun open(): Conn {
        val at = computer
        // Where it was last, first: away from home the home address only costs time.
        val socket = via?.let { try { connectAway(it, at) } catch (_: Exception) { via = null; null } } ?: try {
            connect(at.host, at.port, at.print).first
        } catch (e: Exception) {
            val found = find(at)
            if (found != null && found != at.host to at.port) try {
                connect(found.first, found.second, at.print).first.also {
                    computer = at.copy(host = found.first, port = found.second); listener.onComputer(computer) }
            } catch (_: Exception) { away(at) ?: throw e }
            else away(at) ?: throw e
        }
        try {
            write(socket, mapOf("t" to "hello", "v" to Devices.rules()["version"], "id" to at.id, "token" to at.token, "name" to myName))
            val input = DataInputStream(socket.inputStream)
            val msg = read(input) as? Map<*, *>
            if (msg?.get("t") != "welcome") throw PeerError("The computer didn't let this phone in", (msg?.get("why") as? String).orEmpty())
            val name = Devices.cleanName(msg["name"] as? String ?: "", at.name)
            val away = (msg["away"] as? List<*>)?.mapNotNull { it as? String }?.filter { it.length < 300 && ':' in it }?.take(4) ?: computer.away
            if (name != computer.name || away != computer.away) { computer = computer.copy(name = name, away = away); listener.onComputer(computer) }
            if (away.isEmpty()) via = null
            return Conn(socket, input)
        } catch (e: Exception) {
            socket.close()
            throw e
        }
    }

    private inner class Conn(val socket: SSLSocket, val input: DataInputStream) {
        private val out = ArrayDeque<ByteArray>()
        private val files = ArrayDeque<Outgoing>()
        private val box = Object()
        private var over = false
        private var finishing = false
        private var poked = true          // say at once how often to expect a ping

        fun put(msg: Map<String, Any?>) = synchronized(box) { out.addLast(frame(msg)); box.notifyAll() }
        fun poke() = synchronized(box) { poked = true; box.notifyAll() }
        fun finish() = synchronized(box) { finishing = true; box.notifyAll() }
        fun file(f: Outgoing, name: String) = synchronized(box) {
            out.addLast(frame(mapOf("t" to "file", "id" to f.id, "name" to name, "size" to f.size)))
            files.addLast(f); box.notifyAll()
        }

        fun run() {
            val writer = Thread({ writeAll() }, "jester-computer-out").apply { isDaemon = true }
            try {
                synchronized(lock) {
                    if (closed) return
                    conn = this
                    val now = now()
                    kept.entries.removeAll { it.value.first < now }
                    kept.values.forEach { put(it.second) }
                }
                writer.start()
                listener.onState(true)
                while (true) {
                    // Pings are answered, so silence much longer than their interval means the computer is gone.
                    socket.soTimeout = ((if (idle) Devices.int("ping_idle_s") else Devices.int("ping_s")) * 2 + 15) * 1000
                    val got = read(input)
                    if (got is Pair<*, *>) { listener.onChunk(got.first as String, got.second as ByteArray); continue }
                    @Suppress("UNCHECKED_CAST") val msg = got as Map<String, Any?>
                    when (msg.str("t")) {
                        "pong" -> {}
                        "ack" -> synchronized(lock) { kept.remove(msg.str("m")) }
                        "bye" -> throw PeerError("The computer has forgotten this phone", "unknown")
                        else -> {
                            val m = msg["m"] as? String
                            if (m != null) {
                                put(mapOf("t" to "ack", "m" to m))
                                val fresh = synchronized(lock) { seen.add(m).also { while (seen.size > 400) seen.remove(seen.first()) } }
                                if (!fresh) continue
                            }
                            listener.onMessage(msg - "m")
                        }
                    }
                }
            } finally {
                synchronized(box) { over = true; box.notifyAll() }
                synchronized(lock) { if (conn === this) conn = null }
                try { socket.close() } catch (_: Exception) {}
                synchronized(box) { files.forEach { runCatching { it.stream.close() } }; files.clear() }
                listener.onState(false)
            }
        }

        private fun writeAll() {
            val buf = ByteArray(Devices.int("chunk"))
            try {
                val stream = socket.outputStream
                while (true) {
                    var file: Outgoing? = null
                    val next: ByteArray? = synchronized(box) {
                        val until = now() + (if (idle) Devices.int("ping_idle_s") else Devices.int("ping_s")) * 1000L
                        while (!over && !finishing && !poked && out.isEmpty() && files.isEmpty() && now() < until) box.wait(maxOf(1L, until - now()))
                        when {
                            over -> return
                            out.isNotEmpty() -> out.removeFirst()
                            finishing -> { socket.close(); return }
                            files.isNotEmpty() && !poked -> { file = files.first(); null }
                            else -> { poked = false; frame(mapOf("t" to "ping", "next" to (if (idle) Devices.int("ping_idle_s") else Devices.int("ping_s")).toLong())) }
                        }
                    }
                    if (next != null) { stream.write(next); stream.flush(); continue }
                    val f = file!!
                    val n = try { f.stream.read(buf, 0, minOf(buf.size.toLong(), f.size - f.sent).toInt()) } catch (_: Exception) { -1 }
                    if (n > 0) { stream.write(chunk(f.id, buf, n)); f.sent += n }
                    if (n <= 0 || f.sent >= f.size) {
                        runCatching { f.stream.close() }
                        synchronized(box) { files.remove(f) }
                        stream.write(frame(mapOf("t" to "file_end", "id" to f.id, "ok" to (f.sent == f.size))))
                    }
                    stream.flush()
                }
            } catch (_: Exception) {
                try { socket.close() } catch (_: Exception) {}    // the reader notices and ends the connection
            }
        }
    }

    companion object {
        private const val CONNECT_MS = 5000
        private val WAITS = longArrayOf(1000, 3000, 8000, 20_000, 60_000)
        private fun now() = System.nanoTime() / 1_000_000

        fun frame(msg: Map<String, Any?>): ByteArray {
            val body = Json.write(msg).toByteArray()
            return ByteBuffer.allocate(5 + body.size).putInt(body.size).put(Devices.JSON.toByte()).put(body).array()
        }

        fun chunk(id: String, data: ByteArray, n: Int = data.size): ByteArray =
            ByteBuffer.allocate(5 + Devices.ID + n).putInt(Devices.ID + n).put(Devices.CHUNK.toByte()).put(id.toByteArray()).put(data, 0, n).array()

        /** One message (a map) or one piece of a file (its id and the bytes). */
        internal fun read(input: DataInputStream): Any {
            val n = input.readInt()
            val kind = input.readByte().toInt()
            val limit = if (kind == Devices.JSON) Devices.int("max_json") else Devices.int("chunk") + Devices.ID
            if (kind !in setOf(Devices.JSON, Devices.CHUNK) || n < 0 || n > limit || (kind == Devices.CHUNK && n < Devices.ID)) throw PeerError("That isn't Jester")
            val body = ByteArray(n).also { input.readFully(it) }
            if (kind == Devices.CHUNK) return String(body, 0, Devices.ID, Charsets.US_ASCII) to body.copyOfRange(Devices.ID, n)
            return Json.parseOrNull(String(body)).asMap()?.takeIf { it["t"] is String } ?: throw PeerError("That isn't Jester")
        }

        private fun write(socket: Socket, msg: Map<String, Any?>) { socket.outputStream.run { write(frame(msg)); flush() } }

        /** Connect, and check that it shows the certificate from pairing ([print]; null while pairing). Returns it too. */
        internal fun connect(host: String, port: Int, print: String?): Pair<SSLSocket, String> {
            var shown = ""
            val trust = object : X509TrustManager {
                override fun checkClientTrusted(chain: Array<out X509Certificate>?, type: String?) = throw CertificateException()
                override fun checkServerTrusted(chain: Array<out X509Certificate>, type: String?) {
                    shown = Devices.fingerprint(chain[0].encoded)
                    if (print != null && !Devices.same(shown, print)) throw CertificateException("this isn't your computer")
                }
                override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            }
            val plain = Socket()
            try {
                plain.connect(InetSocketAddress(host, port), CONNECT_MS)
                plain.soTimeout = 12_000
                plain.tcpNoDelay = true
                val ctx = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), SecureRandom()) }
                val tls = ctx.socketFactory.createSocket(plain, host, port, true) as SSLSocket
                tls.enabledProtocols = arrayOf("TLSv1.3")
                tls.startHandshake()
                if (shown.isEmpty()) throw CertificateException("no certificate")
                return tls to shown
            } catch (e: Exception) {
                plain.close()
                throw e
            }
        }

        /** This phone's own addresses, with how many bits of each name the network. */
        private fun myAddresses(): List<Pair<String, Int>> = runCatching {
            NetworkInterface.getNetworkInterfaces().asSequence().filter { it.isUp && !it.isLoopback }.flatMap { it.interfaceAddresses }
                .filter { it.address is java.net.Inet4Address }.map { it.address.hostAddress!! to it.networkPrefixLength.toInt() }.toList()
        }.getOrDefault(emptyList())

        /** Why nobody answered, as far as this phone can tell: said no, another network, or silence (which is what a firewall does). */
        internal fun noAnswer(e: Exception, host: String, port: Int, mine: List<Pair<String, Int>>): String {
            val chain = generateSequence<Throwable>(e) { it.cause }.take(5).toList()
            val said = chain.joinToString(" ") { it.message.orEmpty() }
            fun ip(a: String) = a.split(".").mapNotNull { it.toIntOrNull()?.takeIf { n -> n in 0..255 } }.takeIf { it.size == 4 }?.fold(0L) { x, n -> x * 256 + n }
            val there = ip(host)
            val home = there != null && (there shr 24 == 10L || there shr 16 == 192L * 256 + 168 || there shr 20 == (172L shl 4) + 1)
            return when {
                chain.any { it is java.net.UnknownHostException } -> "There is no computer called $host. Type the address the computer shows, such as 192.168.1.20."
                "refused" in said.lowercase() -> "$host is there, but Jester isn't waiting for a phone. Press “Connect a phone” on the computer and use the new code."
                home && mine.isEmpty() -> "This phone isn't on a network. Connect it to the same Wi-Fi as the computer."
                home && mine.none { (a, bits) -> bits in 1..32 && ip(a)?.let { it shr (32 - bits) == there!! shr (32 - bits) } == true } ->
                    "This phone is on another network (${mine.first().first}) than the computer ($host). Connect both to the same Wi-Fi, not a guest network, and turn a VPN off."
                chain.any { it is CertificateException || it is javax.net.ssl.SSLException } -> "Something other than Jester answers at $host:$port."
                else -> "No answer from $host. On a Windows computer the firewall is the usual reason: in Tools → Phone press “Let my phone in”. " +
                    "Also check that the code is still showing, and that this isn't a guest Wi-Fi, which keeps devices apart."
            }
        }

        /** Pair with the computer at [host] using the code it shows. [was]: this phone's earlier id there, if any. */
        fun pair(host: String, port: Int, code: String, myName: String, was: String = ""): Computer {
            if (Devices.cleanCode(code).length != Devices.int("code_length")) throw PeerError("The code has ${Devices.int("code_length")} letters and digits", "code")
            val (socket, print) = try { connect(host, port, null) } catch (e: Exception) {
                throw PeerError(noAnswer(e, host, port, myAddresses()), "connect")
            }
            socket.use {
                try {
                    val input = DataInputStream(socket.inputStream)
                    val nonce = Devices.random(16)
                    write(socket, mapOf("t" to "pair", "name" to myName, "nonce" to nonce))
                    val a = read(input).asMap()!!
                    if (a.str("t") != "pair") throw refused(a)
                    val key = Devices.codeKey(code, a.str("salt"))
                    write(socket, mapOf("t" to "prove", "proof" to Devices.proof(key, "phone", print, nonce, a.str("nonce")), "was" to was))
                    val b = read(input).asMap()!!
                    if (b.str("t") != "paired") throw refused(b)
                    val expected = Devices.proof(key, "computer", print, nonce, a.str("nonce"), b.str("id"), b.str("token"))
                    if (!Devices.same(b.str("proof"), expected)) throw PeerError("That computer doesn't know the code. Don't use it.", "code")
                    return Computer(b.str("id"), b.str("token"), print, Devices.cleanName(a.str("name"), "Computer"), host, port)
                } catch (e: PeerError) {
                    throw e
                } catch (e: Exception) {
                    throw PeerError("The connection broke off. Try again.", "connect")
                }
            }
        }

        private fun refused(a: Map<String, Any?>) = if (a.str("why") == "code") PeerError("That code isn't right. Check it and try again.", "code")
            else PeerError("The computer isn't waiting for a phone. Press “Connect a phone” there and use the new code.", "closed")

        private fun broadcasts(): List<InetAddress> = (runCatching {
            NetworkInterface.getNetworkInterfaces().asSequence().filter { it.isUp && !it.isLoopback }
                .flatMap { it.interfaceAddresses }.mapNotNull { it.broadcast }.toList()
        }.getOrDefault(emptyList()) + InetAddress.getByName("255.255.255.255")).distinct()

        /** Ask everyone on the network, and collect the answers for [waitMs]. */
        private fun <T> shout(msg: Map<String, Any?>, waitMs: Int, port: Int, targets: List<InetAddress>, take: (Map<String, Any?>, String) -> T?): List<T> {
            val got = mutableListOf<T>()
            DatagramSocket().use { s ->
                s.broadcast = true
                val data = Json.write(msg).toByteArray()
                val end = now() + waitMs
                var again = 0L
                val buf = ByteArray(1024)
                while (now() < end) {
                    if (now() >= again) { again = now() + 500; targets.forEach { runCatching { s.send(DatagramPacket(data, data.size, it, port)) } } }
                    s.soTimeout = 200
                    val p = DatagramPacket(buf, buf.size)
                    try { s.receive(p) } catch (_: SocketTimeoutException) { continue } catch (_: Exception) { continue }
                    val m = Json.parseOrNull(String(p.data, 0, p.length)).asMap() ?: continue
                    if (m["jester"] == msg["jester"]) take(m, p.address.hostAddress ?: continue)?.let { if (it !in got) got += it }
                }
            }
            return got
        }

        /** Computers that are showing a pairing code right now: name, address, port. */
        fun nearby(waitMs: Int = 1500, port: Int = Devices.int("port"), targets: List<InetAddress> = broadcasts()): List<Triple<String, String, Int>> =
            shout(mapOf("jester" to Devices.random(16), "pair" to true), waitMs, port, targets) { m, from ->
                m.num("port")?.toInt()?.takeIf { it in 1..65535 }?.let { Triple(Devices.cleanName(m.str("name"), "Computer"), from, it) }
            }

        /** Where your computer is now. Only the real one can answer. */
        fun find(c: Computer, waitMs: Int = 1500, targets: List<InetAddress> = broadcasts()): Pair<String, Int>? {
            val nonce = Devices.random(16)
            val key = Devices.tokenKey(c.token)
            return runCatching {
                shout(mapOf("jester" to nonce, "mac" to Devices.proof(key, "find", nonce)), waitMs, c.port, targets) { m, from ->
                    val port = m.num("port")?.toInt() ?: return@shout null
                    if (Devices.same(m.str("mac"), Devices.proof(key, "here", nonce, port.toString()))) from to port else null
                }.firstOrNull()
            }.getOrNull()
        }
    }
}
