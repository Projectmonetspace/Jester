package dev.jester.agent

/**
 * Regexes whose `\w`, `\b` and `\s` must be Unicode-aware, like Python's `re`.
 *
 * The JVM needs the `U` (UNICODE_CHARACTER_CLASS) flag for that. Android's ICU-backed
 * `java.util.regex` is Unicode-aware already and throws on the flag, so it is only added on the JVM.
 */
internal object Rx {
    val onAndroid: Boolean = System.getProperty("java.vm.name").orEmpty().contains("Dalvik", ignoreCase = true) ||
        System.getProperty("java.vendor").orEmpty().contains("Android", ignoreCase = true)

    fun u(pattern: String, ignoreCase: Boolean = false): Regex {
        val flags = (if (ignoreCase) "i" else "") + (if (onAndroid) "" else "U")
        return Regex(if (flags.isEmpty()) pattern else "(?$flags)$pattern")
    }
}
