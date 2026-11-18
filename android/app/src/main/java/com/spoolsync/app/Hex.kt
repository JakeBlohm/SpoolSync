package com.spoolsync.app

fun hexToBytes(s: String): ByteArray {
    val cleaned = s.replace(" ", "")
    if (cleaned.length % 2 != 0) {
        throw IllegalArgumentException("Hex string must have an even number of characters")
    }
    val bytes = ByteArray(cleaned.length / 2)
    for (i in bytes.indices) {
        val hi = cleaned[i * 2].digitToInt(16)
        val lo = cleaned[i * 2 + 1].digitToInt(16)
        bytes[i] = ((hi shl 4) or lo).toByte()
    }
    return bytes
}

fun ByteArray.toHex(): String = joinToString("") {
    (it.toInt() and 0xFF).toString(16).uppercase().padStart(2, '0')
}
