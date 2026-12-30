package dev.jester.app

import android.app.Activity
import android.app.KeyguardManager
import android.content.Intent
import android.graphics.Bitmap
import android.provider.MediaStore
import dev.jester.agent.CatList
import dev.jester.agent.CatModel
import org.robolectric.Shadows.shadowOf
import dev.jester.agent.AgentConfig
import dev.jester.agent.BudgetExceeded
import dev.jester.agent.FakeProvider
import dev.jester.agent.ProviderError
import dev.jester.agent.Router
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class CameraQuestionTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    private fun config(vision: Boolean = true, images: String = "auto", free: Boolean = true) =
        AgentConfig(mapOf("review" to mapOf("kind" to "openai", "base_url" to "https://camera.example/v1",
            "models" to listOf(mapOf("id" to "eyes", "vision" to vision, "free" to free,
                "price_in" to 10.0, "price_out" to 10.0)))),
            mapOf("planner" to listOf("review:eyes", "other:backup")),
            limits = mapOf("max_cost_usd" to 0.0, "no_task_limit" to false), observation = mapOf("send_image" to images))

    @Test fun singlePreviewSentToReviewedModelOnly() {
        val one = FakeProvider(id = "review", script = listOf("A test object", ProviderError("Down", "fake")))
        val backup = FakeProvider(id = "other")
        val cfg = config()
        assertNull(CameraQuestion.destination(config(vision = false)))
        assertNull(CameraQuestion.destination(config(images = "never")))
        val target = CameraQuestion.destination(cfg)!!
        assertEquals("review:eyes · camera.example", target)
        val router = Router(cfg, providers = mapOf("review" to one, "other" to backup))
        val bitmap = Bitmap.createBitmap(900, 450, Bitmap.Config.ARGB_8888)
        try {
            assertTrue(runCatching { CameraQuestion.ask(router, "changed", bitmap, "Identify") { false } }.isFailure)
            assertTrue(runCatching { CameraQuestion.ask(router, target, bitmap, "Identify") { true } }.isFailure)
            assertTrue(one.requests.isEmpty())
            assertEquals("A test object", CameraQuestion.ask(router, target, bitmap, "Identify") { false })
            val request = one.requests.single()
            assertEquals("eyes", request.model)
            val picture = request.messages.last().images.single()
            assertEquals("image/jpeg", picture.mime)
            assertEquals(768, picture.width)
            assertEquals(384, picture.height)
            assertTrue(runCatching { CameraQuestion.ask(router, target, bitmap, "Second") { false } }.isFailure)
            assertTrue(backup.requests.isEmpty())
        } finally { router.close() }
    }

    @Test fun freeOnlyBlocksPaidImage() {
        val cfg = config(free = false)
        val provider = FakeProvider(id = "review")
        val router = Router(cfg, providers = mapOf("review" to provider))
        val bitmap = Bitmap.createBitmap(64, 64, Bitmap.Config.ARGB_8888)
        try {
            val error = runCatching {
                CameraQuestion.ask(router, CameraQuestion.destination(cfg)!!, bitmap, "Identify") { false }
            }.exceptionOrNull()
            assertTrue(error is BudgetExceeded)
            assertTrue(provider.requests.isEmpty())
        } finally { router.close() }
    }

}

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class CameraPreviewTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Test fun captureOnlyPreviewsAndDiscardReturnsToCameraButton() {
        val app = RuntimeEnvironment.getApplication() as JesterApp
        shadowOf(app.getSystemService(KeyguardManager::class.java)).setKeyguardLocked(false)
        app.prefs.sendImage = "auto"
        app.prefs.choose("planner", listOf("openrouter:test/eyes"),
            CatList(listOf(CatModel("openrouter", "test/eyes", vision = true)), System.currentTimeMillis()))
        val s = Screen { CameraScreen {} }
        try {
            s.tap("Open camera once")
            val shadow = shadowOf(MainActivity.current!!)
            val intent = shadow.nextStartedActivityForResult.intent
            assertEquals(MediaStore.ACTION_IMAGE_CAPTURE, intent.action)
            val bitmap = Bitmap.createBitmap(80, 64, Bitmap.Config.ARGB_8888)
            shadow.receiveResult(intent, Activity.RESULT_OK, Intent().putExtra("data", bitmap))
            s.sees("Send photo and question")
            s.tap("Discard photo")
            s.sees("Open camera once")
            assertTrue("Send photo and question" !in s.texts())
        } finally { s.close() }
    }

}

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class CameraDisabledTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    @Test fun disabledImagesDoNotOfferCapture() {
        val app = RuntimeEnvironment.getApplication() as JesterApp
        app.prefs.sendImage = "never"
        var closed = false
        val s = Screen { CameraScreen { closed = true } }
        try {
            s.sees("Choose a vision-capable primary planner and allow images in Settings first.")
            assertTrue("Open camera once" !in s.texts())
            s.tap("Close and clear")
            assertTrue(closed)
        } finally { s.close() }
    }
}
