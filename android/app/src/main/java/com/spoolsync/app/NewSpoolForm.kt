package com.spoolsync.app

private val HEX_COLOR_REGEX = Regex("^#[0-9A-Fa-f]{6}$")

fun validateNewSpool(colourHex: String, grams: String): String? {
    if (!HEX_COLOR_REGEX.matches(colourHex)) {
        return "Colour must be #RRGGBB"
    }

    val value = grams.trim().toDoubleOrNull()
    if (value == null || !value.isFinite() || value <= 0.0) {
        return "Grams must be a positive number"
    }

    return null
}
