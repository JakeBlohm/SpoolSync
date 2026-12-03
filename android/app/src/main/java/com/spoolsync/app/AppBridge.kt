package com.spoolsync.app

import android.os.Handler
import android.os.Looper
import android.webkit.JavascriptInterface

/** What the web app can ask the phone to do. JavaScript sees it as `window.SpoolSyncApp`. */
sealed class Overlay {
    data class Write(val spoolId: Int) : Overlay()
    object Scan : Overlay()
    object Settings : Overlay()
}

class AppBridge(
    private val hasNfc: Boolean,
    private val versionName: String,
    private val show: (Overlay) -> Unit
) {
    private val main = Handler(Looper.getMainLooper())

    /** Write (and verify) the NFC tags for a spool: opens the phone's write screen. */
    @JavascriptInterface
    fun writeTag(spoolId: Int) {
        if (spoolId > 0) main.post { show(Overlay.Write(spoolId)) }
    }

    /** Read a tag: opens the scan screen (also inspects tags SpoolSync doesn't know). */
    @JavascriptInterface
    fun scanTag() {
        main.post { show(Overlay.Scan) }
    }

    /** Server address and token for the phone app. */
    @JavascriptInterface
    fun openSettings() {
        main.post { show(Overlay.Settings) }
    }

    @JavascriptInterface
    fun hasNfc(): Boolean = hasNfc

    @JavascriptInterface
    fun version(): String = versionName

    companion object {
        const val JS_NAME = "SpoolSyncApp"
    }
}

/** JavaScript run after each page load: hands the page the API token the app was connected with. */
fun tokenScript(token: String): String {
    if (token.isEmpty()) return ""
    val quoted = buildString {
        append('"')
        for (c in token) {
            when {
                c == '"' || c == '\\' -> append('\\').append(c)
                c.code < 0x20 || c.code > 0x7e -> append(String.format("\\u%04x", c.code))
                else -> append(c)
            }
        }
        append('"')
    }
    return "try{if(!localStorage.getItem('spoolsync_token')){localStorage.setItem('spoolsync_token',$quoted);location.reload();}}catch(e){}"
}

/** JavaScript that tells the page a spool's tags were written (spools.js reloads). */
fun tagWrittenScript(spoolId: Int): String =
    "window.dispatchEvent(new CustomEvent('spoolsync-tag-written',{detail:{spoolId:$spoolId}}));"

/** True if [url] is on the same server as [base], so it opens inside the app rather than in the browser. */
fun sameServer(base: String, url: String): Boolean {
    fun origin(u: String): String? {
        return try {
            val uri = java.net.URI(u.trim())
            val scheme = uri.scheme?.lowercase() ?: return null
            val host = uri.host?.lowercase() ?: return null
            val port = if (uri.port == -1) (if (scheme == "https") 443 else 80) else uri.port
            "$scheme://$host:$port"
        } catch (e: Exception) {
            null
        }
    }
    val a = origin(base) ?: return false
    return a == origin(url)
}
