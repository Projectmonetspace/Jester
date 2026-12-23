package dev.jester.app

import android.graphics.Bitmap
import android.graphics.Rect
import android.util.Base64
import dev.jester.agent.EncodedImage
import dev.jester.agent.Grey
import dev.jester.agent.ScreenImage
import java.io.ByteArrayOutputStream
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * A screenshot as the agent sees it. [bitmap] is a software ARGB_8888 copy (hardware bitmaps cannot be read);
 * [notTheApp] are the parts that change by themselves (the clock) or are Jester's own.
 */
class BitmapImage(val bitmap: Bitmap, private val notTheApp: List<Rect> = emptyList()) : ScreenImage {
    override val width: Int get() = bitmap.width
    override val height: Int get() = bitmap.height

    override fun encode(maxEdge: Int, format: String, quality: Int): EncodedImage {
        val scale = min(1.0, maxEdge.toDouble() / max(width, height))
        val b = if (scale < 1.0) Bitmap.createScaledBitmap(bitmap, max(1, (width * scale).roundToInt()), max(1, (height * scale).roundToInt()), true) else bitmap
        val (fmt, mime) = when (format.lowercase()) {
            "png" -> Bitmap.CompressFormat.PNG to "image/png"
            "webp" -> Bitmap.CompressFormat.WEBP_LOSSY to "image/webp"
            else -> Bitmap.CompressFormat.JPEG to "image/jpeg"
        }
        val out = ByteArrayOutputStream()
        b.compress(fmt, quality, out)
        val enc = EncodedImage(Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP), mime, b.width, b.height)
        if (b !== bitmap) b.recycle()
        return enc
    }

    override fun blackout(parts: List<IntArray>): ScreenImage {
        val copy = bitmap.copy(Bitmap.Config.ARGB_8888, true)
        val c = android.graphics.Canvas(copy)
        val black = android.graphics.Paint().apply { color = android.graphics.Color.BLACK }
        for ((x, y, w, h) in parts) c.drawRect(x - 2f, y - 2f, x + w + 2f, y + h + 2f, black)
        return BitmapImage(copy, notTheApp)
    }

    override fun crop(x: Int, y: Int, w: Int, h: Int): ScreenImage = BitmapImage(Bitmap.createBitmap(bitmap, x, y, w, h))

    override fun grey(): Grey {
        val w = Grey.WIDTH
        val h = max(1, (height.toDouble() * w / width).roundToInt())
        val small = Bitmap.createScaledBitmap(bitmap, w, h, true)
        val px = IntArray(w * h).also { small.getPixels(it, 0, w, 0, 0, w, h) }
        if (small !== bitmap) small.recycle()
        for (i in px.indices) px[i] = luma(px[i])
        val s = w.toDouble() / width
        for (r in notTheApp) {
            val left = max(0, floor(r.left * s).toInt()); val right = min(w, ceil(r.right * s).toInt())
            for (y in max(0, floor(r.top * s).toInt()) until min(h, ceil(r.bottom * s).toInt()))
                if (left < right) px.fill(-1, y * w + left, y * w + right)
        }
        return Grey(w, h, px)
    }

    /**
     * Same fingerprint as jester_core.observe.frames.dhash: a 16x16 difference hash (edges, layout) then an 8x8
     * average hash (brightness per region), as 80 hex characters.
     */
    override fun dhash(): String {
        val bits = StringBuilder(320)
        val small = Bitmap.createScaledBitmap(bitmap, 17, 16, true)
        val px = IntArray(17 * 16).also { small.getPixels(it, 0, 17, 0, 0, 17, 16) }.map(::luma)
        small.recycle()
        for (y in 0 until 16) for (x in 0 until 16) bits.append(if (px[y * 17 + x] > px[y * 17 + x + 1]) '1' else '0')
        val tiny = Bitmap.createScaledBitmap(bitmap, 8, 8, true)
        val t = IntArray(64).also { tiny.getPixels(it, 0, 8, 0, 0, 8, 8) }.map(::luma)
        tiny.recycle()
        val mean = t.sum() / 64.0
        for (v in t) bits.append(if (v > mean) '1' else '0')
        return bits.chunked(4).joinToString("") { Integer.toHexString(it.toInt(2)) }
    }

    companion object {
        /** PIL's "L" conversion: L = R*299/1000 + G*587/1000 + B*114/1000. */
        private fun luma(c: Int): Int = (((c shr 16) and 0xff) * 299 + ((c shr 8) and 0xff) * 587 + (c and 0xff) * 114) / 1000

        /**
         * Paint over our own overlay windows so the model never sees the HUD: each rect is filled with the
         * average colour of a thin strip around it (the same trick as the desktop capture).
         */
        fun mask(bitmap: Bitmap, rects: List<Rect>, sx: Float, sy: Float) {
            for (r0 in rects) {
                val r = Rect((r0.left * sx).toInt(), (r0.top * sy).toInt(), (r0.right * sx).toInt(), (r0.bottom * sy).toInt())
                if (!r.intersect(0, 0, bitmap.width, bitmap.height) || r.isEmpty) continue
                val samples = mutableListOf<Int>()
                fun strip(x0: Int, y0: Int, x1: Int, y1: Int) {
                    val a = Rect(x0, y0, x1, y1)
                    if (!a.intersect(0, 0, bitmap.width, bitmap.height) || a.isEmpty) return
                    val step = max(1, max(a.width(), a.height()) / 24)
                    var x = a.left
                    while (x < a.right) { var y = a.top; while (y < a.bottom) { samples += bitmap.getPixel(x, y); y += step }; x += step }
                }
                strip(r.left, r.top - 4, r.right, r.top); strip(r.left, r.bottom, r.right, r.bottom + 4)
                strip(r.left - 4, r.top, r.left, r.bottom); strip(r.right, r.top, r.right + 4, r.bottom)
                val fill = if (samples.isEmpty()) 0xFF808080.toInt() else {
                    val n = samples.size
                    val rr = samples.sumOf { (it shr 16) and 0xff } / n; val gg = samples.sumOf { (it shr 8) and 0xff } / n; val bb = samples.sumOf { it and 0xff } / n
                    (0xFF shl 24) or (rr shl 16) or (gg shl 8) or bb
                }
                val row = IntArray(r.width()) { fill }
                for (y in r.top until r.bottom) bitmap.setPixels(row, 0, r.width(), r.left, y, r.width(), 1)
            }
        }
    }
}
