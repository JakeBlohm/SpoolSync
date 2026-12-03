package com.spoolsync.app

import kotlinx.serialization.decodeFromString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NotifyFeedTest {
    private fun feed(boot: String, last: Int, vararg ids: Int) =
        NotificationFeed(boot, last, ids.map { AppNotification(it, "test", "t$it") })

    @Test
    fun firstPollOnlyTakesTheCursor() {
        val c = NotifyCursor()
        assertTrue(c.url("http://h:8000/", 0).startsWith("http://h:8000/api/notifications?after=-1&boot=&wait=0"))
        assertEquals(emptyList<AppNotification>(), c.accept(feed("b1", 7)))
        assertEquals(7, c.after)
        assertEquals(listOf(8, 9), c.accept(feed("b1", 9, 8, 9)).map { it.id })
        assertEquals(9, c.after)
        assertEquals(emptyList<AppNotification>(), c.accept(feed("b1", 9, 9)))
    }

    @Test
    fun serverRestartDoesNotReplay() {
        val c = NotifyCursor("b1", 40)
        assertEquals(emptyList<AppNotification>(), c.accept(feed("b2", 3)))
        assertEquals("b2", c.boot)
        assertEquals(3, c.after)
        assertEquals(listOf(4), c.accept(feed("b2", 4, 4)).map { it.id })
    }

    @Test
    fun parsesServerJson() {
        val f = ApiJson.decodeFromString<NotificationFeed>(
            """{"boot":"ab12","last_id":2,"items":[{"id":2,"at":"x","kind":"print_done","title":"Print done: box","body":"took 1 h","url":"/"}]}"""
        )
        assertEquals("Print done: box", f.items[0].title)
        assertEquals("http://h:8000/spools.html#spool-3", pageUrl("http://h:8000/", "/spools.html#spool-3"))
    }
}
