package com.spoolsync.app

/**
 * SpoolSync writes the spool id into the tag's 6-digit serial field (spoolsync/tagcodec.py), so a tag can be
 * matched to its spool by what's on it, not only by the UID the server last linked. Genuine Creality tags have
 * their own serials, so the colour on the tag must also match the spool before we trust the number.
 */
object TagLookup {
    /** The spool id a decoded tag claims, or null if no readable payload carries a numeric serial. */
    fun claimedSpool(response: TagInspectResponse): TagClaim? {
        val result = response.results.firstOrNull { it.valid && it.key == response.payloadKeyInUse }
            ?: response.results.firstOrNull { it.valid }
            ?: return null
        val fields = result.fields ?: return null
        val serial = fields["serial"] ?: return null
        if (serial.isEmpty() || !serial.all { it.isDigit() }) return null
        val id = serial.toInt()
        if (id <= 0) return null
        return TagClaim(id, fields["colour"] ?: "")
    }

    /** True when the tag's colour field ("0RRGGBB") is the spool's colour. */
    fun matches(claim: TagClaim, spool: Spool): Boolean {
        val tagHex = claim.colourField.removePrefix("0").uppercase()
        val spoolHex = spool.colourHex.removePrefix("#").uppercase()
        return spool.id == claim.spoolId && !spool.archived && tagHex.length == 6 && tagHex == spoolHex
    }
}

data class TagClaim(val spoolId: Int, val colourField: String)
