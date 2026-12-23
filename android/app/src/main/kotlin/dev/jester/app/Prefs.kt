package dev.jester.app

import android.content.Context
import dev.jester.agent.AgentConfig
import dev.jester.agent.Json
import dev.jester.agent.asList
import dev.jester.agent.asMap
import dev.jester.agent.num

/** Plain settings (no secrets): profile, limits, voice, task history. */
class Prefs(context: Context) {
    private val p = context.getSharedPreferences("jester_settings", Context.MODE_PRIVATE)
    private val ctx = context.applicationContext

    var onboarded: Boolean
        get() = p.getBoolean("onboarded", false)
        set(v) = p.edit().putBoolean("onboarded", v).apply()

    var profile: String
        get() = p.getString("profile", AgentConfig.DEFAULT_PROFILE)!!
        set(v) = p.edit().putString("profile", v).apply()

    /** A preset that is a whole set-up of its own ("Jester 0.5.0"), not a base for your own planner. */
    private fun clean(name: String) = AgentConfig.profiles()[name].asMap()?.get("clean") == true

    /** That preset, with nothing of yours over it. */
    val asItWas get() = clean(profile) && plannerChain.isEmpty() && grounderChain.isEmpty()

    fun useProfile(name: String) {
        profile = name
        if (clean(name)) { plannerChain = ""; grounderChain = "" }
    }

    /** Comma-separated provider:model refs that replace the profile's planner chain; empty = use the profile. */
    var plannerChain: String
        get() = p.getString("planner_chain", "")!!
        set(v) = p.edit().putString("planner_chain", v.trim()).apply()

    /** Comma-separated provider:model refs that replace the profile's grounder chain; empty = use the profile. */
    var grounderChain: String
        get() = p.getString("grounder_chain", "")!!
        set(v) = p.edit().putString("grounder_chain", v.trim()).apply()

    /** Base URL of an Ollama / LM Studio server on the local network, e.g. http://192.168.1.20:11434/v1 */
    var localServer: String
        get() = p.getString("local_server", "")!!
        set(v) = p.edit().putString("local_server", v.trim()).apply()

    var maxSteps: Int
        get() = p.getInt("max_steps", 40)
        set(v) = p.edit().putInt("max_steps", v.coerceIn(1, 500)).apply()

    var maxCostUsd: Float
        get() = p.getFloat("max_cost_usd", 0.05f)
        set(v) = p.edit().putFloat("max_cost_usd", v.coerceAtLeast(0f)).apply()

    /** Everything Jester may spend in a day (tasks and cloud speech), checked before every call. 0 = no limit. */
    var maxDailyUsd: Float
        get() = p.getFloat("max_daily_usd", 1f)
        set(v) = p.edit().putFloat("max_daily_usd", v.coerceAtLeast(0f)).apply()

    /** auto | always | on_change | never */
    var sendImage: String
        get() = p.getString("send_image", "auto")!!
        set(v) = p.edit().putString("send_image", v).apply()

    /** system (Android SpeechRecognizer, on-device when available) | groq (Whisper, needs GROQ_API_KEY) */
    var voiceEngine: String
        get() = p.getString("voice_engine", "system")!!
        set(v) = p.edit().putString("voice_engine", v).apply()

    /**
     * How hands-free turns speech into text. phone: Android's own speech recogniser, restarted after every phrase
     * (how Google's Voice Access listens; free, no key, on-device where the phone can). jester: Jester's own detector
     * (an optional download) hears the wake word on the phone, then the OpenRouter, Gemini or Groq key gets what follows.
     * cloud: that key gets every sentence, only after a yes ([cloudYes]). "": none, on a phone without a recogniser: hands-free stays off.
     */
    var handsFreeEngine: String
        get() = p.getString("hands_free_engine", "")!!.ifEmpty {
            if (android.speech.SpeechRecognizer.isRecognitionAvailable(ctx)) "phone" else "" }
        set(v) = p.edit().putString("hands_free_engine", v).apply()

    /** The provider you said yes to for "Everything you say near the phone will be sent to …". Another one asks again. */
    var cloudYes: String
        get() = p.getString("hands_free_cloud_yes", "")!!
        set(v) = p.edit().putString("hands_free_cloud_yes", v).apply()

    /** "I also speak Hindi": Jester's own detector also listens with its Hindi model. */
    var hindi: Boolean
        get() = p.getBoolean("hindi", false)
        set(v) = p.edit().putBoolean("hindi", v).apply()

    /** You said yes or no to "Do you also speak Hindi?". Until then, Setup asks. */
    val hindiAnswered: Boolean get() = p.contains("hindi")

    /** The last crash, so the home screen can show it (Android only says "malfunctioning"). Never holds keys. */
    var lastCrash: String
        get() = p.getString("last_crash", "")!!
        set(v) { p.edit().putString("last_crash", v).commit() }

    /** Hands-free: the microphone stays open while Jester runs, and each sentence you say is a task. You turn it on. */
    var handsFree: Boolean
        get() = p.getBoolean("hands_free", false)
        set(v) = p.edit().putBoolean("hands_free", v).apply()

    /** Hands-free used to be on unless you turned it off: a phone that was already set up keeps that. Runs at every start. */
    fun settleHandsFree() { if (!p.contains("hands_free")) handsFree = onboarded }

    /** Say this first when the pill isn't waiting for you ("Jester, open WhatsApp"). Empty: every sentence counts. */
    var wakeWord: String
        get() = p.getString("wake_word", "jester")!!
        set(v) = p.edit().putString("wake_word", v.trim()).apply()

    var showMode: Boolean
        get() = p.getBoolean("show_mode", false)
        set(v) = p.edit().putBoolean("show_mode", v).apply()

    var keepLogs: Boolean
        get() = p.getBoolean("keep_logs", true)
        set(v) = p.edit().putBoolean("keep_logs", v).apply()

    /** Read replies aloud: "auto" (while hands-free is on), "always" or "never". */
    var speak: String
        get() = p.getString("speak", "auto") ?: "auto"
        set(v) = p.edit().putString("speak", v).apply()

    /** -10 (slow) to 10 (fast). */
    var speakRate: Int
        get() = p.getInt("speak_rate", 0)
        set(v) = p.edit().putInt("speak_rate", v.coerceIn(-10, 10)).apply()

    /** "Remember that …" keeps a fact on this phone for later tasks. Off: nothing is read or saved. */
    var memoryOn: Boolean
        get() = p.getBoolean("memory_on", true)
        set(v) = p.edit().putBoolean("memory_on", v).apply()

    /** What you ask Jester to remember or forget holds on the paired computer too. */
    var shareMemory: Boolean
        get() = p.getBoolean("share_memory", true)
        set(v) = p.edit().putBoolean("share_memory", v).apply()

    /** A step of a task on this phone may be approved with a click on the paired computer. */
    var approveElsewhere: Boolean
        get() = p.getBoolean("approve_elsewhere", true)
        set(v) = p.edit().putBoolean("approve_elsewhere", v).apply()

    /** Speeds you measured, for a week: {model id: seconds (null: no answer) and when}. */
    var speeds: Map<String, Pair<Double?, Long>>
        get() = (Json.parseOrNull(p.getString("speeds", "{}")!!).asMap() ?: emptyMap()).mapNotNull { (id, v) ->
            val m = v.asMap() ?: return@mapNotNull null
            val at = m.num("at")?.toLong() ?: return@mapNotNull null
            if (System.currentTimeMillis() - at < 7 * 24 * 3600_000L) id to (m.num("s") to at) else null
        }.toMap()
        set(v) = p.edit().putString("speeds", Json.write(v.mapValues { (_, x) -> mapOf("s" to x.first, "at" to x.second) })).apply()

    val history: List<String>
        get() = Json.parseOrNull(p.getString("history", "[]")!!).asList()?.map { it.toString() } ?: emptyList()

    fun remember(task: String) {
        val t = task.trim()
        if (t.isEmpty()) return
        p.edit().putString("history", Json.write((listOf(t) + history.filter { it != t }).take(20))).apply()
    }

    /** The agent configuration: catalogue + profile + these settings. Keys come only from the Keystore. */
    fun agentConfig(keys: Keys, approvalS: Long? = null): AgentConfig {
        val user = linkedMapOf<String, Any?>(
            "limits" to mapOf("max_steps" to maxSteps.toLong(), "max_cost_usd" to maxCostUsd.toDouble(),
                "max_daily_usd" to maxDailyUsd.toDouble(),
                "cost_warn_usd" to (maxCostUsd * 0.6).toDouble()),
            "observation" to mapOf("send_image" to sendImage),
        )
        if (approvalS != null) user["safety"] = mapOf("approval_timeout_s" to approvalS)
        val chain = plannerChain.split(",").map { it.trim() }.filter { ":" in it }
        val grounder = grounderChain.split(",").map { it.trim() }.filter { ":" in it }
        val roles = linkedMapOf<String, Any?>()
        if (chain.isNotEmpty()) roles["planner"] = chain
        if (grounder.isNotEmpty()) roles["grounder"] = grounder
        if (roles.isNotEmpty()) user["roles"] = roles
        if (localServer.isNotEmpty()) user["providers"] = mapOf("ollama" to mapOf("base_url" to localServer))
        return AgentConfig.load(user, profile, keys = keys::get)
    }
}
