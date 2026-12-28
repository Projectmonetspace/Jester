package dev.jester.agent

import kotlin.test.assertFalse
import kotlin.test.assertTrue
import org.junit.jupiter.api.Test

class SpeechCapacityTest {
    @Test fun pressureOnlySuppressesOptionalWork() {
        assertTrue(SpeechCapacity.mayPrepare(false, false, false, false, 21))
        assertFalse(SpeechCapacity.mayPrepare(false, false, false, false, 20))
        assertTrue(SpeechCapacity.mayPrepare(false, false, false, true, 5))
        assertFalse(SpeechCapacity.mayPrepare(false, false, false, false, Int.MIN_VALUE))
        assertFalse(SpeechCapacity.mayPrepare(true, false, false, true, 80))
        assertFalse(SpeechCapacity.mayPrepare(false, true, false, true, 80))
        assertFalse(SpeechCapacity.mayPrepare(false, false, true, true, 80))
    }
}
