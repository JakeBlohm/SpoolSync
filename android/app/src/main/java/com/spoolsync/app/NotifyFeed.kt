package com.spoolsync.app

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import java.net.URLEncoder
import java.nio.charset.StandardCharsets

@Serializable
data class AppNotification(
    @SerialName("id") val id: Int,
    @SerialName("kind") val kind: String = "",
    @SerialName("title") val title: String = "",
    @SerialName("body") val body: String = "",
    @SerialName("url") val url: String = "/"
)

@Serializable
data class NotificationFeed(
    @SerialName("boot") val boot: String = "",
    @SerialName("last_id") val lastId: Int = 0,
    @SerialName("items") val items: List<AppNotification> = emptyList()
)

/**
 * Where the phone is in the server's notification feed (GET /api/notifications). The first poll after
 * the app starts (or after the server restarted) only takes the cursor, so old alerts never replay.
 */
class NotifyCursor(var boot: String = "", var after: Int = -1) {
    fun url(base: String, waitSeconds: Int): String {
        val b = URLEncoder.encode(boot, StandardCharsets.UTF_8.name())
        return "${base.trimEnd('/')}/api/notifications?after=$after&boot=$b&wait=$waitSeconds"
    }

    /** Takes a poll's answer; returns the notifications to show now. */
    fun accept(feed: NotificationFeed): List<AppNotification> {
        val fresh = after >= 0 && feed.boot == boot
        val show = if (fresh) feed.items.filter { it.id > after } else emptyList()
        boot = feed.boot
        after = maxOf(feed.lastId, feed.items.maxOfOrNull { it.id } ?: 0, if (fresh) after else 0)
        return show
    }
}

/** Full page URL for a notification's path ("/spools.html#spool-3"). */
fun pageUrl(base: String, path: String): String =
    if (path.startsWith("http://") || path.startsWith("https://")) path
    else base.trimEnd('/') + "/" + path.trimStart('/')
