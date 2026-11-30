package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TagLookupTest {
    private fun result(key: String, valid: Boolean, serial: String?, colour: String = "0FF8800") =
        TagInspectResult(
            key = key,
            plain = null,
            valid = valid,
            fields = if (valid) mapOf("serial" to (serial ?: ""), "colour" to colour) else null
        )

    private fun spool(id: Int, hex: String) = Spool(
        id = id, presetId = 1, presetName = "PLA", brand = "B", material = "PLA",
        colourHex = hex, colourName = "", label = "", remainingG = 500.0, initialG = 1000.0,
        fullG = 1000.0, percent = 50, low = false, lowThresholdG = 100.0, tagUid = null,
        serial = "", location = "", notes = "", archived = false, openedAt = null, createdAt = null
    )

    @Test
    fun readsSpoolIdFromSerialOfPayloadKeyInUse() {
        val r = TagInspectResponse(
            listOf(result("D_KEY", true, "000118"), result("U_KEY", true, "000007")),
            payloadKeyInUse = "D_KEY"
        )
        assertEquals(TagClaim(118, "0FF8800"), TagLookup.claimedSpool(r))
    }

    @Test
    fun fallsBackToAnyValidResult() {
        val r = TagInspectResponse(listOf(result("D_KEY", false, null), result("U_KEY", true, "000042")), "D_KEY")
        assertEquals(42, TagLookup.claimedSpool(r)?.spoolId)
    }

    @Test
    fun noClaimWithoutUsableSerial() {
        assertNull(TagLookup.claimedSpool(TagInspectResponse(listOf(result("D_KEY", false, null)), "D_KEY")))
        assertNull(TagLookup.claimedSpool(TagInspectResponse(listOf(result("D_KEY", true, "00A001")), "D_KEY")))
        assertNull(TagLookup.claimedSpool(TagInspectResponse(listOf(result("D_KEY", true, "000000")), "D_KEY")))
    }

    @Test
    fun matchNeedsSameIdAndColour() {
        val claim = TagClaim(118, "0FF8800")
        assertTrue(TagLookup.matches(claim, spool(118, "#ff8800")))
        assertFalse(TagLookup.matches(claim, spool(118, "#000000")))
        assertFalse(TagLookup.matches(claim, spool(119, "#FF8800")))
    }
}
