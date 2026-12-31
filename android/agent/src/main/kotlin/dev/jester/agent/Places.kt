package dev.jester.agent

import java.io.File
import java.util.Locale
import kotlin.math.asin
import kotlin.math.cos
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * The places you saved for "when I get home, …". Only these points are kept, encrypted on the phone; where you are and where you
 * have been isn't. No model and no website gets them.
 */
class Places(private val file: File) {
    data class Place(val name: String, val lat: Double, val lon: Double, val inside: Boolean? = null)

    var all: List<Place> = read()
        private set

    private fun read(): List<Place> = runCatching {
        Json.parse(Vault.read(file)).asMap()!!.list("places").mapNotNull { p0 ->
            val p = p0.asMap() ?: return@mapNotNull null
            Place(p.str("name"), p.num("lat")!!.toDouble(), p.num("lon")!!.toDouble(), p["inside"] as? Boolean).takeIf { it.name.isNotEmpty() }
        }
    }.getOrDefault(emptyList())

    private fun write(now: List<Place>): Boolean {
        val ok = Vault.write(file, Json.write(mapOf("places" to now.map { mapOf("name" to it.name, "lat" to it.lat, "lon" to it.lon, "inside" to it.inside) })))
        if (ok) all = now
        return ok
    }

    /** null: saved. Otherwise what is wrong. A name that exists moves to the new point. */
    @Synchronized fun save(name0: String, lat: Double, lon: Double): String? {
        val name = Schedules.placeName(name0.trim().split(Regex("\\s+")).joinToString(" "))
        if (Memory.words(name).isEmpty() || name.length > 40) return "Give the place a short name, like “home”."
        val rest = all.filter { !same(it.name, name) }
        if (rest.size >= MOST) return "There are already $MOST places; delete one first."
        return if (write(rest + Place(name, lat, lon, true))) null else "I couldn't save that place."
    }

    @Synchronized fun remove(name: String) { write(all.filter { !same(it.name, name) }) }
    fun find(name: String): Place? = Schedules.placeName(name).let { n -> all.firstOrNull { same(it.name, n) } }

    /** The phone says you are inside or outside now. True if that is news: you have just arrived, or just left. */
    @Synchronized fun now(name: String, inside: Boolean): Boolean {
        val p = find(name) ?: return false
        if (p.inside == inside) return false
        write(all.map { if (it === p) it.copy(inside = inside) else it })
        return p.inside != null
    }

    companion object {
        const val RADIUS_M = 150f
        const val MOST = 20
        private fun same(a: String, b: String) = a.lowercase(Locale.ROOT) == b.lowercase(Locale.ROOT)

        fun metres(aLat: Double, aLon: Double, bLat: Double, bLon: Double): Double {
            val r = Math.PI / 180
            val h = sin((bLat - aLat) * r / 2).pow(2) + cos(aLat * r) * cos(bLat * r) * sin((bLon - aLon) * r / 2).pow(2)
            return 2 * 6_371_000 * asin(sqrt(h))
        }
    }
}
