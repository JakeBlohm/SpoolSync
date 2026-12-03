package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AppBridgeTest {
    @Test
    fun sameServerComparesOrigin() {
        assertTrue(sameServer("http://192.168.178.54:8000", "http://192.168.178.54:8000/files.html?x=1"))
        assertTrue(sameServer("https://spool.branchlab/", "https://spool.branchlab:443/live.html"))
        assertFalse(sameServer("http://192.168.178.54:8000", "http://192.168.178.54/"))
        assertFalse(sameServer("http://192.168.178.54:8000", "https://github.com/JakeBlohm"))
        assertFalse(sameServer("", "http://192.168.178.54:8000/"))
    }

    @Test
    fun tokenScriptQuotesTheToken() {
        assertEquals("", tokenScript(""))
        val js = tokenScript("a\"b\\c")
        assertTrue(js.contains("\"a\\\"b\\\\c\""))
    }

    @Test
    fun tagWrittenEventNamesSpool() {
        assertTrue(tagWrittenScript(12).contains("spoolId:12"))
    }
}
