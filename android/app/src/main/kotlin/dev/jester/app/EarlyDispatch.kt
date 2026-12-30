package dev.jester.app

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/** One outstanding early launch. The microphone and UI never wait for a catalogue lookup. */
internal class EarlyDispatch {
    enum class Result { NORMAL, OPENED, UNCERTAIN }
    private enum class State { LOOKING_UP, WITHDRAWN, DISPATCHING, OPENED, FAILED }
    private val state = AtomicReference(State.LOOKING_UP)
    private val finished = CountDownLatch(1)

    /** Main thread. No new OS call can start after a successful withdrawal. */
    fun withdraw() { state.compareAndSet(State.LOOKING_UP, State.WITHDRAWN) }

    /** Worker only. Once handed to Android, a timeout or unclassified exception cannot justify a retry. */
    fun send(open: () -> Boolean) {
        if (!state.compareAndSet(State.LOOKING_UP, State.DISPATCHING)) return
        try {
            state.set(if (open()) State.OPENED else State.FAILED)
        } finally {
            finished.countDown()
        }
    }

    /** Task worker only. A slow label lookup must yield to the complete command immediately. */
    fun resolve(timeoutMs: Long = 2000): Result {
        withdraw()
        if (state.get() == State.DISPATCHING) finished.await(timeoutMs, TimeUnit.MILLISECONDS)
        return when (state.get()) {
            State.OPENED -> Result.OPENED
            State.DISPATCHING -> Result.UNCERTAIN
            else -> Result.NORMAL
        }
    }
}

/** Android may send terminal callbacks more than once. Callbacks run on the main thread. */
internal class RecognitionTurn {
    private var completed = false
    private var epoch: Long? = null
    fun current(generation: Long): Boolean {
        if (epoch == null) epoch = generation
        return !completed && epoch == generation
    }
    fun finish(): Boolean {
        if (completed) return false
        completed = true
        return true
    }
    fun valid(generation: Long) = epoch == null || epoch == generation
}
