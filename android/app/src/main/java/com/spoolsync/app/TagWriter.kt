package com.spoolsync.app

sealed class WriteResult {
    object Ok : WriteResult()
    data class Failed(val step: String, val message: String) : WriteResult()
}

class TagWriter(private val io: MifareIo) {

    fun write(payload: TagPayload, uid: ByteArray): WriteResult {
        val blockData = LinkedHashMap<String, ByteArray>()

        for (blockNo in listOf("4", "5", "6", "7")) {
            val hex = payload.blocks[blockNo]
                ?: return WriteResult.Failed("payload", "missing block $blockNo")

            val data = try {
                hexToBytes(hex)
            } catch (e: IllegalArgumentException) {
                return WriteResult.Failed("payload", "invalid hex for block $blockNo")
            }

            if (data.size != 16) {
                return WriteResult.Failed("payload", "block $blockNo must be 16 bytes")
            }

            blockData[blockNo] = data
        }

        val keyHex = payload.keyAHex
            ?: return WriteResult.Failed("payload", "missing keyAHex")

        val derived = try {
            hexToBytes(keyHex)
        } catch (e: IllegalArgumentException) {
            return WriteResult.Failed("payload", "invalid key_a_hex")
        }

        if (derived.size != 6) {
            return WriteResult.Failed("payload", "key_a_hex must be 6 bytes")
        }

        val trailer = blockData["7"]!!
        if (!trailer.copyOfRange(0, 6).contentEquals(derived)) {
            return WriteResult.Failed("payload", "trailer key does not match key_a_hex")
        }

        var step = "auth"
        var authenticated = false
        try {
            authenticated = io.authA(1, DEFAULT_KEY) || io.authA(1, derived)
        } catch (e: Exception) {
            return WriteResult.Failed(step, e.message ?: "I/O error")
        }

        if (!authenticated) {
            return WriteResult.Failed("auth", "Tag uses an unknown key")
        }

        step = "write"
        try {
            io.write(4, blockData["4"]!!)
            io.write(5, blockData["5"]!!)
            io.write(6, blockData["6"]!!)
            io.write(7, trailer)
        } catch (e: Exception) {
            return WriteResult.Failed(step, e.message ?: "I/O error")
        }

        step = "verify-auth"
        try {
            if (!io.authA(1, derived)) {
                return WriteResult.Failed(step, "re-authentication failed")
            }
        } catch (e: Exception) {
            return WriteResult.Failed(step, e.message ?: "I/O error")
        }

        step = "verify"
        try {
            for (blockNo in listOf(4, 5, 6)) {
                val expected = blockData[blockNo.toString()]!!
                val actual = io.read(blockNo)
                if (!actual.contentEquals(expected)) {
                    return WriteResult.Failed(step, "Block $blockNo differs")
                }
            }
        } catch (e: Exception) {
            return WriteResult.Failed(step, e.message ?: "I/O error")
        }

        return WriteResult.Ok
    }

    companion object {
        val DEFAULT_KEY: ByteArray = hexToBytes("FFFFFFFFFFFF")
    }
}
