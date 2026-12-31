package dev.jester.agent

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/** Gets one optional file (the wake word, a model for the phone): https only, also after a redirect, and only with the size and SHA-256 that /spec says. */
internal class Download(client: OkHttpClient) {
    /** What the server gives must not be used; trying again right away won't help. */
    class Refused(message: String) : Exception(message)
    /** You stopped it. */
    class Stopped : Exception("stopped")

    // A redirect is followed by hand, so that each step is checked to be https.
    private val http = client.newBuilder().followRedirects(false).followSslRedirects(false).readTimeout(30, TimeUnit.SECONDS).build()

    /** [resume]: go on where [to] ends, and leave what came so far when the connection fails or [stopped] says so. */
    fun get(from: String, to: File, size: Long, sha256: String, resume: Boolean = false, stopped: () -> Boolean = { false }, onBytes: (Long) -> Unit = {}) {
        val digest = MessageDigest.getInstance("SHA-256")
        val buf = ByteArray(1 shl 16)
        var got = 0L
        if (!resume || to.length() > size) to.delete()
        else if (to.isFile) to.inputStream().use { i ->
            while (true) { if (stopped()) throw Stopped(); val n = i.read(buf); if (n < 0) break; digest.update(buf, 0, n); got += n }
        }
        fun check() { if (got != size || hex(digest) != sha256) { to.delete(); throw changed() } }
        if (got == size) { onBytes(got); return check() }
        var url = from
        repeat(MAX_HOPS) {
            if (!url.startsWith("https://", ignoreCase = true)) throw Refused("The download was not over a secure (https) connection, so Jester stopped it.")
            val ask = Request.Builder().url(url).header("Accept-Encoding", "identity").apply { if (got > 0) header("Range", "bytes=$got-") }.build()
            http.newCall(ask).execute().use { r ->
                if (r.isRedirect) { url = url.toHttpUrl().resolve(r.header("Location") ?: "")?.toString() ?: ""; return@repeat }
                if (r.code == 429 || r.code == 503) throw IOException("the server is busy")
                if (!r.isSuccessful) throw IOException("the server answered ${r.code}")
                if (r.code != 206 && got > 0) { got = 0; digest.reset(); to.delete() }                    // it sends all of it again
                r.body!!.byteStream().use { i -> FileOutputStream(to, true).use { o ->
                    while (got <= size) {
                        if (stopped()) throw Stopped()
                        val n = i.read(buf)
                        if (n < 0) break
                        got += n
                        digest.update(buf, 0, n); o.write(buf, 0, n); onBytes(got)
                    }
                } }
                if (got < size) throw IOException("the connection was cut off")
                return check()
            }
        }
        throw Refused("The download was redirected too many times, so Jester stopped it.")
    }

    companion object {
        private const val MAX_HOPS = 5
        fun changed() = Refused("The files that arrived are not the ones Jester expects, so they were deleted and not used. Try again.")
        fun hex(d: MessageDigest) = d.digest().joinToString("") { "%02x".format(it) }

        fun sha(f: File): String {
            val d = MessageDigest.getInstance("SHA-256")
            f.inputStream().use { i -> val b = ByteArray(1 shl 16); while (true) { val n = i.read(b); if (n < 0) break; d.update(b, 0, n) } }
            return hex(d)
        }
    }
}
