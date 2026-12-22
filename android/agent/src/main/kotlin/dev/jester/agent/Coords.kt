package dev.jester.agent

import java.math.BigDecimal
import java.math.RoundingMode
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Coordinate conventions: whatever a model emits becomes 0..1 screen fractions.
 * See spec/models/catalog.json "coord_conventions" and jester_core/grounding/coords.py.
 */
object Coords {
    // smart_resize constants published in bytedance/UI-TARS README_coordinates.md (Apache-2.0).
    const val IMAGE_FACTOR = 28
    const val MIN_PIXELS = 100 * 28 * 28
    const val MAX_PIXELS = 16384 * 28 * 28
    const val MAX_RATIO = 200

    val CONVENTIONS = listOf("none", "norm1", "norm1000", "norm1000_yx", "pixels_sent", "pixels_qwen_resized")

    /** (h, w) the Qwen-VL preprocessor resizes an image to. Same maths as the UI-TARS reference. */
    fun smartResize(height: Int, width: Int, factor: Int = IMAGE_FACTOR,
                    minPixels: Int = MIN_PIXELS, maxPixels: Int = MAX_PIXELS): Pair<Int, Int> {
        require(max(height, width).toDouble() / min(height, width) <= MAX_RATIO) { "aspect ratio over $MAX_RATIO" }
        var hBar = max(factor, pyRound(height.toDouble() / factor).toInt() * factor)
        var wBar = max(factor, pyRound(width.toDouble() / factor).toInt() * factor)
        if (hBar.toLong() * wBar > maxPixels) {
            val beta = sqrt(height.toDouble() * width / maxPixels)
            hBar = floor(height / beta / factor).toInt() * factor
            wBar = floor(width / beta / factor).toInt() * factor
        } else if (hBar.toLong() * wBar < minPixels) {
            val beta = sqrt(minPixels / (height.toDouble() * width))
            hBar = ceil(height * beta / factor).toInt() * factor
            wBar = ceil(width * beta / factor).toInt() * factor
        }
        return hBar to wBar
    }

    private fun clamp(v: Double) = min(1.0, max(0.0, v))

    /** Some models give each axis as a range, {"x": [658, 659], "y": [530, 531]}: its middle. Else [v] as it is. */
    fun middle(v: Any?): Any? = (v as? List<*>)?.takeIf { it.size in 1..2 && it.all { n -> n is Number } }
        ?.map { (it as Number).toDouble() }?.average() ?: v

    /**
     * A point [x, y] (or a box [x1, y1, x2, y2]) to (fx, fy) in 0..1. For norm1000_yx the order is
     * [y, x] / [ymin, xmin, ymax, xmax]. [imageSize] is (width, height) of the image the model saw.
     */
    fun toFraction(values: List<Double>, convention: String, imageSize: Pair<Int, Int>? = null): Pair<Double, Double> {
        var vals = values
        if (vals.size == 4) vals = listOf((vals[0] + vals[2]) / 2, (vals[1] + vals[3]) / 2)
        if (vals.size != 2) throw IllegalArgumentException("expected 2 or 4 numbers, got ${values.size}")
        val (p, q) = vals
        if (convention == "norm1000_yx") return clamp(q / 1000) to clamp(p / 1000)
        var conv = convention
        if (conv == "none" || conv == "norm1") {
            if (p <= 1 && q <= 1) return clamp(p) to clamp(q)
            // Asked for fractions but sent bigger numbers: most models that do this use 0..1000;
            // anything larger can only be pixels of the image it saw.
            if (p <= 1000 && q <= 1000) return clamp(p / 1000) to clamp(q / 1000)
            conv = "pixels_sent"
        }
        if (conv == "norm1000") return clamp(p / 1000) to clamp(q / 1000)
        val (w, h) = imageSize ?: throw IllegalArgumentException("$conv needs the image size")
        return when (conv) {
            "pixels_sent" -> clamp(p / w) to clamp(q / h)
            "pixels_qwen_resized" -> {
                val (rh, rw) = smartResize(h, w)
                clamp(p / rw) to clamp(q / rh)
            }
            else -> throw IllegalArgumentException("unknown coordinate convention '$convention'")
        }
    }

    /** Fractions to integer screen pixels, kept inside the screen. */
    fun toPixels(fx: Double, fy: Double, screen: Pair<Int, Int>): Pair<Int, Int> {
        val (w, h) = screen
        return min(w - 1, max(0, pyRound(fx * w).toInt())) to min(h - 1, max(0, pyRound(fy * h).toInt()))
    }
}

/** Python's round(x): ties to even. */
fun pyRound(x: Double): Double = Math.rint(x)

/** Python's round(x, n) for doubles: exact decimal value, ties to even. */
fun pyRound(x: Double, digits: Int): Double =
    if (!x.isFinite()) x else BigDecimal(x).setScale(digits, RoundingMode.HALF_EVEN).toDouble()
