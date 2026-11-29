package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TagSetupTest {
    private fun spool(id: Int, uid: String?, archived: Boolean = false) = Spool(
        id = id, presetId = 1, presetName = "PLA", brand = "B", material = "PLA",
        colourHex = "#FFFFFF", colourName = "", label = "S$id", remainingG = 500.0, initialG = 1000.0,
        fullG = 1000.0, percent = 50, low = false, lowThresholdG = 100.0, tagUid = uid,
        serial = "", location = "", notes = "", archived = archived, openedAt = null, createdAt = null
    )

    @Test
    fun splitsSpoolsByWhetherTheyHaveATag() {
        val all = listOf(spool(1, null), spool(2, "04AABBCC"), spool(3, null, archived = true))
        assertEquals(listOf(1), spoolsToSetUp(all).map { it.id })
        assertEquals(listOf(2), spoolsSetUp(all).map { it.id })
    }

    @Test
    fun needsTwoDifferentTags() {
        val p = TagSetupProgress()
        p.record("04AABBCC")
        assertFalse(p.done)
        assertTrue(p.alreadyWritten("04aabbcc"))
        p.record("04AABBCC")
        assertEquals(1, p.written.size)
        p.record("04DDEEFF")
        assertTrue(p.done)
    }
}
