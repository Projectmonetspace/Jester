package dev.jester.agent

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

class RxTest {
    @Test
    fun unicodeWordsMatchLikePython() {
        assertTrue(Rx.u("^\\w+$").matches("café"))
        assertTrue(Rx.u("\\bdelete\\b", ignoreCase = true).containsMatchIn("Löschen oder DELETE?"))
        assertEquals(listOf("naïve", "über"), Rx.u("\\s+").split("naïve über").toList())
    }

    /** Android's ICU regex throws on the UNICODE_CHARACTER_CLASS flag, so only Rx may add it. */
    @Test
    fun noSourceUsesTheUnicodeFlagDirectly() {
        val src = File("src/main/kotlin").walk().filter { it.extension == "kt" && it.name != "Rx.kt" }
        val bad = src.flatMap { f ->
            f.readLines().mapIndexedNotNull { i, line ->
                if (Regex("""\(\?[a-zA-Z]*U[a-zA-Z]*\)|UNICODE_CHARACTER_CLASS""").containsMatchIn(line)) "${f.name}:${i + 1}" else null
            }
        }.toList()
        assertEquals(emptyList(), bad)
    }
}
