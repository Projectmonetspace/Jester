package dev.jester.agent

/** Only speculative connection warmup is optional. Never suppress a submitted utterance. */
object SpeechCapacity {
    fun mayPrepare(powerSave: Boolean, lowMemory: Boolean, hot: Boolean, charging: Boolean, percent: Int): Boolean =
        !powerSave && !lowMemory && !hot && (charging || percent in 21..100)
}
