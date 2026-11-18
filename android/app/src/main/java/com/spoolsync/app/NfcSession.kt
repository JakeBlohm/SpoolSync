package com.spoolsync.app

import android.nfc.tech.MifareClassic

class MifareClassicIo(private val mc: MifareClassic) : MifareIo {
    override fun authA(sector: Int, key: ByteArray): Boolean =
        mc.authenticateSectorWithKeyA(sector, key)

    override fun read(block: Int): ByteArray = mc.readBlock(block)

    override fun write(block: Int, data: ByteArray) {
        mc.writeBlock(block, data)
    }
}
