package com.spoolsync.app

import com.spoolsync.app.ui.Routes
import org.junit.Assert.assertEquals
import org.junit.Test

class RoutesTest {
    @Test
    fun spoolLinkMatchesGraphRoute() {
        // Same shape as the graph's pattern with the argument filled in (the scan screen once used "detail/{id}").
        assertEquals(Routes.SPOOL.replace("{id}", "118"), Routes.spool(118))
    }
}
