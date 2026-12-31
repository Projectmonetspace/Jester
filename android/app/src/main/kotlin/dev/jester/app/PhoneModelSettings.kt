package dev.jester.app

import android.app.ActivityManager
import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import dev.jester.agent.PhoneModel
import dev.jester.agent.PhoneModels
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlin.concurrent.thread

/** What this phone can take right now. */
object PhoneHealth {
    private fun memory(c: Context) = ActivityManager.MemoryInfo().also { c.getSystemService(ActivityManager::class.java).getMemoryInfo(it) }
    fun totalRam(c: Context): Long = memory(c).totalMem

    fun online(c: Context): Boolean = c.getSystemService(ConnectivityManager::class.java).let { net ->
        net.getNetworkCapabilities(net.activeNetwork)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) ?: false }

    /** Paid by the megabyte, as far as Android knows. */
    fun metered(c: Context): Boolean = c.getSystemService(ConnectivityManager::class.java).isActiveNetworkMetered

    /** Why the model must not run now, or "". [loaded]: it is in memory already. */
    fun trouble(c: Context, m: PhoneModel, loaded: Boolean): String {
        if (c.getSystemService(PowerManager::class.java).currentThermalStatus >= PowerManager.THERMAL_STATUS_SEVERE)
            return "The phone is too hot to run ${m.name} now. Let it cool down and try again."
        val battery = c.getSystemService(BatteryManager::class.java)
        val left = battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        if (left in 1..LOW_BATTERY && !battery.isCharging) return "The battery is at $left %. ${m.name} needs a lot of power: charge the phone first."
        val ram = memory(c)
        if (!m.fits(ram.totalMem)) return "${m.name} needs a phone with ${m.ramGb} GB of memory."
        if (!loaded && (ram.lowMemory || ram.availMem < m.freeRamMb * 1_000_000L))
            return "There isn't enough free memory for ${m.name} now (about ${PhoneModels.gb(m.freeRamMb * 1_000_000L)}). Close some apps and try again."
        return ""
    }

    private val LOW_BATTERY = (dev.jester.agent.Spec.loadJson("phone_models.json")["min_battery"] as Number).toInt()
}

/** The download of a model. It goes on when you leave the screen, and from where it stopped when you start it again. */
object PhoneDownload {
    data class State(val id: String = "", val progress: Double? = null, val problem: String = "", val done: Int = 0)

    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state
    @Volatile private var stopped = false
    private var worker: Thread? = null

    /** Only ever called by your tap. Main thread. */
    fun start(id: String) {
        if (_state.value.progress != null) return
        _state.value = _state.value.copy(id = id, progress = 0.0, problem = "")
        stopped = false
        val app = JesterApp.instance
        worker = thread(name = "jester-phone-model-files") {
            val problem = try { app.phoneModels.fetch(id, { stopped }) { p ->
                if (p - (_state.value.progress ?: 0.0) >= 0.001) _state.value = _state.value.copy(progress = p) }; "" }
                catch (e: Exception) { e.message ?: e.javaClass.simpleName }
            Handler(Looper.getMainLooper()).post {
                if (problem.isEmpty()) {
                    app.prefs.phoneModel = id
                    if (app.prefs.phoneModelUse == "off") app.prefs.phoneModelUse = "offline"
                }
                _state.value = State(id, null, problem, _state.value.done + 1)
            }
        }
    }

    fun stop() { stopped = true; worker?.join(3000) }
}

/** Settings → Models → On this phone. */
@Composable
internal fun PhoneModelSettings() {
    val context = LocalContext.current
    val app = JesterApp.instance
    val prefs = app.prefs
    val files = app.phoneModels
    val load by PhoneDownload.state.collectAsState()
    var again by remember { mutableIntStateOf(0) }
    var use by remember { mutableStateOf(prefs.phoneModelUse) }
    var chosen by remember { mutableStateOf(prefs.phoneModel) }
    var pay by remember { mutableStateOf<PhoneModel?>(null) }
    LaunchedEffect(load.done) { use = prefs.phoneModelUse; chosen = prefs.phoneModel; again++ }
    Note("A small model that runs on the phone itself: it works without internet, costs nothing, and what you ask and what is on the screen stay here. " +
        "It is much less capable than the models online, and it uses a lot of battery while it thinks.")
    if (!files.supported) { Note("Models don't run on this phone's processor."); return }
    val ram = remember { PhoneHealth.totalRam(context) }
    for (m in files.list) {
        val here = remember(again) { files.here(m.id) }
        val mine = load.id == m.id
        Column(Modifier.fillMaxWidth().padding(top = 10.dp).border(1.dp, JColors.line, RoundedCornerShape(16.dp)).padding(16.dp)) {
            Text(m.name + if (here && chosen == m.id) " · chosen" else "", fontSize = 16.sp, fontWeight = FontWeight.Medium)
            Text(m.what, fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
            Text("By ${m.by}. " + if (here) "On this phone: about ${PhoneModels.gb(files.size(m.id))} of storage." else
                "A download of ${PhoneModels.gb(files.left(m.id))}; needs ${PhoneModels.gb(files.size(m.id))} of storage and ${m.ramGb} GB of memory.",
                fontSize = 13.sp, lineHeight = 17.sp, color = JColors.support)
            if (!m.fits(ram)) Text("This phone has too little memory for it.", fontSize = 13.sp, color = JColors.warn)
            if (mine && load.progress != null) {
                LinearProgressIndicator(progress = { load.progress!!.toFloat() }, modifier = Modifier.fillMaxWidth().padding(vertical = 10.dp))
                Row { Text("${(load.progress!! * 100).toInt()} %. Keep Jester open.", Modifier.weight(1f).padding(top = 14.dp), fontSize = 13.sp)
                    TextButton(onClick = { thread { PhoneDownload.stop() } }) { Text("Stop") } }
            }
            if (mine && load.problem.isNotEmpty()) Text(load.problem, fontSize = 13.sp, lineHeight = 17.sp, color = MaterialTheme.colorScheme.error)
            Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(8.dp)) {
                if (!here && load.progress == null && m.fits(ram)) OutlinedButton(onClick = { if (PhoneHealth.metered(context)) pay = m else PhoneDownload.start(m.id) }) {
                    Text(if (files.begun(m.id) > 0) "Go on with the download" else "Download ${m.name}") }
                if (here && chosen != m.id) OutlinedButton(onClick = { prefs.phoneModel = m.id; chosen = m.id }) { Text("Choose ${m.name}") }
                if ((here || remember(again, load.done) { files.begun(m.id) > 0 }) && !(mine && load.progress != null)) TextButton(onClick = {
                    thread(name = "jester-model-delete") {           // it may have to end an answer first
                        app.phoneProvider.leave(); files.delete(m.id)
                        Handler(Looper.getMainLooper()).post { if (prefs.phoneModel == m.id) { prefs.phoneModel = files.list.firstOrNull { files.here(it.id) }?.id ?: ""; if (prefs.phoneModel.isEmpty()) prefs.phoneModelUse = "off" }
                            use = prefs.phoneModelUse; chosen = prefs.phoneModel; again++ }
                    }
                }) { Text("Delete ${m.name}") }
            }
        }
    }
    if (remember(again, chosen) { files.here(chosen) }) {
        Spacer(Modifier.height(16.dp))
        Text("When to use it", fontWeight = FontWeight.Medium)
        Spacer(Modifier.height(8.dp))
        Chips(USES, { it == use }) { use = it.toString(); prefs.phoneModelUse = use }
        Note(when (use) {
            "always" -> "Every task runs on this phone. No model online is asked, also when this one can't do it. Speech recognition and questions about a photo keep their own settings."
            "offline" -> "While the phone has no internet when a task begins. With internet, the models above are used as before."
            else -> "It stays on the phone but isn't used."
        })
    }
    pay?.let { m -> AlertDialog(onDismissRequest = { pay = null }, title = { Text("Download ${PhoneModels.gb(files.left(m.id))} now?") },
        text = { Text("This phone seems to be on mobile data, which may cost you money. On Wi-Fi it is usually free.") },
        confirmButton = { TextButton(onClick = { pay = null; PhoneDownload.start(m.id) }) { Text("Download now") } },
        dismissButton = { TextButton(onClick = { pay = null }) { Text("Wait for Wi-Fi") } }) }
}

private val USES = listOf(listOf("offline", "Without internet"), listOf("always", "Always"), listOf("off", "Never"))
