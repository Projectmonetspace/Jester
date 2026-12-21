package dev.jester.agent

import java.io.File
import java.nio.file.Files
import org.junit.jupiter.api.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class StepLogTest {
    @Test
    fun screenshotsAreOffByDefault() {
        val root = Files.createTempDirectory("log").toFile()
        val log = StepLog("t1", root)
        assertNull(log.screenshot(1, null))
        assertFalse(log.screenshots)
        log.close()
    }

    @Test
    fun oldTaskFoldersArePruned() {
        val root = Files.createTempDirectory("log").toFile()
        val old = File(root, "old").apply { mkdirs(); File(this, "steps.jsonl").writeText("{}\n") }
        val keep = File(root, "new").apply { mkdirs(); File(this, "steps.jsonl").writeText("{}\n") }
        val other = File(root, "other").apply { mkdirs() }
        val tenDays = System.currentTimeMillis() - 10L * 86_400_000
        old.setLastModified(tenDays); other.setLastModified(tenDays)
        assertEquals(0, StepLog.prune(root, 0.0))
        assertEquals(1, StepLog.prune(root, 7.0))
        assertFalse(old.exists()); assertTrue(keep.exists()); assertTrue(other.exists())
    }
}
