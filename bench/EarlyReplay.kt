/*
 * Simulate Android TaskRunner's old opening.join(2000) and the current handoff.
 * kotlinc bench/EarlyReplay.kt android/app/src/main/kotlin/dev/jester/app/EarlyDispatch.kt -include-runtime -d /tmp/replay.jar
 * java -jar /tmp/replay.jar > /tmp/replay.csv
 * The old branch models its fallback decision. No Android OS, models or app launches.
 */
package dev.jester.app

import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

fun main() {
    println("round,case,build,lookup_delay_ms,dispatch_delay_ms,decision_ms,simulated_launches,outcome")
    for (round in 1..3) {
        for ((kind, lookup, dispatch) in listOf(
            Triple("ready", 0L, 0L), Triple("lookup", 100L, 0L),
            Triple("late_lookup", 2200L, 0L), Triple("late_os", 0L, 2200L)
        )) {
            for (updated in if (round % 2 == 1) listOf(false, true) else listOf(true, false)) {
                val gate = EarlyDispatch()
                val start = CountDownLatch(1)
                val opened = AtomicBoolean()
                val launches = AtomicInteger()
                val opener = thread {
                    if (lookup > 0) {
                        start.countDown()
                        Thread.sleep(lookup)
                    }
                    val open = {
                        launches.incrementAndGet()
                        if (dispatch > 0) {
                            start.countDown()
                            Thread.sleep(dispatch)
                        }
                        opened.set(true)
                        true
                    }
                    if (updated) gate.send(open) else open()
                    start.countDown()
                }
                start.await()
                val begin = System.nanoTime()
                val outcome = if (updated) gate.resolve() else {
                    opener.join(2000)
                    if (opened.get()) EarlyDispatch.Result.OPENED else EarlyDispatch.Result.NORMAL
                }
                val elapsed = (System.nanoTime() - begin) / 1e6
                if (outcome == EarlyDispatch.Result.NORMAL) launches.incrementAndGet()
                opener.join()
                if (updated) check(launches.get() == 1)
                val build = if (updated) "after" else "before"
                println("$round,$kind,$build,$lookup,$dispatch,$elapsed,${launches.get()},$outcome")
            }
        }
    }
}
