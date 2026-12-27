package dev.jester.agent

import java.io.File

/** Read one selected task locally. Do not include raw provider replies, keystrokes or screenshots. */
object TaskHistory {
    fun recent(root: File): List<File> = root.listFiles().orEmpty()
        .filter { it.isDirectory && File(it, "steps.jsonl").isFile }
        .sortedByDescending { it.name }.take(30)

    fun summary(dir: File): String = runCatching {
        var task = ""
        var result = ""
        val steps = linkedMapOf<Int, String>()
        File(dir, "steps.jsonl").forEachLine { line ->
            val row = runCatching { Json.parseOrNull(Vault.open(line, dir.name)).asMap() }.getOrNull() ?: return@forEachLine
            val action = row.map("action")
            when (row.str("kind")) {
                "task_start" -> task = row.str("message")
                "action" -> {
                    val n = row.num("step")?.toInt() ?: return@forEachLine
                    val verb = action.str("action", "Action")
                    val label = if (verb == "open_app") "open_app " + action.str("name") else verb
                    val status = when (row.map("result")["ok"]) { true -> "done"; false -> "failed"; else -> "requested" }
                    steps[n] = "$n. $label — $status"
                }
                "task_end" -> result = (listOf(row.str("message")) + action.strings("models")).joinToString("\n")
            }
        }
        (listOf(task) + steps.values + result).filter { it.isNotBlank() }.joinToString("\n\n").ifEmpty { "No readable steps here." }
    }.getOrElse { "Couldn't read this task log." }
}
