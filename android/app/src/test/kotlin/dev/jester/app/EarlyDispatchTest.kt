package dev.jester.app

import java.util.concurrent.CountDownLatch
import java.util.concurrent.CyclicBarrier
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class EarlyDispatchTest {
    @Test fun terminalResultsAreConsumedOnceAndStopsInvalidated() {
        val turn = RecognitionTurn()
        assertTrue(turn.current(1))
        assertTrue(turn.current(1))
        assertTrue(turn.finish())
        assertFalse(turn.finish())
        assertFalse(turn.current(1))
        assertFalse(turn.valid(2))
        val second = RecognitionTurn()
        assertTrue(second.current(2))
        assertFalse(second.current(3))
        assertFalse(second.valid(3))
        assertTrue(second.finish())
    }

    @Test fun normalFinalDoesNotWaitForLateLookup() {
        val gate = EarlyDispatch()
        assertEquals(EarlyDispatch.Result.NORMAL, gate.resolve())
        gate.send { error("late lookup opened an app") }
        val stopped = EarlyDispatch()
        stopped.withdraw()
        stopped.send { error("cancelled lookup opened an app") }
    }

    @Test fun successFailureAndUnknownOutcomeStayDistinct() {
        for (success in listOf(true, false)) {
            val gate = EarlyDispatch()
            gate.send { success }
            gate.send { error("sent twice") }
            assertEquals(if (success) EarlyDispatch.Result.OPENED else EarlyDispatch.Result.NORMAL, gate.resolve())
        }
        val gate = EarlyDispatch()
        assertTrue(runCatching { gate.send { error("activity status unknown") } }.isFailure)
        assertEquals(EarlyDispatch.Result.UNCERTAIN, gate.resolve())
    }

    @Test fun stalledStartIsNeverRetried() {
        val gate = EarlyDispatch()
        val started = CountDownLatch(1)
        val release = CountDownLatch(1)
        val worker = Thread {
            gate.send {
                started.countDown()
                release.await(5, TimeUnit.SECONDS)
            }
        }
        worker.start()
        try {
            assertTrue(started.await(2, TimeUnit.SECONDS))
            assertEquals(EarlyDispatch.Result.UNCERTAIN, gate.resolve(1))
            gate.send { error("timed out and dispatched twice") }
        } finally {
            release.countDown()
            worker.join(2000)
        }
        assertEquals(EarlyDispatch.Result.OPENED, gate.resolve())
    }

    @Test fun racingFinalAndOpenerHaveOnlyOneOwner() {
        val pool = Executors.newSingleThreadExecutor()
        try {
            repeat(500) {
                val barrier = CyclicBarrier(2)
                val gate = EarlyDispatch()
                val opener = pool.submit<Boolean> {
                    var sent = false
                    barrier.await(3, TimeUnit.SECONDS)
                    gate.send { sent = true; true }
                    sent
                }
                barrier.await(3, TimeUnit.SECONDS)
                val result = gate.resolve()
                assertEquals(if (opener.get()) EarlyDispatch.Result.OPENED else EarlyDispatch.Result.NORMAL, result)
            }
        } finally {
            pool.shutdownNow()
        }
    }
}
