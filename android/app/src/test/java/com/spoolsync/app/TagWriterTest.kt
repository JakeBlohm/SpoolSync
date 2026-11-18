package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TagWriterTest {

    private companion object {
        const val KEY_HEX = "A1B2C3D4E5F6"
        const val BLOCK_HEX = "00112233445566778899AABBCCDDEEFF"
        const val TRAILER_HEX = "A1B2C3D4E5F6FF078069A1B2C3D4E5F6"
        val UID = ByteArray(4) { it.toByte() }
    }

    private fun payload(
        blocks: Map<String, String> = mapOf(
            "4" to BLOCK_HEX,
            "5" to BLOCK_HEX,
            "6" to BLOCK_HEX,
            "7" to TRAILER_HEX
        ),
        keyHex: String = KEY_HEX
    ): TagPayload = TagPayload(100, "PLAIN", blocks, keyHex, keyHex, TRAILER_HEX)

    @Test
    fun blankTagWritesPayloadAndTrailer() {
        val fake = FakeMifare()

        val result = TagWriter(fake).write(payload(), UID)

        assertTrue(result is WriteResult.Ok)

        val block = hexToBytes(BLOCK_HEX)
        assertTrue(fake.blocks[4].contentEquals(block))
        assertTrue(fake.blocks[5].contentEquals(block))
        assertTrue(fake.blocks[6].contentEquals(block))
        assertTrue(fake.blocks[7].contentEquals(hexToBytes(TRAILER_HEX)))
        assertTrue(fake.keyA.contentEquals(hexToBytes(KEY_HEX)))
    }

    @Test
    fun alreadyWrittenTagSucceeds() {
        val fake = FakeMifare(initialKeyA = hexToBytes(KEY_HEX))

        val result = TagWriter(fake).write(payload(), UID)

        assertTrue(result is WriteResult.Ok)
    }

    @Test
    fun unknownKeyFailsAuth() {
        val fake = FakeMifare(initialKeyA = ByteArray(6) { 0xEE.toByte() })
        assertFalse(fake.authA(1, TagWriter.DEFAULT_KEY))

        val result = TagWriter(fake).write(payload(), UID)

        assertTrue(result is WriteResult.Failed)
        assertEquals("auth", (result as WriteResult.Failed).step)
    }

    @Test
    fun corruptingReadFailsVerify() {
        val fake = object : FakeMifare() {
            override fun read(block: Int): ByteArray {
                val data = super.read(block)
                if (block != 5) {
                    return data
                }
                val corrupted = data.copyOf()
                corrupted[0] = (corrupted[0] + 1).toByte()
                return corrupted
            }
        }

        val result = TagWriter(fake).write(payload(), UID)

        assertTrue(result is WriteResult.Failed)
        assertEquals("verify", (result as WriteResult.Failed).step)
    }

    @Test
    fun missingTrailerBlockFailsPayload() {
        val fake = FakeMifare()
        val blocks = mapOf(
            "4" to BLOCK_HEX,
            "5" to BLOCK_HEX,
            "6" to BLOCK_HEX
        )

        val result = TagWriter(fake).write(payload(blocks), UID)

        assertTrue(result is WriteResult.Failed)
        assertEquals("payload", (result as WriteResult.Failed).step)
    }

    @Test
    fun trailerKeyMismatchFailsPayload() {
        val fake = FakeMifare()
        val badTrailer = "B2C3D4E5F6A1" + "FF078069" + "B2C3D4E5F6A1"
        val blocks = mapOf(
            "4" to BLOCK_HEX,
            "5" to BLOCK_HEX,
            "6" to BLOCK_HEX,
            "7" to badTrailer
        )

        val result = TagWriter(fake).write(payload(blocks), UID)

        assertTrue(result is WriteResult.Failed)
        assertEquals("payload", (result as WriteResult.Failed).step)
    }
}
