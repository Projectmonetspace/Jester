package dev.jester.app

import android.Manifest
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.sp
import dev.jester.agent.Apps
import dev.jester.agent.Places
import dev.jester.agent.Schedules
import dev.jester.agent.map
import dev.jester.agent.str
import kotlinx.coroutines.delay
import java.io.File
import java.util.Locale

/**
 * What the phone notices for your schedules: you arrive somewhere or leave it, or an app shows a notification. Each needs its own
 * Android permission that only you can give, and does nothing until you have made such a schedule. Main thread only.
 *
 * - A place is a point you saved while you were there. Android watches it and wakes Jester; Jester doesn't follow you.
 * - Of a notification only the app counts, and your words if you gave some. It isn't kept, sent or shown to a model, so what it
 *   says can never tell Jester what to do: the task is the one you wrote.
 */
object Noticing {
    private val app get() = JesterApp.instance
    private val locations get() = app.getSystemService(LocationManager::class.java)
    private var store: Places? = null
    val places: Places get() = store ?: Places(File(app.filesDir, "places.json")).also { store = it }
    private val listener get() = ComponentName(app, NoticeService::class.java)
    private var watched = setOf<String>()
    private var refused = setOf<String>()                // wanted, but Android didn't take them: tried again at every [arm]

    private fun has(p: String) = app.checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED
    val here: Boolean get() = has(Manifest.permission.ACCESS_FINE_LOCATION)
    val always: Boolean get() = here && has(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
    val reads: Boolean get() = app.getSystemService(NotificationManager::class.java).isNotificationListenerAccessGranted(listener)

    private fun waits(type: String) = if (Scheduled.schedules.paused) emptyList() else
        Scheduled.schedules.items.filter { it["on"] == true && it.map("when").str("type") == type }.map { it.map("when") }

    /** The place or the app this phone knows by that name (a map), or why there is none (a string). */
    fun complete(w: Map<String, Any?>): Any = when (w.str("type")) {
        "place" -> places.find(w.str("place"))?.let { w + ("place" to it.name) }
            ?: "I don't know where “${w.str("place")}” is yet. When you are there, open Jester's settings → Behaviour → Places and save it."
        else -> {
            val have = app.packageManager.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
                .map { it.activityInfo.packageName to it.loadLabel(app.packageManager).toString() }.distinct()
            Apps.choose(w.str("app"), have.map { it.second })?.let { w + mapOf("app" to have[it.index].second, "package" to have[it.index].first) }
                ?: "I found no app called “${w.str("app")}” on this phone."
        }
    }

    /** What keeps these schedules from working, if anything. */
    fun problem(): String? = when {
        waits("place").isNotEmpty() && !always -> "Allow location “all the time” for Jester (Behaviour → Places), or it won't notice."
        waits("place").isNotEmpty() && !locations.isLocationEnabled -> "Turn on the phone's location, or Jester won't notice."
        refused.isNotEmpty() -> "Android isn't watching ${refused.joinToString(" and ") { "“$it”" }} now, so Jester won't notice. It tries again when you open Jester or a task ends."
        waits("notice").isNotEmpty() && !reads -> "Give Jester notification access (Behaviour → Places and notifications), or it won't notice."
        else -> null
    }

    private fun wake(name: String) = PendingIntent.getBroadcast(app, 6, Intent(app, PlaceReceiver::class.java)
        .setData(Uri.fromParts("place", name, null)), PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)  // Android adds in or out

    /** Have Android watch just the places that a schedule waits for, and nothing else. */
    fun arm() {
        val want = if (always) waits("place").mapNotNull { places.find(it.str("place"))?.name }.toSet() else emptySet()
        for (n in watched - want) runCatching { locations.removeProximityAlert(wake(n)) }
        // Only what Android really took counts as watched. The permission can go between the question above and this line.
        val now = (want intersect watched).toMutableSet()
        for (n in want - watched) places.find(n)?.let { p ->
            if (runCatching { locations.addProximityAlert(p.lat, p.lon, Places.RADIUS_M, -1, wake(n)) }.isSuccess) now += n
        }
        watched = now
        refused = want - now
        val notices = waits("notice").isNotEmpty()
        if (notices && NoticeService.on == null && reads) runCatching { NotificationListenerService.requestRebind(listener) }
        if (!notices) NoticeService.on?.let { runCatching { it.requestUnbind() } }
    }

    fun crossed(name: String, inside: Boolean) {
        if (places.now(name, inside))
            Scheduled.take(Scheduled.schedules.happened("place") { it.str("place") == name && (it.str("on") == "leave") != inside })
    }

    fun posted(pkg: String, text: String) {
        val low = text.lowercase(Locale.ROOT)
        Scheduled.take(Scheduled.schedules.happened("notice") { it.str("package") == pkg && it.str("words").lowercase(Locale.ROOT) in low })
    }

    /** Something that may have changed Android's mind: try again what it refused, and only that. */
    fun again() { if (refused.isNotEmpty()) arm() }

    /** Where the phone is now, once: (latitude, longitude, metres it may be off), or null. */
    @android.annotation.SuppressLint("MissingPermission")
    fun locate(got: (Triple<Double, Double, Float>?) -> Unit) {
        if (!here) return got(null)
        val from = listOf(if (Build.VERSION.SDK_INT >= 31) LocationManager.FUSED_PROVIDER else LocationManager.GPS_PROVIDER, LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)
            .firstOrNull { runCatching { locations.isProviderEnabled(it) }.getOrDefault(false) } ?: return got(null)
        try {
            locations.getCurrentLocation(from, null, app.mainExecutor) { l -> got(l?.let { Triple(it.latitude, it.longitude, it.accuracy) }) }
        } catch (_: SecurityException) { got(null) }
    }

    /** After a restart of the phone: you may have moved while it was off. That is noted, not acted on. */
    fun restarted() {
        watched = emptySet()
        arm()
        if (watched.isNotEmpty()) locate { l -> l?.let { (lat, lon, _) -> watched.forEach { n -> places.find(n)?.let { p -> places.now(n, Places.metres(lat, lon, p.lat, p.lon) <= Places.RADIUS_M) } } } }
    }

    /** Saves this spot. The answer is for you to read. */
    fun saveHere(name: String, told: (String) -> Unit) = locate { l ->
        told(when {
            l == null -> "The phone doesn't know where it is. Turn on location, go near a window and try again."
            l.third > 100 -> "The phone knows this only to within ${l.third.toInt()} metres. Go near a window or outside and try again."
            else -> places.save(name, l.first, l.second) ?: "Saved. Now say for example “when I get ${if (Schedules.placeName(name) == "home") "home" else "to $name"}, …”."
        })
        watched = emptySet()
        arm()
    }

    fun forget(name: String) {
        runCatching { locations.removeProximityAlert(wake(name)) }
        watched = watched - name
        refused = refused - name
        places.remove(name)
    }

    /** As after a restart of the app. For the tests. */
    internal fun restart() { store = null; watched = emptySet(); refused = emptySet() }
}

class PlaceReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val name = intent.data?.schemeSpecificPart ?: return
        if (intent.hasExtra(LocationManager.KEY_PROXIMITY_ENTERING))
            Noticing.crossed(name, intent.getBooleanExtra(LocationManager.KEY_PROXIMITY_ENTERING, false))
    }
}

/** Android calls this for new notifications once you gave Jester access. With no schedule that waits for one, it lets go. */
class NoticeService : NotificationListenerService() {
    override fun onListenerConnected() { on = this; Noticing.arm() }
    override fun onListenerDisconnected() { on = null }
    override fun onDestroy() { on = null; super.onDestroy() }

    override fun onNotificationPosted(n: StatusBarNotification) {
        if (n.packageName == packageName || n.notification.flags and Notification.FLAG_GROUP_SUMMARY != 0) return
        val e = n.notification.extras
        val text = listOf(Notification.EXTRA_TITLE, Notification.EXTRA_TEXT, Notification.EXTRA_BIG_TEXT).mapNotNull { e.getCharSequence(it)?.toString() } +
            e.getCharSequenceArray(Notification.EXTRA_TEXT_LINES).orEmpty().map { it.toString() }
        Noticing.posted(n.packageName, text.joinToString("\n"))
    }

    companion object { var on: NoticeService? = null }
}

/** Your places, and the two permissions behind "when I get home" and "when a notification from … comes". */
@Composable
internal fun PlacesAndNotifications() {
    val context = LocalContext.current
    var list by remember { mutableStateOf(Noticing.places.all) }
    var name by remember { mutableStateOf("") }
    var told by remember { mutableStateOf("") }
    var may by remember { mutableStateOf(Triple(Noticing.here, Noticing.always, Noticing.reads)) }
    var problem by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) {          // given or taken away in Android's settings
        while (true) {
            val now = Triple(Noticing.here, Noticing.always, Noticing.reads)
            if (now != may) { may = now; Noticing.arm() }
            problem = Noticing.problem()
            delay(1000)
        }
    }
    fun save() { told = "Looking where you are…"; Noticing.saveHere(name) { told = it; list = Noticing.places.all; if (it.startsWith("Saved")) name = "" } }
    val askHere = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (Noticing.here) save() else told = "Without precise location Jester can't save a place."
    }
    val askAlways = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { Noticing.arm() }
    Section("Places and notifications")
    Note("Say “when I get home, …”, “remind me to … when I leave work” or “when I get a notification from Swiggy, …”. " +
        "“Whenever” makes it every time. A task still waits for your tap if the phone is locked, and still asks before it sends, buys or deletes.")
    list.forEach { p ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(p.name, Modifier.weight(1f), fontSize = 14.sp)
            TextButton(onClick = { Noticing.forget(p.name); list = Noticing.places.all; Scheduled.arm() }) { Text("Delete") }
        }
    }
    OutlinedTextField(name, { name = it.take(40) }, singleLine = true, modifier = Modifier.fillMaxWidth(), label = { Text("Name of the place you are at now, like home") })
    TextButton(enabled = name.isNotBlank(), onClick = {
        if (Noticing.here) save() else askHere.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
    }) { Text("Save where I am now") }
    if (told.isNotEmpty()) Note(told)
    problem?.takeIf { may.second }?.let { Note(it) }
    if (list.isNotEmpty() && !may.second) {
        Note("To notice it while you use other apps, Android asks for location “all the time”. Android watches the place; Jester keeps only the points you save, on this phone.")
        TextButton(onClick = {
            if (may.first) askAlways.launch(Manifest.permission.ACCESS_BACKGROUND_LOCATION)
            else askHere.launch(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION))
        }) { Text("Allow location all the time") }
    }
    Note(if (may.third) "Notification access is on. Jester looks at which app it came from, and for your words if you gave some. It keeps and sends nothing of it."
        else "For notifications, Android asks for notification access. Jester then looks at which app one came from, and for your words if you gave some. It keeps and sends nothing of it.")
    TextButton(onClick = {
        runCatching { context.startActivity(Intent(android.provider.Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) }.onFailure { told = "Open Android's settings and search for “notification access”." }
    }) { Text(if (may.third) "Turn off in Android's settings" else "Give notification access") }
}
