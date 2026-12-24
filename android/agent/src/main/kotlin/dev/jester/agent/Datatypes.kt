package dev.jester.agent

/** One accessibility element. Bounds are x, y, w, h in screen pixels. Same fields as jester_core.Element. */
data class Element(
    val id: Int,
    val role: String,
    val bounds: List<Double>,
    val name: String = "",
    val value: String = "",
    val description: String = "",
    val enabled: Boolean = true,
    val focused: Boolean = false,
    val editable: Boolean = false,
    val clickable: Boolean = false,
    val checked: Boolean? = null,
    val password: Boolean = false,
    val selected: Boolean = false,
    val nativeId: String = "",
    /** A password field with something in it: never what, and false also when nobody can tell. */
    val filled: Boolean = false,
) {
    val center: Pair<Double, Double> get() = bounds[0] + bounds[2] / 2 to bounds[1] + bounds[3] / 2

    fun label(): String = name.ifEmpty { description.ifEmpty { value } }.trim()

    fun toMap(): Map<String, Any?> = buildMap {
        put("id", id.toLong()); put("role", role); put("bounds", bounds)
        if (name.isNotEmpty()) put("name", name)
        if (value.isNotEmpty()) put("value", value)
        if (description.isNotEmpty()) put("description", description)
        if (nativeId.isNotEmpty()) put("native_id", nativeId)
        put("enabled", enabled); put("focused", focused); put("editable", editable)
        put("clickable", clickable); put("password", password); put("selected", selected)
        if (filled) put("filled", true)
        if (checked != null) put("checked", checked)
    }

    companion object {
        fun fromMap(d: Map<String, Any?>): Element = Element(
            id = (d["id"] as Number).toInt(),
            role = d.str("role", "other"),
            bounds = d.list("bounds").map { (it as Number).toDouble() },
            name = d.str("name"), value = d.str("value"), description = d.str("description"),
            enabled = d.bool("enabled", true), focused = d.bool("focused"), editable = d.bool("editable"),
            clickable = d.bool("clickable"), checked = d["checked"] as? Boolean, password = d.bool("password"),
            selected = d.bool("selected"), nativeId = d.str("native_id"), filled = d.bool("filled"),
        )
    }
}

/** A screenshot the platform owns (an Android Bitmap, a test fake). The loop only asks these questions. */
interface ScreenImage {
    val width: Int
    val height: Int

    /** Downscale so the longest edge is at most [maxEdge], then compress. */
    fun encode(maxEdge: Int, format: String, quality: Int): EncodedImage

    /** The same picture with these [x, y, w, h] parts black. */
    fun blackout(parts: List<IntArray>): ScreenImage = this

    /** 64-bit difference hash as 16 hex characters, for change detection. */
    fun dhash(): String

    /** The part of the screenshot at ([x], [y]) sized [w] x [h], for a zoomed second look; null if unsupported. */
    fun crop(x: Int, y: Int, w: Int, h: Int): ScreenImage? = null

    /** The screenshot small and in grey, for changes the fingerprint can't see; null if unsupported. */
    fun grey(): Grey? = null
}

/** Brightness 0..255 per pixel, row by row; -1 = not the app's (the status bar, Jester's own panel): never compared. */
class Grey(val width: Int, val height: Int, val px: IntArray) {
    companion object { const val WIDTH = 320 }
}

class EncodedImage(val base64: String, val mime: String, val width: Int, val height: Int)

class Observation(
    val platform: String,
    val width: Int,
    val height: Int,
    val elements: List<Element> = emptyList(),
    val timestamp: Double = 0.0,
    val app: String = "",
    val windowTitle: String = "",
    val a11yAvailable: Boolean = true,
    val image: ScreenImage? = null,
    var frameHash: String = "",
    var changed: Boolean = true,
    val scale: Double = 1.0,
) {
    fun element(id: Int): Element? = elements.firstOrNull { it.id == id }
    fun focused(): Element? = elements.firstOrNull { it.focused }
}

data class ActionResult(val ok: Boolean, val error: String = "", val data: Map<String, Any?> = emptyMap())
