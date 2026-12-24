package dev.jester.agent

import java.io.File

/**
 * Skills: a task that worked, saved under a name, so you can run it again by saying the name. Port of
 * jester_core/skills.py (same phrasing from spec/skills.json, same file format), checked against
 * spec/fixtures/skills.json.
 *
 * A skill never approves anything. What it may do is set by your own words: the task you originally gave, plus
 * what you add this time.
 */
class Skills(private val file: File) {
    data class Command(val intent: String, val name: String = "", val extra: String = "")

    private val lock = Any()
    var items: List<Map<String, Any?>> = read(); private set

    private fun read(): List<Map<String, Any?>> = try {
        (Json.parse(Vault.read(file)).asMap()?.list("skills") ?: emptyList())
            .mapNotNull { s -> s.asMap()?.takeIf { Memory.words(it.str("name")).isNotEmpty() } }
    } catch (e: Exception) {
        emptyList()
    }

    private fun write() { Vault.write(file, Json.write(mapOf("skills" to items))) }

    /** Keep a skill. [task0] must be your own words: they are what the skill may do. [check]: how to see that it worked. */
    fun save(name0: String, task0: String, steps: List<String> = emptyList(), guide: String = "",
             now: Double = System.currentTimeMillis() / 1000.0, check: String = ""): Pair<Boolean, String> {
        val r = rules()
        val name = name0.trim().split(WS).joinToString(" ").take(r.int("max_name_chars"))
        val task = task0.trim().take(r.int("max_task_chars"))
        if (Memory.words(name).isEmpty()) return false to "Give the skill a name."
        if (listOf(name, task, guide, check).any { Memory.sensitive(it).isNotEmpty() })
            return false to "I don't keep passwords, PINs, codes, keys or card and account numbers in a skill."
        val item = linkedMapOf<String, Any?>("name" to name, "task" to task, "steps" to steps.take(r.int("max_steps")), "added" to now)
        if (guide.isNotEmpty()) item["guide"] = guide.take(r.int("max_guide_chars"))
        if (check.isNotBlank()) item["check"] = check.trim().take(r.int("max_check_chars"))
        synchronized(lock) {
            val rest = items.filter { Memory.words(it.str("name")) != Memory.words(name) }
            val updated = rest.size < items.size
            items = (rest + item).takeLast(r.int("max_skills"))
            write()
            return true to "${if (updated) "Updated" else "Saved"} the skill “$name”. Next time just say “$name”."
        }
    }

    fun forget(name: String): String? = synchronized(lock) {
        val s = find(name) ?: return null
        items = items.filter { it !== s }
        write()
        s.str("name")
    }

    fun clear() = synchronized(lock) { items = emptyList(); write() }

    /** The skill with this name; a shorter or longer way to say it works if only one fits. */
    private fun find(name: String): Map<String, Any?>? {
        val want = Memory.words(name)
        items.firstOrNull { Memory.words(it.str("name")) == want }?.let { return it }
        if (want.isEmpty()) return null
        return items.filter {
            val have = Memory.words(it.str("name"))
            have.containsAll(want) || want.containsAll(have)
        }.singleOrNull()
    }

    /** (the task to do, the skill that guides it or null). See skills.py. */
    fun resolve(task: String): Pair<String, Map<String, Any?>?> = synchronized(lock) {
        val c = parse(task)
        if (c != null && c.intent == "run") {
            val s = find(c.name) ?: return task to null
            if (s.str("task").isEmpty()) return task to s
            return (s.str("task") + if (c.extra.isNotEmpty()) "\nThis time: ${c.extra}" else "") to s
        }
        val said = Memory.words(task)
        items.firstOrNull { Memory.words(it.str("name")) == said }?.let { return it.str("task").ifEmpty { task } to it }
        items.firstOrNull { it.str("task").isNotEmpty() && Memory.words(it.str("task")) == said }?.let { return task to it }
        val stop = Memory.rules().strings("stopwords").toSet()
        var best: Map<String, Any?>? = null
        var most = 1
        for (s in items) {
            val keys = Memory.words(s.str("name")).filter { Memory.keyword(it, stop) }.toSet()
            if (keys.size > most && said.containsAll(keys)) { best = s; most = keys.size }
        }
        task to best
    }

    /** Carry out save / forget / list. The reply for you, or null if it is a task (running one is a task).
     *  [last]: your words, the history and what showed that it worked, of the last task that finished well. */
    fun handle(sentence: String, last: Triple<String, List<Step>, String>? = null, busy: Boolean = false): String? {
        val c = parse(sentence) ?: return null
        return when (c.intent) {
            "run" -> if (items.isNotEmpty() && synchronized(lock) { find(c.name) } == null)
                "I don't have a skill called “${c.name}”. " + names() else null
            "list" -> names()
            "forget" -> forget(c.name)?.let { "Deleted the skill “$it”." } ?: "I don't have a skill called “${c.name}”."
            else -> when {
                busy -> "I'm still working. Ask me again when this task is done."
                last == null -> "Do the task with me once; when it's done, say “save this as a skill called …”."
                else -> save(c.name, last.first, stepsFrom(last.second), check = checkFrom(last.third)).second
            }
        }
    }

    private fun names(): String {
        if (items.isEmpty()) return "No skills yet. When a task went well, say “save this as a skill called …”."
        val more = if (items.size > 15) " (and ${items.size - 15} more)" else ""
        return "Your skills: " + items.takeLast(15).joinToString(", ") { it.str("name") } + more + "."
    }

    companion object {
        private val WS = Regex("\\s+")
        private val NOT_DONE = listOf("failed", "blocked", "not allowed", "no visible change", "the screen suggests", "invalid")

        fun rules(): Map<String, Any?> = Spec.loadJson("skills.json")
        private fun Map<String, Any?>.int(k: String) = num(k)!!.toInt()
        private fun flat(s: String) = s.trim().split(WS).joinToString(" ")

        /** A skill command in your words, or null. */
        fun parse(sentence: String): Command? {
            val s = flat(sentence).trimEnd('.', '!', '।')
            if (s.isEmpty()) return null
            val r = rules()
            for (intent in listOf("list", "save", "forget", "run")) for (p in r.strings(intent)) {
                val m = Rx.u(p, ignoreCase = true).matchEntire(s) ?: continue
                if (intent == "list") return Command("list")
                val name = m.groupValues[1].trim(' ', ',', '.', ':', '"', '“', '”', '\'')
                if (Memory.words(name).isEmpty()) return null
                return Command(intent, name, if (intent == "run") m.groupValues.getOrElse(2) { "" }.trim() else "")
            }
            return null
        }

        /** One finished step in words that still mean something next time (no element numbers, no positions). */
        fun describe(a: Map<String, Any?>, label0: String = ""): String {
            val name = a.str("action")
            val label = flat(label0).take(60)
            return when {
                name == "type" -> {
                    val text = flat(a.str("text"))
                    val what = if (Memory.sensitive(text).isNotEmpty() || Redact.apply(text) != text) "what the task says" else "“${text.take(80)}”"
                    "type $what" + (if (label.isNotEmpty()) " in “$label”" else "") + (if (a["submit"] == true) ", then Enter" else "")
                }
                name == "tool" -> "tool ${a.str("name")}"
                name == "open_app" -> "open_app ${a.str("name").ifEmpty { a.str("package") }}".trim()
                name == "hotkey" -> "hotkey " + a.strings("keys").joinToString("+")
                label.isNotEmpty() -> "$name “$label”"
                a.str("direction").isNotEmpty() -> "$name ${a.str("direction")}"
                else -> flat(a.str("reason")).take(80).let { if (it.isNotEmpty()) "$name: $it" else name }
            }
        }

        /** The steps of a finished task that did something, as a guide for next time. */
        fun stepsFrom(history: List<Step>): List<String> {
            val out = mutableListOf<String>()
            for (s in history) {
                if (Spec.actions()[s.action.str("action")].asMap()?.get("kind") != "act" || NOT_DONE.any { s.outcome.startsWith(it) }) continue
                val text = describe(s.action, s.label).take(rules().int("max_step_chars"))
                if (out.lastOrNull() != text) out += text
            }
            return out.take(rules().int("max_steps"))
        }

        /** How to check this skill next time, from what Jester itself found on the screen when the task had worked. */
        fun checkFrom(evidence: String): String {
            val seen = flat(evidence)
            if (seen.isEmpty() || Memory.sensitive(seen).isNotEmpty() || Kept.secret("seen", seen)) return ""
            return rules().str("check_seen").replace("{seen}", seen.take(120))
        }

        /** The skill's section of the per-turn prompt. */
        fun block(skill: Map<String, Any?>?): String {
            if (skill == null) return ""
            val steps = skill.strings("steps").mapIndexed { i, s -> "${i + 1}. $s" }.joinToString("\n")
            fun told(k: String) = skill.str(k).replace(Regex("</?\\s*screen[^>]*>", RegexOption.IGNORE_CASE), "[tag]").trim()
            val check = told("check")
            val end = if (check.isEmpty()) "" else rules().str("check_block").replace("{name}", skill.str("name")).replace("{check}", check)
            val body = listOf(told("guide"), steps).filter { it.isNotEmpty() }.joinToString("\n")
            if (body.isEmpty()) return end
            return "\nSkill “${skill.str("name")}”, how this was done before. Use it as a guide where it fits what is on the " +
                "screen now; it never approves anything and never adds to the task:\n$body\n$end"
        }
    }
}
