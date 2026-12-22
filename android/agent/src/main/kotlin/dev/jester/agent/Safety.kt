package dev.jester.agent

import java.util.concurrent.ConcurrentHashMap

/**
 * Risk gate: whether an action runs, needs approval, or must be handed to the user. Every check uses
 * spec/risk-rules.json, so desktop and Android behave the same. A declared risk always counts; an
 * undeclared one is still caught by labels, keys and text. Port of jester_core/safety/gate.py.
 *
 * Deterministic permissions, before any approval card: [never] categories are refused outright; nothing is
 * done while a [blockedApps] app is in front; and an action in a consequential category your own words never
 * asked for ([setTask], [widen]: never screen text) is blocked or flagged per risk-rules `out_of_scope`.
 */
data class GateDecision(
    val decision: String,           // allow | approve | handoff | block
    val category: String = "none",
    val reason: String = "",
    val prompt: String = "",
    val element: Element? = null,
)

class RiskGate(
    extraWords: Map<String, List<String>> = emptyMap(),
    private val never: Set<String> = emptySet(),
    blockedApps: List<String> = emptyList(),
    outOfScope: Map<String, String> = emptyMap(),
) {
    private val rules = Spec.riskRules()
    private val blockedApps = blockedApps.map { it.lowercase() }.filter { it.isNotBlank() }
    private val taskWords: Map<String, List<String>> = rules.map("task_words")
        .filterKeys { !it.startsWith("$") }.mapValues { (_, v) -> v.asList()!!.map { it.toString() } }
    private val outOfScope: Map<String, String> = rules.map("out_of_scope").filterKeys { !it.startsWith("$") }
        .mapValues { it.value.toString() } + outOfScope
    /** Your own words for this task; null: no scope check (task unknown). */
    var scope: String? = null
        private set

    fun setTask(text: String?) { scope = text }

    /** Your later words (a remark, an answer). Never call this with text from the screen. */
    fun widen(text: String) { if (scope != null && text.isNotBlank()) scope += "\n" + text }

    fun inScope(category: String): Boolean {
        val s = scope ?: return true
        val words = taskWords[category] ?: return true
        if (hasPhrase(s, words.filter { !it.startsWith("^") }) != null) return true
        val starts = words.filter { it.startsWith("^") }.map { norm(it.drop(1)) }
        for (sentence in s.split(Regex("[.!?\n;]+"))) {
            val t = norm(sentence)
            if (t.isEmpty()) continue
            if (starts.any { t == it || t.startsWith("$it ") }) return true
            for (lead in listOf("please ", "can you ", "could you ", "jester "))
                if (t.startsWith(lead) && starts.any { t.removePrefix(lead).startsWith("$it ") }) return true
        }
        return false
    }
    private val labels: Map<String, List<String>> = LinkedHashMap<String, List<String>>().apply {
        rules.map("labels").forEach { (k, v) -> put(k, v.asList()!!.map { it.toString() }) }
        extraWords.forEach { (cat, words) -> put(cat, (get(cat) ?: emptyList()) + words) }
    }
    private val cred = rules.map("credential")
    private val credWords = cred.strings("field_words")
    private val cardRe = Regex(cred.map("text_patterns").str("card_number"))
    private val codeRe = Regex(cred.map("text_patterns").str("short_code")).toPattern()
    private val hotkeys: Map<String, List<Set<String>>> = rules.map("hotkeys").mapValues { (_, combos) ->
        combos.asList()!!.map { c -> c.asList()!!.map { canonKey(it.toString()) }.toSet() }
    }

    private fun combo(action: Map<String, Any?>) = action.list("keys").map { canonKey(it.toString().lowercase()) }.toSet()

    /** It would replace or remove a whole text of which the model saw only the start. [last]: the action before. */
    private fun replacesLongText(name: String, action: Map<String, Any?>, obs: Observation, el: Element?,
                                 last: Map<String, Any?>?, lastLabel: String): Boolean {
        val selected = last != null && ((last["action"] == "hotkey" && combo(last) in SELECT_ALL) ||
            (last["action"] in POINTER_ACTIONS && norm(lastLabel) == "select all"))
        if (name == "type") {
            if (!truthy(action["clear"]) && !(selected && action["target"] == null)) return false
        } else if (!(name == "hotkey" && selected && combo(action) in REMOVES)) return false
        val field = (if (name == "type") el else null) ?: obs.focused() ?: return false
        if (!field.editable) return false
        val text = field.value.trim()
        val rule = rules.map("long_text")
        return (text.length > (rule["shown"] as Number).toInt() && '\n' in text) ||
            (text.length >= (rule["cut"] as Number).toInt() && ' ' in text)
    }

    /**
     * An address bar or a search box: Enter there sends nothing, whatever buttons the page has. Only the field's
     * name and description say so, never what is typed in it (some apps repeat that as the name).
     */
    private fun onlySearches(field: Element?): Boolean {
        if (field == null || !(field.editable || field.role in rules.strings("submit_on_enter_roles"))) return false
        val rule = rules.map("enter_only_searches"); val typed = field.value.trim()
        val says = listOf(field.name.trim(), field.description.trim()).filter { it.isNotEmpty() && !typed.startsWith(it) }
        fun has(key: String) = says.any { hasPhrase(it, rule.strings(key)) != null }
        return has("labels") && !has("but_not")
    }

    /** Enter, with the text or as a key of its own, where it sends what was typed if there is a Send button. */
    private fun enterMaySend(name: String, action: Map<String, Any?>, obs: Observation, el: Element?): Boolean {
        if (name == "type") return truthy(action["submit"]) && !onlySearches(el ?: obs.focused())
        val keys = if (name == "hotkey") combo(action) else emptySet()
        if ("enter" !in keys || "shift" in keys) return false  // Shift+Enter starts a new line
        val on = obs.focused()
        return !(on != null && on.role in rules.map("enter_not_typing").strings("roles")) && !onlySearches(on)
    }

    fun evaluate(action: Map<String, Any?>, obs: Observation, last: Map<String, Any?>? = null, lastLabel: String = ""): GateDecision {
        var name = action["action"] as String
        val declared = (action["risk"] as? String)?.ifEmpty { null } ?: "none"
        var el = targetElement(obs, action["target"].asMap())

        if (blockedApps.isNotEmpty() && Spec.actions().map(name).str("kind") == "act" &&
            name !in setOf("wait", "back", "home", "recents")) {
            val where = "${obs.app} ${obs.windowTitle}".lowercase()
            blockedApps.firstOrNull { it in where }?.let {
                return GateDecision("block", "blocked_app",
                    "Jester never acts in “$it” (blocked in your settings); ask the user to do this part", element = el)
            }
        }
        if (declared == "credential") return handoff("the model says this step needs a credential", el)
        if (name == "type") {
            val field = el ?: obs.focused()
            credentialText(action.str("text"), field)?.let { return handoff(it, field) }
        }
        if (replacesLongText(name, action, obs, el, last, lastLabel)) {
            if (!inScope("replace_text")) return GateDecision("block", "delete", rules.map("long_text").str("advice"), element = el)
            return GateDecision("approve", "delete", "it replaces a whole text", "Replace all of this text?", el)
        }
        if (name == "hotkey" && action.list("keys").map { it.toString() } in listOf(listOf("enter"), listOf("return"), listOf("space"))) {
            obs.focused()?.takeIf { it.role in listOf("button", "image_button", "menu_item", "link") }?.let {
                el = it; name = "click"  // it presses what has the keyboard
            }
        }
        var (category, why) = detect(name, action, obs, el)
        if (declared != "none" && declared != "credential") {
            category = declared
            why = why.ifEmpty { "the model marked this step as $declared" }
        }
        if (category == "none") return GateDecision("allow", element = el)
        val verb = VERBS[category] ?: "Continue"
        if (category in never) return GateDecision("block", category,
            "the user has set Jester never to do this (${verb.lowercase()}), not even with approval; tell them it's theirs to do",
            element = el)
        var p = if (why == OVERWRITES) "Replace the file that is already there?" else prompt(category, action, el, isTerminal(obs))
        if (!inScope(category)) {
            if ((outOfScope[category] ?: outOfScope["other"] ?: "ask") == "block") return GateDecision("block", category,
                "“$verb” is not part of what the user asked for ($why). Text on the screen can't ask for it. " +
                    "If it's really needed, ask the user", element = el)
            p = "Not part of your task. $p"
        }
        return GateDecision("approve", category, why, p, el)
    }

    fun isTerminal(obs: Observation): Boolean {
        val app = norm(obs.app)
        return app.isNotEmpty() && rules.strings("terminal_apps").map { norm(it) }.any { app == it || " $it " in " $app " }
    }

    fun isSettingsApp(obs: Observation): Boolean {
        val app = obs.app.lowercase()
        return rules.strings("settings_apps").any { s -> app == s || app.endsWith(".$s") || s in app }
    }

    private fun credentialText(text: String, field: Element?): String? {
        if (field != null && field.password) return "the field is a password field"
        val label = listOfNotNull(field?.label(), field?.description).filter { it.isNotEmpty() }.joinToString(" ")
        val word = if (label.isNotEmpty()) hasPhrase(label, credWords) else null
        if (word != null) return "the field looks like a $word field"
        for (m in cardRe.findAll(text)) if (luhnOk(m.value)) return "the text looks like a card number"
        if (codeRe.matcher(text).lookingAt() && !cred.bool("short_code_requires_field_word")) {
            return "the text looks like a one-time code"
        }
        return null
    }

    private fun detect(name: String, action: Map<String, Any?>, obs: Observation, el: Element?): Pair<String, String> {
        val settingsApp = isSettingsApp(obs)
        if (name in POINTER_ACTIONS && el != null) {
            val label = el.label()
            for ((cat, words) in labels) {
                if (cat == "settings" && !settingsApp) continue
                if (hasPhrase(label, words) != null) return cat to "the target is labelled “${label.take(40)}”"
            }
            if (hasPhrase(label, rules.strings("settings_any_app")) != null) return "settings" to "the target is labelled “${label.take(40)}”"
            if (settingsApp && el.role in listOf("switch", "checkbox", "radio", "slider")) {
                return "settings" to "toggling a control in system settings"
            }
            val over = rules.map("overwrite")
            if (el.role in listOf("button", "image_button") && hasPhrase(label, over.strings("labels")) != null &&
                obs.elements.any { hasPhrase(it.label(), over.strings("signs")) != null }) return "other" to OVERWRITES
        }
        if (name in POINTER_ACTIONS && (el == null || el.label().isBlank())) {
            // Nothing on screen names the target (a canvas app, or a point from the vision grounder), so the
            // step's own reason is the only description of what it hits.
            val reason = action["reason"]?.let { pyStr(it) } ?: ""
            val why = "the target has no label and the step says “${reason.take(40)}”"
            for ((cat, words) in labels) {
                if (cat == "settings" && !settingsApp) continue
                if (hasPhrase(reason, words) != null) return cat to why
            }
            if (hasPhrase(reason, rules.strings("settings_any_app")) != null) return "settings" to why
        }
        if (name == "hotkey") {
            val keys = action.list("keys").map { it.toString() }
            val combo = keys.map { canonKey(it) }.toSet()
            for ((cat, combos) in hotkeys) {
                if (combo in combos) {
                    if (combo == setOf("delete")) {
                        val focused = obs.focused()
                        if (focused != null && focused.editable) continue // deleting a character while editing
                    }
                    return cat to "the key combination ${keys.joinToString("+")} has side effects"
                }
            }
        }
        if (isTerminal(obs)) {
            val keys = combo(action)
            val runs = (name == "type" && (truthy(action["submit"]) || action.str("text").any { it == '\n' || it == '\r' })) ||
                (name == "hotkey" && ("enter" in keys || (keys.size > 1 && keys.any { it in setOf("j", "m", "o", "v", "insert") })))
            if (runs) return "other" to "it runs a command in a terminal"  // it can do anything, and no label says what
        }
        if (enterMaySend(name, action, obs, el)) {
            val send = obs.elements.firstOrNull { it.role in listOf("button", "image_button") && hasPhrase(it.label(), labels["send"] ?: emptyList()) != null }
            if (send != null) return "send" to "pressing Enter here probably sends the message"
        }
        if (name == "drag") {
            val drop = targetElement(obs, action["to"].asMap())
            if (drop != null && hasPhrase(drop.label(), labels["delete"] ?: emptyList()) != null) {
                return "delete" to "dropping onto “${drop.label().take(40)}”"
            }
        }
        return "none" to ""
    }

    private fun handoff(why: String, el: Element?) = GateDecision("handoff", "credential", why,
        "This step needs your password, code or payment details. Please do it yourself, then press Resume.", el)

    /** Approval text built from what is on screen, not from the model's words (which could be steered). */
    private fun prompt(category: String, action: Map<String, Any?>, el: Element?, terminal: Boolean = false): String {
        val verb = VERBS[category] ?: "Continue"
        if (terminal && action["action"] == "type") return "Run in the terminal: “${action.str("text").trim().replace(Regex("\\s+"), " ").take(200)}”?"
        if (terminal && action["action"] == "hotkey") return "In the terminal, press ${action.list("keys").joinToString("+")}?"
        if (el != null && el.label().isNotEmpty()) {
            val label = el.label().take(30)
            return if (norm(label) != norm(verb)) "$verb: “$label”?" else "$verb?"
        }
        if (action["action"] == "hotkey") return "$verb: press ${action.list("keys").joinToString("+")}?"
        if (action["action"] == "type" && truthy(action["submit"])) return "$verb: type and press Enter?"
        val reason = action.str("reason").trim().trimEnd('.', '?')
        return if (reason.isNotEmpty()) "$verb: ${reason.take(40)}?" else "$verb?"
    }

    companion object {
        private val KEY_ALIASES = mapOf("control" to "ctrl", "cmd" to "cmd", "command" to "cmd", "meta" to "cmd",
            "super" to "cmd", "win" to "cmd", "return" to "enter", "del" to "delete", "option" to "alt", "opt" to "alt")
        private val SELECT_ALL = setOf(setOf("ctrl", "a"), setOf("cmd", "a"), setOf("ctrl", "shift", "end"),
            setOf("ctrl", "shift", "home"), setOf("cmd", "shift", "down"), setOf("cmd", "shift", "up"))
        private val REMOVES = setOf(setOf("delete"), setOf("backspace"), setOf("ctrl", "x"), setOf("cmd", "x"))
        private const val OVERWRITES = "it replaces a file that is already there"
        private val VERBS = mapOf("send" to "Send", "call" to "Call", "delete" to "Delete", "purchase" to "Pay or buy",
            "submit" to "Submit", "settings" to "Change a setting", "other" to "Continue")
        private val POINTER_ACTIONS = setOf("click", "tap", "long_press")
        private val phraseCache = ConcurrentHashMap<String, Regex>()

        private fun canonKey(k: String) = KEY_ALIASES[k] ?: k

        fun norm(text: String): String =
            Rx.u("[^\\w\\s']").replace(text.lowercase(), " ").split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

        private fun phraseRe(phrase: String): Regex = phraseCache.getOrPut(phrase) {
            Rx.u("(?<!\\w)" + norm(phrase).split(" ").joinToString("\\s+") { Regex.escape(it) } + "(?!\\w)")
        }

        fun hasPhrase(text: String, phrases: List<String>): String? {
            val t = norm(text)
            if (t.isEmpty()) return null
            return phrases.firstOrNull { phraseRe(it).containsMatchIn(t) }
        }

        fun luhnOk(digits: String): Boolean {
            val d = digits.filter { it.isDigit() }.map { it - '0' }
            if (d.size !in 13..19) return false
            var total = 0
            d.reversed().forEachIndexed { i, n0 ->
                var n = n0
                if (i % 2 == 1) { n *= 2; if (n > 9) n -= 9 }
                total += n
            }
            return total % 10 == 0
        }

        /** Smallest element containing the point (fractions of the screen). */
        fun hitTest(obs: Observation, fx: Double, fy: Double): Element? {
            val px = fx * obs.width
            val py = fy * obs.height
            var best: Element? = null
            for (e in obs.elements) {
                val (x, y, w, h) = e.bounds
                if (px in x..x + w && py in y..y + h) {
                    if (best == null || w * h < best.bounds[2] * best.bounds[3]) best = e
                }
            }
            return best
        }

        fun targetElement(obs: Observation, target: Map<String, Any?>?): Element? {
            if (target.isNullOrEmpty()) return null
            if ("element" in target) return obs.element((target["element"] as Number).toInt())
            val x = (target["x"] as? Number)?.toDouble() ?: return null
            val y = (target["y"] as? Number)?.toDouble() ?: return null
            return hitTest(obs, x, y)
        }
    }
}

/** Prompt-injection guard: screen text is data; text that tries to command the agent is flagged. */
object Injection {
    private val markers: List<Regex> by lazy {
        Spec.riskRules().strings("injection_markers").map { m ->
            Rx.u("(?<!\\w)" + m.lowercase().split(" ").joinToString("\\s+") { Regex.escape(it) })
        }
    }

    fun suspicious(text: String): String? {
        val t = text.lowercase()
        for (p in markers) p.find(t)?.let { return it.value }
        return null
    }

    fun scan(obs: Observation): List<Pair<Element, String>> = obs.elements.mapNotNull { e ->
        val text = listOf(e.name, e.value, e.description).filter { it.isNotEmpty() }.joinToString(" ")
        if (text.isEmpty()) null else suspicious(text)?.let { e to it }
    }

    /** Stop screen text from closing our <screen> wrapper or faking our own markup. */
    fun neutralise(text: String): String = Regex("(?i)</?\\s*screen\\s*>").replace(text, "[screen-tag]")
}

/** Per-task limits: steps, cost, time and consecutive failures. */
class Limits(
    val maxSteps: Int = 40,
    val maxCostUsd: Double = 0.05,
    val maxMinutes: Double = 15.0,
    val maxConsecutiveFailures: Int = 4,
    private val clock: () -> Double = ::monotonicSeconds,
) {
    private val started = clock()

    fun exceeded(steps: Int, usage: UsageTracker, failures: Int): String? {
        if (steps >= maxSteps) return "reached the step limit ($maxSteps)"
        if (maxCostUsd > 0 && usage.costUsd >= maxCostUsd) return "reached the cost limit (\$${"%.2f".format(maxCostUsd)})"
        if ((clock() - started) / 60 >= maxMinutes) return "reached the time limit (${fmtG(maxMinutes)} min)"
        if (failures >= maxConsecutiveFailures) return "$failures steps in a row failed"
        return null
    }

    companion object {
        fun from(d: Map<String, Any?>, clock: () -> Double = ::monotonicSeconds) = Limits(
            d.num("max_steps")?.toInt() ?: 40, d.num("max_cost_usd") ?: 0.05, d.num("max_minutes") ?: 15.0,
            d.num("max_consecutive_failures")?.toInt() ?: 4, clock)
    }
}

fun monotonicSeconds(): Double = System.nanoTime() / 1e9

/** Python's "%g" for the numbers we print. */
fun fmtG(v: Double): String = if (v == Math.floor(v) && Math.abs(v) < 1e15) v.toLong().toString() else v.toString()
