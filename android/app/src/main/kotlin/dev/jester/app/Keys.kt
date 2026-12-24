package dev.jester.app

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import dev.jester.agent.Redact

/**
 * API keys, encrypted with a key that lives in the Android Keystore (EncryptedSharedPreferences). Keys are
 * excluded from backups (see data_extraction_rules.xml), never logged (every log line is redacted and each key
 * read here is registered with [Redact]), and only handed to the agent through [get].
 */
class Keys(context: Context) {
    private val prefs: SharedPreferences = EncryptedSharedPreferences.create(
        context, "jester_keys",
        MasterKey.Builder(context).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
        EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    /** The key stored under an env-style name such as OPENROUTER_API_KEY, or null. */
    fun get(name: String): String? = prefs.getString(name, null)?.trim()?.ifEmpty { null }?.also { Redact.remember(it) }

    fun set(name: String, value: String) {
        val v = value.trim()
        if (v.isEmpty()) remove(name) else { Redact.remember(v); prefs.edit().putString(name, v).apply() }
    }

    fun remove(name: String) = prefs.edit().remove(name).apply()
    fun has(name: String): Boolean = get(name) != null
    fun names(): Set<String> = prefs.all.keys.filter { !it.startsWith("\u0000") }.toSet()

    /** The key Jester's own files are encrypted with, made once and kept here. It never leaves the phone. */
    fun dataKey(): ByteArray {
        val name = "\u0000data"
        val have = prefs.getString(name, null)
        if (have != null) return java.util.Base64.getDecoder().decode(have)
        val made = ByteArray(32).also { java.security.SecureRandom().nextBytes(it) }
        prefs.edit().putString(name, java.util.Base64.getEncoder().encodeToString(made)).commit()
        return made
    }

    /** Last four characters, for showing that a key is set without showing it. */
    fun hint(name: String): String? = get(name)?.let { "…" + it.takeLast(4) }
}
