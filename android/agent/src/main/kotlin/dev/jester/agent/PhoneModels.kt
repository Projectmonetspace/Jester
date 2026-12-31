package dev.jester.agent

import com.google.ai.edge.litertlm.LiteRtLmJni
import com.google.ai.edge.litertlm.SamplerConfig
import com.google.ai.edge.litertlm.ThinkingConfig
import okhttp3.OkHttpClient
import java.io.File
import java.io.IOException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.zip.ZipFile

/** The model on the phone can't be fetched or started; the message says why, for you. */
class PhoneUnavailable(message: String, cause: Throwable? = null) : Exception(message, cause)

/** One model of spec/phone_models.json. [steps]: it can work the phone too, not only answer. */
class PhoneModel internal constructor(m: Map<String, Any?>) {
    val id = m.str("id")
    val name = m.str("name")
    val by = m.str("by")
    val what = m.str("what")
    val steps = truthy(m["steps"])
    val ramGb = m.num("ram_gb")!!.toInt()
    val freeRamMb = m.num("free_ram_mb")!!.toInt()
    internal val url = m.str("url")
    internal val bytes = m.num("bytes")!!.toLong()
    internal val sha256 = m.str("sha256")
    /** What the engine writes beside it when it first starts. */
    internal val extra = m.num("extra_bytes")!!.toLong()
    val ref get() = "phone:$id"

    /** Android counts a "6 GB" phone as a little under 6. */
    fun fits(totalRamBytes: Long) = totalRamBytes >= (ramGb - 0.7) * 1e9
}

/** A model that is ready to answer. */
interface PhoneEngine : AutoCloseable {
    class Reply(val text: String, val tokens: Int)
    /** [schema]: the JSON form the answer must have. Blocks; [stopped] ends it with [Cancelled]. */
    fun reply(system: String, user: String, schema: String?, maxTokens: Int, stopped: () -> Boolean): Reply
}

/**
 * The files of the models that run on this phone, each an optional download into the app's private folder: Google's engine for the
 * phone's processor, and the model. Every file is checked against spec/phone_models.json when it arrives, and the engine again each
 * time before it is loaded. A download goes on where it stopped.
 */
class PhoneModels(private val dir: File, private val abis: List<String>, client: OkHttpClient = OkHttpClient(),
                  internal val spec: Map<String, Any?> = Spec.loadJson("phone_models.json"),
                  /** Room left for the app, in bytes. */
                  private val free: (File) -> Long = { it.usableSpace }) {
    private val web = Download(client)
    val list = spec.list("models").mapNotNull { it.asMap() }.map { PhoneModel(it) }
    private val libs = spec.map("engine").list("libraries").mapNotNull { it.asMap() }
    private val abi: String? get() = abis.firstOrNull { a -> libs.all { a in it.map("files") } }
    private val engineDir get() = File(dir, "engine")
    private fun folder(id: String) = File(dir, id)
    private fun file(m: PhoneModel) = File(folder(m.id), "model.litertlm")
    private fun part(m: PhoneModel) = File(folder(m.id), "model.part")
    private fun engineHere() = libs.all { File(engineDir, it.str("name")).isFile }

    /** Whether this phone's processor can run them. */
    val supported get() = abi != null

    fun model(id: String): PhoneModel? = list.firstOrNull { it.id == id }
    fun here(id: String): Boolean = model(id)?.let { engineHere() && file(it).length() == it.bytes } ?: false

    /** How much of it has arrived, 0 to 1, when a download was cut off. */
    fun begun(id: String): Double = model(id)?.let { part(it).length().toDouble() / it.bytes } ?: 0.0

    /** What is still to be downloaded for it, in bytes. */
    fun left(id: String): Long = model(id)!!.let { m -> (if (file(m).length() == m.bytes) 0 else m.bytes - part(m).length()) +
        if (engineHere()) 0 else libs.sumOf { it.num("bytes")!!.toLong() } }

    /** What it takes of this phone's storage once it runs, in bytes. */
    fun size(id: String): Long = model(id)!!.let { it.bytes + it.extra }

    /** Get a model, and the engine if that isn't here yet. Only complete and checked files are ever used. */
    @Throws(PhoneUnavailable::class)
    fun fetch(id: String, stopped: () -> Boolean = { false }, onProgress: (Double) -> Unit = {}) {
        val m = model(id) ?: throw PhoneUnavailable("There is no such model.")
        val want = abi ?: throw PhoneUnavailable("Models don't run on this phone's processor.")
        try {
            if (!folder(id).isDirectory && !folder(id).mkdirs()) throw IOException("no room")
            val need = left(id) + m.extra + SPARE
            if (free(folder(id)) < need) throw PhoneUnavailable("There isn't enough room on this phone: ${gb(need)} must be free.")
            val whole = left(id).coerceAtLeast(1).toDouble()
            val began = part(m).length()
            var done = 0L
            if (!engineHere()) {
                engineDir.mkdirs()
                for (lib in libs) {
                    val zip = File(engineDir, "new")
                    val so = File(engineDir, "new.so")
                    try {
                        web.get(lib.str("url"), zip, lib.num("bytes")!!.toLong(), lib.str("sha256"), stopped = stopped) { onProgress((done + it) / whole) }
                        ZipFile(zip).use { z -> (z.getEntry("jni/$want/${lib.str("name")}") ?: throw Download.changed())
                            .let { e -> z.getInputStream(e).use { i -> so.outputStream().use { i.copyTo(it) } } } }
                        if (Download.sha(so) != lib.map("files").str(want)) throw Download.changed()
                        so.setReadOnly()                                 // newer Android only loads a library that can't be written
                        val to = File(engineDir, lib.str("name"))
                        to.delete()
                        if (!so.renameTo(to)) throw IOException("no room")
                    } finally { zip.delete(); so.delete() }
                    done += lib.num("bytes")!!.toLong()
                }
            }
            if (file(m).length() != m.bytes) {
                web.get(m.url, part(m), m.bytes, m.sha256, resume = true, stopped = stopped) { onProgress(((done + it - began) / whole).coerceIn(0.0, 1.0)) }
                file(m).delete()
                if (!part(m).renameTo(file(m))) throw IOException("no room")
            }
        } catch (e: Download.Refused) {
            throw PhoneUnavailable(e.message!!)
        } catch (e: Download.Stopped) {
            throw PhoneUnavailable("Stopped. What has arrived is kept: start again to go on from there.")
        } catch (e: IOException) {
            throw PhoneUnavailable("The download stopped: ${e.message ?: e.javaClass.simpleName}. What has arrived is kept: try again to go on from there.", e)
        }
    }

    /** Remove a model with everything the engine wrote for it, and the engine with the last one. False: something is still there. */
    fun delete(id: String): Boolean {
        val ok = model(id) != null && folder(id).deleteRecursively()
        if (list.none { folder(it.id).exists() }) dir.deleteRecursively()
        return ok
    }

    /** Remove all of it. */
    fun clear(): Boolean = dir.deleteRecursively()

    /** Check the engine, then start it with this model. A changed library is never loaded. Takes seconds, the first time longer. */
    @Throws(PhoneUnavailable::class)
    @JvmOverloads
    fun open(id: String, engine: (List<File>, File, File, Int) -> PhoneEngine = ::LiteRtLm): PhoneEngine {
        val m = model(id)
        if (m == null || !here(id)) throw PhoneUnavailable("The model isn't on this phone. Get it in Settings → Models → On this phone.")
        val want = abi ?: throw PhoneUnavailable("Models don't run on this phone's processor.")
        val files = libs.map { File(engineDir, it.str("name")) }
        if (libs.indices.any { Download.sha(files[it]) != libs[it].map("files").str(want) }) {
            engineDir.deleteRecursively()
            throw PhoneUnavailable("The files that run the model were changed or damaged, so Jester deleted them. Get them again in Settings → Models → On this phone.")
        }
        val cache = File(folder(id), "cache").apply { mkdirs() }
        return try { engine(files, file(m), cache, spec.num("context")!!.toInt()) }
            catch (e: PhoneUnavailable) { throw e }
            catch (e: Throwable) { throw PhoneUnavailable("${m.name} can't start on this phone (${e.javaClass.simpleName}).", e) }
    }

    companion object {
        private const val SPARE = 300_000_000L
        fun gb(bytes: Long): String = if (bytes < 950_000_000) "${Math.round(bytes / 1e6)} MB" else "%.1f GB".format(java.util.Locale.ROOT, bytes / 1e9)
    }
}

/** Google's LiteRT-LM on the phone's processor. One conversation per question, so nothing of one task is left for the next. */
class LiteRtLm(libs: List<File>, model: File, cache: File, private val context: Int) : PhoneEngine {
    private var engine: Long
    private var stuck = false                   // it didn't end when told: closing it under its feet would crash the app

    init {
        libs.forEach { @Suppress("UnsafeDynamicallyLoadedCode") System.load(it.absolutePath) }
        LiteRtLmJni.nativeSetMinLogSeverity(4)                          // nothing of what you ask in the phone's log
        engine = LiteRtLmJni.nativeCreateEngine(model.absolutePath, "CPU", "", "", context, -1, cache.absolutePath, false, null, "", "", "",
            Runtime.getRuntime().availableProcessors().coerceIn(2, 4), -1, -1, -1, null, null, null, null, null, null, null, null)
        if (engine == 0L) throw IOException("the engine didn't start")
    }

    private fun message(role: String, text: String) = mapOf("role" to role, "content" to listOf(mapOf("type" to "text", "text" to text)))

    @Synchronized
    override fun reply(system: String, user: String, schema: String?, maxTokens: Int, stopped: () -> Boolean): PhoneEngine.Reply {
        if (engine == 0L || stuck) throw IOException("the engine doesn't answer. Restart Jester")
        val calm = ThinkingConfig(false, -1)
        val talk = LiteRtLmJni.nativeCreateConversation(engine, SamplerConfig(1, 1.0, 0.0, 0), Json.write(listOf(message("system", system))), "[]", null,
            NO_THINKING, false, null, null, null, null, false, -1, calm, true, null, null, null)
        val out = StringBuilder()
        val end = CountDownLatch(1)
        var wrong: String? = null
        val told = object : LiteRtLmJni.JniMessageCallback {
            override fun onMessage(messageJson: String) {
                val said = Json.parseOrNull(messageJson).asMap()?.list("content").orEmpty().mapNotNull { it.asMap() }
                synchronized(out) { said.forEach { out.append(it.str("text")) } }
            }
            override fun onDone(statsJson: String?) = end.countDown()
            override fun onError(code: Int, message: String?) { wrong = message ?: "error $code"; end.countDown() }
        }
        var over = false
        var off = false
        var interrupted = false
        try {
            LiteRtLmJni.nativeSendMessageAsync(talk, Json.write(message("user", user)), NO_THINKING, told, null, null, null, null, maxTokens, calm,
                if (schema == null) 0 else JSON_SCHEMA, schema, 0, null)
            var left = 200                                              // 10 s for it to end after a stop
            while (!over && left > 0) {
                over = try { end.await(50, TimeUnit.MILLISECONDS) } catch (e: InterruptedException) { interrupted = true; false }
                if (!over && !off && (interrupted || stopped())) { off = true; LiteRtLmJni.nativeConversationCancelProcess(talk) }
                if (off) left--
            }
            if (off) throw Cancelled()
            wrong?.let { throw IOException(it) }
            return PhoneEngine.Reply(synchronized(out) { out.toString() }.trim(), LiteRtLmJni.nativeConversationGetTokenCount(talk))
        } finally {
            if (over) LiteRtLmJni.nativeDeleteConversation(talk) else stuck = true
            if (interrupted) Thread.currentThread().interrupt()
        }
    }

    @Synchronized
    override fun close() { if (engine != 0L && !stuck) LiteRtLmJni.nativeDeleteEngine(engine); engine = 0L }

    private companion object {
        const val NO_THINKING = """{"enable_thinking":false}"""
        const val JSON_SCHEMA = 2
    }
}
