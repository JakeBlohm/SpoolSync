package com.spoolsync.app

interface MifareIo {
    fun authA(sector: Int, key: ByteArray): Boolean
    fun read(block: Int): ByteArray
    fun write(block: Int, data: ByteArray)
}
