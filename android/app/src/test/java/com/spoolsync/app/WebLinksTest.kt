package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Test

class WebLinksTest {
    @Test
    fun trimsTrailingSlash() {
        assertEquals(
            "http://192.168.1.5/spools.html#spool-abc123",
            webSpoolUrl("http://192.168.1.5/", "abc123")
        )
    }
}
