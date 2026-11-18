package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class TagReaderTest {
    @Test
    fun readsBlocks456() {
        val fake = FakeMifare()
        val key = fake.keyA.copyOf()
        fake.blocks[4] = ByteArray(16) { it.toByte() }
        fake.blocks[5] = ByteArray(16) { (it + 1).toByte() }
        fake.blocks[6] = ByteArray(16) { (it + 2).toByte() }

        val blocks = TagReader(fake).read(key)

        assertEquals(3, blocks.size)
        assertTrue(blocks["4"]!!.contentEquals(fake.blocks[4]))
        assertTrue(blocks["5"]!!.contentEquals(fake.blocks[5]))
        assertTrue(blocks["6"]!!.contentEquals(fake.blocks[6]))
    }

    @Test
    fun authFailureThrows() {
        val fake = FakeMifare()
        val reader = TagReader(fake)

        try {
            reader.read(ByteArray(6) { 1 })
            fail("expected auth failure")
        } catch (e: IllegalStateException) {
            assertEquals("auth failed", e.message)
        }
    }

    @Test
    fun readErrorThrows() {
        val fake = object : FakeMifare() {
            override fun read(block: Int): ByteArray {
                if (block == 5) {
                    throw IllegalStateException("read failed")
                }
                return super.read(block)
            }
        }
        val key = fake.keyA.copyOf()
        val reader = TagReader(fake)

        try {
            reader.read(key)
            fail("expected read failure")
        } catch (e: IllegalStateException) {
            assertEquals("read failed", e.message)
        }
    }
}
