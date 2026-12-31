package dev.jester.app

import android.app.ActivityManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.PowerManager
import dev.jester.agent.Spec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import org.robolectric.shadows.ShadowBuild
import org.robolectric.shadows.ShadowNetworkCapabilities
import java.io.File
import java.io.RandomAccessFile

/** Settings → Models → On this phone, and when the model there gets a task. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(qualifiers = "w411dp-h891dp-xhdpi")
class PhoneModelScreenTest {
    companion object { @JvmStatic @org.junit.BeforeClass fun keystore() = FakeKeyStore.install() }

    private val app get() = RuntimeEnvironment.getApplication() as JesterApp
    private val gemma get() = app.phoneModels.model("gemma-4-e2b")!!

    private fun memory(totalGb: Double, freeGb: Double) = shadowOf(app.getSystemService(ActivityManager::class.java)).setMemoryInfo(
        ActivityManager.MemoryInfo().apply { totalMem = (totalGb * 1e9).toLong(); availMem = (freeGb * 1e9).toLong() })

    private fun internet(on: Boolean) = app.getSystemService(ConnectivityManager::class.java).let { net ->
        val caps = ShadowNetworkCapabilities.newInstance()
        if (on) shadowOf(caps).addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        shadowOf(net).setNetworkCapabilities(net.activeNetwork, caps)
    }

    /** Files of the right size that take no room: they are only checked when they arrive and when the engine starts. */
    private fun pretendModel(id: String) {
        val dir = File(app.noBackupFilesDir, "models")
        val spec = Spec.loadJson("phone_models.json")
        for (l in (spec["engine"] as Map<*, *>)["libraries"] as List<*>) File(dir, "engine/${(l as Map<*, *>)["name"]}").apply { parentFile!!.mkdirs(); writeText("x") }
        val bytes = ((spec["models"] as List<*>).first { (it as Map<*, *>)["id"] == id } as Map<*, *>)["bytes"] as Number
        File(dir, "$id/model.litertlm").apply { parentFile!!.mkdirs(); RandomAccessFile(this, "rw").use { it.setLength(bytes.toLong()) } }
    }

    @Test fun `you choose a model, when it works, and delete it again`() {
        ShadowBuild.setSupportedAbis(arrayOf("arm64-v8a"))
        app.getSharedPreferences("jester_settings", 0).edit().clear().commit()
        memory(3.8, 2.0)
        val poor = Screen { PhoneModelSettings() }
        poor.sees("This phone has too little memory for it.")
        assertTrue("Download Qwen3.5 0.8B" in poor.texts() && "Download Gemma 4 E2B" !in poor.texts())
        poor.close()
        memory(7.6, 4.0)
        pretendModel("gemma-4-e2b")
        app.prefs.phoneModel = gemma.id
        app.prefs.phoneModelUse = "offline"

        internet(true)
        assertFalse(app.prefs.taskConfig(app).chain("planner").any { it.first == "phone" })
        internet(false)
        val cfg = app.prefs.taskConfig(app)
        assertEquals(listOf("phone" to gemma.id), cfg.chain("planner"))
        assertTrue(listOf("chooser", "chooser_vision", "grounder").all { cfg.chain(it).isEmpty() })
        internet(true)
        app.prefs.phoneModelUse = "always"
        assertEquals("phone", app.prefs.taskConfig(app).chain("planner").single().first)
        app.prefs.phoneModelUse = "off"
        assertFalse(app.prefs.taskConfig(app).chain("planner").any { it.first == "phone" })
        app.prefs.phoneModelUse = "offline"

        val power = shadowOf(app.getSystemService(PowerManager::class.java))
        val battery = shadowOf(app.getSystemService(BatteryManager::class.java))
        battery.setIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY, 60)
        assertEquals("", app.phoneProvider.ready(gemma.id))
        power.setCurrentThermalStatus(PowerManager.THERMAL_STATUS_SEVERE)
        assertTrue("too hot" in app.phoneProvider.ready(gemma.id))
        power.setCurrentThermalStatus(PowerManager.THERMAL_STATUS_NONE)
        battery.setIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY, 9)
        assertTrue("battery is at 9" in app.phoneProvider.ready(gemma.id))
        battery.setIsCharging(true)
        assertEquals("", app.phoneProvider.ready(gemma.id))
        memory(7.6, 0.4)
        assertTrue("free memory" in app.phoneProvider.ready(gemma.id))

        val screen = Screen { PhoneModelSettings() }
        screen.sees("Gemma 4 E2B · chosen")
        screen.picture("phone-model")
        screen.tap("Always")
        until("always is kept") { app.prefs.phoneModelUse == "always" }
        screen.tap("Delete Gemma 4 E2B")
        until("it is gone") { !app.phoneModels.here(gemma.id) && app.prefs.phoneModelUse == "off" && app.prefs.phoneModel.isEmpty() }
        screen.sees("Download Gemma 4 E2B")
        assertFalse(File(app.noBackupFilesDir, "models").exists())
        assertEquals(null, PhoneDownload.state.value.progress)       // nothing is ever fetched without your tap
        screen.close()
    }
}
