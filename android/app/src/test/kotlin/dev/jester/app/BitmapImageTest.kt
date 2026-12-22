package dev.jester.app

import android.app.Application
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Rect
import dev.jester.agent.FrameGate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** What counts as "something changed" on real bitmaps the size a phone's screenshot has (576 x 1280). */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(application = Application::class)
class BitmapImageTest {
    private val clock = Rect(0, 0, 576, 42)

    private fun shot(clockSays: String = "10:41", file: Boolean = true, cursor: Boolean = false): BitmapImage {
        val b = Bitmap.createBitmap(576, 1280, Bitmap.Config.ARGB_8888)
        val c = Canvas(b)
        val p = Paint().apply { color = Color.BLACK; textSize = 28f }
        c.drawColor(Color.WHITE)
        c.drawText(clockSays, 30f, 32f, p)
        c.drawText("Downloads", 30f, 120f, p)
        // a folder with 5 x 6 files in it, one of them small
        val icon = Paint().apply { color = Color.rgb(70, 110, 200) }
        for (row in 0 until 6) for (col in 0 until 5) c.drawRect(30f + col * 110, 220f + row * 170, 100f + col * 110, 300f + row * 170, icon)
        if (file) c.drawRect(300f, 1230f, 324f, 1256f, icon)
        if (cursor) c.drawRect(60f, 300f, 63f, 338f, p)
        return BitmapImage(b, listOf(clock))
    }

    @Test fun aFileLeavingAFolderIsAChangeThatTheFingerprintMisses() {
        val a = shot(); val b = shot(file = false)
        assertTrue(FrameGate.hamming(a.dhash(), b.dhash()) <= FrameGate().threshold)
        assertTrue(FrameGate.smallChange(a.grey(), b.grey()))
    }

    @Test fun theClockAndTheCursorAreNot() {
        assertFalse(FrameGate.smallChange(shot().grey(), shot(clockSays = "11:58").grey()))
        assertFalse(FrameGate.smallChange(shot().grey(), shot(cursor = true).grey()))
        val g = shot().grey()
        assertEquals(320 to 711, g.width to g.height)
        assertEquals(-1, g.px[5 * 320 + 20])
        assertEquals(255, g.px[60 * 320 + 5])
    }
}
