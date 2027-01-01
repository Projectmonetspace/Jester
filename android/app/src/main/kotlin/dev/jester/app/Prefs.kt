package dev.jester.app

import android.content.Context
import dev.jester.agent.AgentConfig
import dev.jester.agent.CatList
import dev.jester.agent.JesterSettings
import dev.jester.agent.Json
import dev.jester.agent.Schedules
import dev.jester.agent.Slots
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
    val asItWas get() = clean(profile) && SLOTS.all { chainOf(it).isEmpty() }

    fun useProfile(name: String) {
        profile = name
        if (clean(name)) SLOTS.forEach { setChain(it, emptyList()) }
    }

    /** A preset you chose yourself: it sets every job but the voice, which is yours (a "clean" one sets that too). */
    fun usePreset(name: String) {
        useProfile(name)
        listOf("planner", "clicker", "grounder").forEach { setChain(it, emptyList()) }
        presetChosen = true
    }

    /** You chose a preset: Setup doesn't put a planner of its own choice over it. */
    var presetChosen: Boolean
        get() = p.getBoolean("preset_chosen", false)
        set(v) = p.edit().putBoolean("preset_chosen", v).apply()

    /** Your own models for a job, in order; empty: the preset's; [Slots.OFF] alone: nothing does it. */
    fun chainOf(slot: String): List<String> = p.getString("${slot}_chain", "")!!.split(",").map { it.trim() }.filter { ":" in it || it == Slots.OFF }

    private fun setChain(slot: String, refs: List<String>) = p.edit().putString("${slot}_chain", refs.joinToString(", ")).apply()

    /** Give a job these models. What [list] says about them (can it see, its price) is kept, so tasks don't need the list. */
    fun choose(slot: String, refs: List<String>, list: CatList) {
        setChain(slot, if (refs == Slots.preset(profile, slot)) emptyList() else refs)
        val used = SLOTS.flatMap { chainOf(it) }.toSet()
        val known = kept + refs.mapNotNull { r -> list[r]?.let { r to Slots.facts(it) } }
        p.edit().putString("model_facts", Json.write(known.filterKeys { it in used })).apply()
    }

    /** How a model writes positions, as its test showed: ref -> convention. Kept whether or not it is used now. */
    var points: Map<String, String>
        get() = Json.parseOrNull(p.getString("points", "{}")!!).asMap().orEmpty().mapValues { it.value.toString() }
        set(v) = p.edit().putString("points", Json.write(v)).apply()

    private val facts: Map<String, Map<String, Any?>>
        get() = kept.toMutableMap().also { all -> points.forEach { (ref, how) -> all[ref] = all[ref].orEmpty() + ("points" to how) } }

    private val kept: Map<String, Map<String, Any?>>
        get() = Json.parseOrNull(p.getString("model_facts", "{}")!!).asMap().orEmpty().mapNotNull { (k, v) -> v.asMap()?.let { k to it } }.toMap()

    /** Models with a star, as provider:model. */
    var favourites: Set<String>
        get() = p.getStringSet("favourite_models", emptySet())!!.toSet()
        set(v) = p.edit().putStringSet("favourite_models", v).apply()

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

    // ------------------------------------------------------------------ every setting, by its name in spec/settings.json

    /** What applies now. null: a limit that is switched off. */
    fun value(key: String): Any? = when (key) {
        "limits.max_steps" -> maxSteps.toLong()
        "limits.max_cost_usd", "limits.max_daily_usd" -> JesterSettings.limit(limits(), key.substringAfter("."))
        "observation.send_image" -> sendImage
        "voice.speak" -> speak
        "voice.speak_rate" -> speakRate.toLong()
        "memory.enabled" -> memoryOn
        "log.enabled" -> keepLogs
        "devices.share_memory" -> shareMemory
        "devices.approve_from_phone" -> approveElsewhere
        "mode" -> if (showMode) "point" else "act"
        else -> p.getString("s.$key", null)?.let { Json.parseOrNull(it).asMap()?.get("v") } ?: JesterSettings.default(key)
    }

    /** Checked first; throws [dev.jester.agent.SettingError] and changes nothing when it can't be used. */
    fun put(key: String, value: Any?) {
        val v = JesterSettings.check(key, value)
        when (key) {
            "limits.max_steps" -> maxSteps = (v as Number).toInt()
            "limits.max_cost_usd", "limits.max_daily_usd" -> {
                val task = key.endsWith("cost_usd")
                p.edit().putBoolean(if (task) "no_task_limit" else "no_daily_limit", v == null).apply()
                if (v != null) (v as Number).toFloat().let { if (task) maxCostUsd = it else maxDailyUsd = it }
            }
            "observation.send_image" -> sendImage = v.toString()
            "voice.speak" -> speak = v.toString()
            "voice.speak_rate" -> speakRate = (v as Number).toInt()
            "memory.enabled" -> memoryOn = v == true
            "log.enabled" -> keepLogs = v == true
            "devices.share_memory" -> shareMemory = v == true
            "devices.approve_from_phone" -> approveElsewhere = v == true
            "mode" -> showMode = v == "point"
            else -> p.edit().putString("s.$key", Json.write(mapOf("v" to v))).apply()
        }
        if (key == "log.history") p.edit().putString("history", Json.write(history.take(num(key).toInt()))).apply()
        if (key.startsWith("schedules.")) useTimes()
        if (key == "log.conversation_days") Asked.prune()
        if (key == "devices.share_history") Together.historyChanged()
    }

    fun reset(key: String) = put(key, JesterSettings.default(key))
    fun num(key: String): Double = (value(key) as? Number)?.toDouble() ?: 0.0
    fun on(key: String): Boolean = value(key) == true
    fun list(key: String): List<String> = value(key).asList().orEmpty().map { it.toString() }

    /** What "morning" and the others mean, for the words you say. */
    fun useTimes() = Schedules.useTimes(listOf("morning", "afternoon", "evening", "night").associateWith { value("schedules.$it").toString() })

    /** The limits as config.toml has them. Without the switch (from before it), 0 means no limit. */
    private fun limits(): Map<String, Any?> = linkedMapOf<String, Any?>("max_cost_usd" to money(maxCostUsd), "max_daily_usd" to money(maxDailyUsd)).also {
        if (p.contains("no_task_limit")) it["no_task_limit"] = p.getBoolean("no_task_limit", false)
        if (p.contains("no_daily_limit")) it["no_daily_limit"] = p.getBoolean("no_daily_limit", false)
    }

    private fun money(v: Float) = v.toString().toDouble()          // 0.05f, not 0.05000000074505806

    fun forgetHistory() = p.edit().remove("history").apply()

    val history: List<String>
        get() = Json.parseOrNull(p.getString("history", "[]")!!).asList()?.map { it.toString() } ?: emptyList()

    fun remember(task: String) {
        val t = task.trim()
        if (t.isEmpty()) return
        p.edit().putString("history", Json.write((listOf(t) + history.filter { it != t }).take(num("log.history").toInt()))).apply()
    }

    private fun section(table: String, vararg names: String) = names.associateWith { value("$table.$it") }

    /** One provider does everything: then speech may not go to Google's online service either. */
    val onlyOne: String get() = value("safety.only_company") as? String ?: ""

    /** The model on this phone you chose, or "". */
    var phoneModel: String
        get() = p.getString("phone_model", "")!!
        set(v) = p.edit().putString("phone_model", v).apply()

    /** When the model on this phone works for you: "off", "offline" (only while the phone has no internet) or "always". */
    var phoneModelUse: String
        get() = p.getString("phone_model_use", "off")!!
        set(v) = p.edit().putString("phone_model_use", v).apply()

    /** The settings for one task. With the model on this phone where you chose that: it is settled when the task begins, and nothing then goes to another one. */
    fun taskConfig(app: JesterApp, approvalS: Long? = null): AgentConfig {
        val cfg = agentConfig(app.keys, approvalS)
        val m = app.phoneModels.model(phoneModel) ?: return cfg
        val now = phoneModelUse == "always" || (phoneModelUse == "offline" && !PhoneHealth.online(app))
        return if (now && app.phoneModels.here(m.id)) cfg.onPhone(m) else cfg
    }

    /** The agent configuration: catalogue + profile + these settings. Keys come only from the Keystore. */
    fun agentConfig(keys: Keys, approvalS: Long? = null): AgentConfig {
        val user = linkedMapOf<String, Any?>(
            "limits" to limits() + mapOf("max_steps" to maxSteps.toLong(), "cost_warn_usd" to money(maxCostUsd) * 0.6,
                "max_minutes" to value("limits.max_minutes"), "max_consecutive_failures" to value("limits.max_consecutive_failures"),
                "model_timeout_s" to value("limits.model_timeout_s")),
            "observation" to mapOf("send_image" to sendImage) + section("observation", "max_edge", "quality", "max_elements", "zoom", "change_threshold", "hide_sensitive"),
            "planner" to section("planner", "max_batch", "stream", "second_model", "side_by_side"),
            "instructions" to section("instructions", "text", "apps"),
            "prompts" to section("prompts", "planner", "show_me"),
            "safety" to mapOf("approval_timeout_s" to (approvalS ?: value("safety.approval_timeout_s")), "never" to value("safety.never"),
                "blocked_apps" to value("safety.blocked_apps"), "out_of_scope" to value("safety.out_of_scope"), "other_company" to value("safety.other_company"),
                "only_company" to value("safety.only_company"),
                "extra_risk_words" to mapOf("other" to value("safety.extra_risk_words.other"))),
        )
        val facts = facts
        val plain by lazy { AgentConfig.load(emptyMap(), profile, modelCache = facts) }
        val roles = Slots.roles(SLOTS.associateWith { chainOf(it) }) { ref -> AgentConfig.splitRef(ref).let { (p, m) -> plain.modelInfo(p, m).vision } }
        if (roles.isNotEmpty()) user["roles"] = roles
        if (localServer.isNotEmpty()) user["providers"] = mapOf("ollama" to mapOf("base_url" to localServer))
        return AgentConfig.load(user, profile, modelCache = facts, keys = keys::get)
    }

    private companion object { val SLOTS = Slots.TITLES.keys.toList() }
}
