package com.spoolsync.app

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class HexTest {
    @Test
    fun roundTrip() {
        val bytes = byteArrayOf(0x60.toByte(), 0xEA.toByte(), 0x12.toByte(), 0x21.toByte())
        assertArrayEquals(bytes, hexToBytes(bytes.toHex()))
    }

    @Test
    fun spacedHexToBytes() {
        assertArrayEquals(
            byteArrayOf(0x60.toByte(), 0xEA.toByte(), 0x12.toByte(), 0x21.toByte()),
            hexToBytes("60 ea 12 21")
        )
    }

    @Test
    fun toHexIsUppercase() {
        assertEquals("60EA1221", byteArrayOf(0x60.toByte(), 0xEA.toByte(), 0x12.toByte(), 0x21.toByte()).toHex())
    }

    @Test
    fun oddLengthThrows() {
        assertThrows(IllegalArgumentException::class.java) {
            hexToBytes("ABC")
        }
    }
}
