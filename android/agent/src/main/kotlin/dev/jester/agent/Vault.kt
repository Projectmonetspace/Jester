package dev.jester.agent

import java.io.File
import java.io.IOException
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

/**
 * What Jester keeps on the phone (memory, tasks, schedules, skills, logs), encrypted with AES-256-GCM. The app gives the key,
 * which it keeps encrypted by the Android Keystore. Without a key (the tests of this module) files are plain. A plain file
 * from an earlier version is read as it is and encrypted the next time it is written.
 */
object Vault {
    private const val LINE = "J1:"
    private val random = SecureRandom()
    @Volatile private var key: SecretKeySpec? = null

    fun use(bytes: ByteArray?) { key = bytes?.let { require(it.size == 32); SecretKeySpec(it, "AES") } }
    val on: Boolean get() = key != null

    /** [name] ties the text to its place: one file can't be put in the place of another. */
    fun seal(text: String, name: String): String {
        val k = key ?: return text
        val nonce = ByteArray(12).also(random::nextBytes)
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, k, GCMParameterSpec(128, nonce)); updateAAD(name.toByteArray()) }
        return LINE + Base64.getEncoder().encodeToString(nonce + c.doFinal(text.toByteArray()))
    }

    /** Throws IOException when it was changed or has another key. */
    fun open(text: String, name: String): String {
        if (!text.startsWith(LINE)) return text
        val k = key ?: throw IOException("$name is encrypted and its key isn't here")
        return try {
            val raw = Base64.getDecoder().decode(text.substring(LINE.length).trim())
            val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.DECRYPT_MODE, k, GCMParameterSpec(128, raw, 0, 12)); updateAAD(name.toByteArray()) }
            String(c.doFinal(raw, 12, raw.size - 12))
        } catch (e: java.security.GeneralSecurityException) { throw IOException("$name can't be decrypted", e) }
        catch (e: IllegalArgumentException) { throw IOException("$name can't be decrypted", e) }
    }

    internal fun read(file: File): String = open(file.readText(), file.name)

    /** Never over a file that can't be read: that one is kept beside it. */
    internal fun write(file: File, text: String): Boolean {
        if (key != null && file.exists()) try { read(file) } catch (e: IOException) { file.renameTo(File(file.path + ".locked-" + System.currentTimeMillis())) }
        return writeAtomically(file, seal(text, file.name))
    }
}
