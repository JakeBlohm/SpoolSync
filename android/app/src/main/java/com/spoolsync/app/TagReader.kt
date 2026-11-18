package com.spoolsync.app

class TagReader(private val io: MifareIo) {
    fun read(key: ByteArray): Map<String, ByteArray> {
        if (!io.authA(1, key)) {
            throw IllegalStateException("auth failed")
        }

        val blocks = LinkedHashMap<String, ByteArray>()
        for (block in listOf(4, 5, 6)) {
            val data = io.read(block)
            if (data.size != 16) {
                throw IllegalStateException("block $block must be 16 bytes")
            }
            blocks[block.toString()] = data
        }
        return blocks
    }
}
