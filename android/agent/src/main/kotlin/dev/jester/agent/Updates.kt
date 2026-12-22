package dev.jester.agent

import okhttp3.OkHttpClient
import okhttp3.Request

/** Is there a newer Jester? Asks GitHub only when you tap: nothing is checked, sent or installed by itself. (updates.py) */
object Updates {
    const val REPO = "Projectmonetspace/Jester"
    const val API = "https://api.github.com/repos/$REPO/releases/latest"
    private val VERSION = Regex("""v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})(?:[-+.].*)?""")

    /** [0, 6, 0] for "v0.6.0" and "0.6.0-dev"; empty for anything else. */
    fun parts(version: String): List<Int> =
        VERSION.matchEntire(version)?.groupValues?.drop(1)?.map { it.toInt() } ?: emptyList()

    fun page(version: String) = "https://github.com/$REPO/releases/tag/v$version"

    /** What to tell you, and the page to open (or ""). The link is built from numbers only. */
    fun check(http: OkHttpClient, have: String, url: String = API): Pair<String, String> {
        val found = try {
            val req = Request.Builder().url(url).header("User-Agent", "jester").header("Accept", "application/vnd.github+json").build()
            http.newCall(req).execute().use { r ->
                if (r.isSuccessful) parts((Json.parse(r.body?.string() ?: "") as? Map<*, *>)?.get("tag_name")?.toString() ?: "") else emptyList()
            }
        } catch (e: Exception) { emptyList() }
        if (found.isEmpty()) return "Couldn't ask GitHub for the newest version." to ""
        val now = parts(have)
        val newer = (0..2).map { found[it] - (now.getOrElse(it) { 0 }) }.firstOrNull { it != 0 }?.let { it > 0 } ?: false
        val new = found.joinToString(".")
        return if (newer) "Jester $new is out. You have $have." to page(new) else "You have the newest version ($have)." to ""
    }
}
