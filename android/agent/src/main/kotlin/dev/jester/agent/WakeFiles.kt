package dev.jester.agent

import okhttp3.OkHttpClient
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.ZipFile

/**
 * The files of the on-device wake word, an optional download into the app's private folder: Vosk's library for this
 * phone's processor, its small English model, and its small Hindi one if you also speak Hindi. Fixed versions, https only,
 * and every file is checked against spec/wake.json when it arrives and again each time before it is loaded.
 */
class WakeFiles(private val dir: File, private val abis: List<String>, client: OkHttpClient = OkHttpClient(),
                private val spec: Map<String, Any?> = Spec.loadJson("wake.json")) {
    private val web = Download(client)
    private val lib get() = spec.map("android_library")
    private fun model(hindi: Boolean) = spec.map("models").map(if (hindi) "hi" else "en")
    private val abi: String? get() = abis.firstOrNull { it in lib.map("files") }
    private val library get() = File(dir, "libvosk.so")
    private fun folder(hindi: Boolean) = File(dir, model(hindi).str("folder"))
    private fun files(hindi: Boolean) = model(hindi).map("files").mapValues { "${it.value}" }

    /** Whether this phone's processor has a build of the detector. */
    val supported get() = abi != null

    /** The files are here (they are checked when they are opened). */
    fun here(hindi: Boolean = false) = library.isFile && files(false).keys.all { File(folder(false), it).isFile } &&
        (!hindi || files(true).keys.all { File(folder(true), it).isFile })

    /** How much a download is, in MB. */
    fun megabytes(hindi: Boolean): Int = Math.round((if (hindi) model(true).num("bytes")!! else lib.num("bytes")!! + model(false).num("bytes")!!) / 1e6).toInt()

    /** Get the detector, or with [hindi] the Hindi model for it. Nothing is kept unless every check passes. */
    @Throws(WakeUnavailable::class)
    fun fetch(hindi: Boolean, onProgress: (Double) -> Unit = {}) {
        val tmp = File(dir, "new")
        tmp.deleteRecursively()
        if (!tmp.mkdirs()) throw WakeUnavailable("There is no room for the files on this phone.")
        try {
            val whole = if (hindi) model(true).num("bytes")!! else lib.num("bytes")!! + model(false).num("bytes")!!
            var done = 0.0
            fun get(what: Map<String, Any?>): File {
                val f = File(tmp, "download")
                val size = what.num("bytes")!!
                val urls = listOf(what.str("url"), what.str("mirror")).filter { it.isNotEmpty() }
                for ((i, url) in urls.withIndex()) {
                    try { web.get(url, f, size.toLong(), what.str("sha256")) { onProgress((done + it) / whole) }; break }
                    catch (e: IOException) {
                        f.delete()
                        if (i == urls.lastIndex) throw WakeUnavailable("The download failed: ${e.message ?: e.javaClass.simpleName}. Try again.", e)
                    }
                }
                done += size
                return f
            }
            if (!hindi) {
                val want = abi ?: throw WakeUnavailable("The detector doesn't run on this phone's processor.")
                val so = File(tmp, library.name)
                ZipFile(get(lib)).use { z ->
                    (z.getEntry("jni/$want/libvosk.so") ?: throw changed()).let { e -> z.getInputStream(e).use { i -> so.outputStream().use { i.copyTo(it) } } }
                }
                if (sha(so) != lib.map("files").str(want)) throw changed()
                so.setReadOnly()                                         // newer Android only loads a library that can't be written
                put(so, library)
            }
            val ready = File(tmp, "model")
            unpack(get(model(hindi)), ready, model(hindi).str("name"), files(hindi).keys)
            if (!intact(ready, files(hindi))) throw changed()
            put(ready, folder(hindi))
        } catch (e: Download.Refused) {
            throw WakeUnavailable(e.message!!)
        } catch (e: IOException) {
            throw WakeUnavailable("The files couldn't be saved: ${e.message ?: e.javaClass.simpleName}.", e)
        } finally { tmp.deleteRecursively() }
    }

    private fun changed() = Download.changed()

    private fun put(from: File, to: File) {
        to.deleteRecursively()
        if (!from.renameTo(to)) throw IOException("no room")
    }

    /** Check every file, then start the detector. A changed file is never loaded: the download is thrown away. */
    @Throws(WakeUnavailable::class)
    @JvmOverloads
    fun open(word: String, hindi: Boolean, stops: List<String> = emptyList(), engine: (File, File) -> WakeEngine = ::Vosk): LocalEars {
        if (!here()) throw WakeUnavailable("The on-device wake word needs its files (${megabytes(false)} MB, once).")
        val want = abi ?: throw WakeUnavailable("The detector doesn't run on this phone's processor.")
        if (sha(library) != lib.map("files").str(want) || !intact(folder(false), files(false))) {
            delete()
            throw WakeUnavailable("The wake word files on this phone were changed or damaged, so Jester deleted them. Get them again in Settings → Hands-free.")
        }
        val second = hindi && here(true)
        if (second && !intact(folder(true), files(true))) {
            folder(true).deleteRecursively()
            throw WakeUnavailable("The Hindi stop word files were changed or damaged, so Jester deleted them. Get them again in Settings → Hands-free.")
        }
        val en = engine(library, folder(false))
        val hi = if (second) try { engine(library, folder(true)) } catch (e: Exception) { en.close(); throw e } else null
        return LocalEars(word, en, hi, stops)
    }

    fun delete() { dir.deleteRecursively() }

    companion object {
        fun sha(f: File) = Download.sha(f)

        fun intact(folder: File, files: Map<String, String>) = try { files.all { (f, s) -> sha(File(folder, f)) == s } } catch (e: IOException) { false }

        /** Unpack only the [wanted] files of Vosk's model. Its language graph (a third of it) stays out; the word list inside that is kept. */
        fun unpack(archive: File, dest: File, name: String, wanted: Collection<String>) = ZipFile(archive).use { z ->
            for (f in wanted) {
                val to = File(dest, f)
                to.parentFile!!.mkdirs()
                fun read(n: String): InputStream = z.getInputStream(z.getEntry("$name/$n") ?: throw IOException("$n is missing"))
                when (f) {
                    "graph/words.txt" -> to.writeBytes(words(read(GRAPH).use { it.readBytes() }))
                    GRAPH -> to.writeBytes(emptyGraph())
                    else -> read(f).use { i -> to.outputStream().use { i.copyTo(it) } }
                }
            }
        }

        private const val GRAPH = "graph/Gr.fst"
        private const val FST = 2125659606
        private const val SYMBOLS = 2125658996

        /** An OpenFst graph with no states: Vosk reads it at start, and the wake word never uses it. */
        private fun emptyGraph(): ByteArray {
            val b = ByteBuffer.allocate(4 + 4 + 6 + 4 + 8 + 8 + 8 + 24).order(ByteOrder.LITTLE_ENDIAN)
            b.putInt(FST).putInt(6).put("vector".toByteArray()).putInt(8).put("standard".toByteArray())
            b.putInt(2).putInt(0).putLong(3).putLong(-1).putLong(0).putLong(0)
            return b.array()
        }

        /** The word list stored in an OpenFst file, as "word number" lines. */
        internal fun words(fst: ByteArray): ByteArray {
            val b = ByteBuffer.wrap(fst).order(ByteOrder.LITTLE_ENDIAN)
            fun text() = ByteArray(b.getInt()).also { b.get(it) }
            if (b.getInt() != FST) throw IOException("not a model")
            text(); text()
            b.position(b.position() + 4 + 4 + 8 + 3 * 8)                  // version, flags, properties, start, states, arcs
            if (b.getInt() != SYMBOLS) throw IOException("not a model")
            text(); b.getLong()
            val out = ByteArrayOutputStream()
            repeat(b.getLong().toInt()) { out.write(text()); out.write(" ${b.getLong()}\n".toByteArray()) }
            return out.toByteArray()
        }
    }
}
