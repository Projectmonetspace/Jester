package dev.jester.app

import dev.jester.agent.Json
import org.robolectric.RuntimeEnvironment
import java.net.InetAddress
import java.net.ServerSocket

/** A model on this machine that says these things in turn, then "done". The app is set to use it. */
class FakeModel(vararg replies: Map<String, Any?>) : AutoCloseable {
    private val left = ArrayDeque(replies.toList())
    private val server = ServerSocket(0, 50, InetAddress.getLoopbackAddress())
    override fun close() = server.close()

    init {
        Thread { while (!server.isClosed) try { server.accept().use { x ->
            val input = x.getInputStream().bufferedReader()
            val to = input.readLine().orEmpty()
            var size = 0
            while (true) { val l = input.readLine() ?: break; if (l.isEmpty()) break; if (l.lowercase().startsWith("content-length:")) size = l.substringAfter(":").trim().toInt() }
            var n = 0
            val asked = StringBuilder()
            while (n < size) { val c = input.read(); if (c < 0) break; asked.append(c.toChar()); n += if (c < 0x80) 1 else if (c < 0x800) 2 else if (c in 0xD800..0xDFFF) 2 else 3 }
            if ("/chat/completions" !in to) {      // not an Ollama: Jester asks for that first
                x.getOutputStream().run { write("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray()); flush() }
                return@use
            }
            val r = Json.write(left.removeFirstOrNull() ?: mapOf("action" to "done", "summary" to "All done", "success" to true))
            val part = Json.write(mapOf("id" to "1", "choices" to listOf(mapOf("index" to 0L, "delta" to mapOf("content" to r), "message" to mapOf("role" to "assistant", "content" to r), "finish_reason" to "stop"))))
            val streamed = Regex("\"stream\"\\s*:\\s*true").containsMatchIn(asked)
            val body = (if (streamed) "data: $part\n\ndata: [DONE]\n\n" else part).toByteArray()
            x.getOutputStream().run { write("HTTP/1.1 200 OK\r\nContent-Type: ${if (streamed) "text/event-stream" else "application/json"}\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n".toByteArray()); write(body); flush() }
        } } catch (_: java.io.IOException) {} }.apply { isDaemon = true; start() }
        val app = RuntimeEnvironment.getApplication() as JesterApp
        app.prefs.localServer = "http://127.0.0.1:${server.localPort}/v1"
        app.prefs.plannerChain = "ollama:qwen3-vl:8b"
    }
}
