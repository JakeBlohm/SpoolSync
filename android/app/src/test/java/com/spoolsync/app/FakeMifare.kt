package com.spoolsync.app

open class FakeMifare(initialKeyA: ByteArray = TagWriter.DEFAULT_KEY) : MifareIo {
    val blocks = Array(64) { ByteArray(16) }
    var keyA: ByteArray = initialKeyA.copyOf()
    private var authenticated = false

    override fun authA(sector: Int, key: ByteArray): Boolean {
        if (sector != 1) {
            authenticated = false
            return false
        }
        authenticated = key.contentEquals(keyA)
        return authenticated
    }

    override open fun read(block: Int): ByteArray {
        check(authenticated) { "not authenticated" }
        return blocks[block].copyOf()
    }

    override fun write(block: Int, data: ByteArray) {
        check(authenticated) { "not authenticated" }
        require(data.size == 16) { "block data must be 16 bytes" }

        blocks[block] = data.copyOf()

        if (block == 7) {
            keyA = data.copyOfRange(0, 6)
            authenticated = false
        }
    }
}
