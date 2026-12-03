package com.spoolsync.app.ui

import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import com.spoolsync.app.ApiClient
import com.spoolsync.app.AppBridge
import com.spoolsync.app.Overlay
import com.spoolsync.app.Prefs
import com.spoolsync.app.UrlConnectionHttp
import com.spoolsync.app.sameServer
import com.spoolsync.app.tagWrittenScript
import com.spoolsync.app.tokenScript
import com.spoolsync.app.webSpoolUrl
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext

private const val CLOSE_DIALOG_JS =
    "(function(){var d=document.querySelectorAll('dialog[open]');if(!d.length)return false;d[d.length-1].close();return true;})()"

/**
 * The phone app is the web app (same pages as the browser) plus the phone's NFC: the page calls
 * window.SpoolSyncApp to write or read tags, and holding a tagged spool to the phone offers to open it.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebAppScreen(
    context: Context,
    tags: StateFlow<Tag?>,
    versionName: String,
    reloadKey: Int,
    openUrl: String?,
    onOpened: () -> Unit,
    onSettingsSaved: () -> Unit
) {
    var overlay by remember { mutableStateOf<Overlay?>(null) }
    var webView by remember { mutableStateOf<WebView?>(null) }
    var loadError by remember { mutableStateOf<String?>(null) }
    var found by remember { mutableStateOf<Pair<Int, String>?>(null) }  // spool id + label from a tag
    val baseUrl = Prefs.webUrl(context).trim().trimEnd('/')
    val hasNfc = remember { NfcAdapter.getDefaultAdapter(context) != null }

    // <input type=file> (Files upload, etc.)
    var fileCallback by remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    val filePicker = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val uris = WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data)
        fileCallback?.onReceiveValue(if (result.resultCode == Activity.RESULT_OK) uris else null)
        fileCallback = null
    }

    BackHandler(enabled = true) {
        val view = webView
        if (overlay != null) {
            overlay = null
        } else if (found != null) {
            found = null
        } else if (view == null) {
            (context as? Activity)?.moveTaskToBack(true)
        } else {
            // An open dialog on the page closes first; then Back goes back a page, then leaves the app.
            view.evaluateJavascript(CLOSE_DIALOG_JS) { closed ->
                if (closed != "true") {
                    if (view.canGoBack()) view.goBack() else (context as? Activity)?.moveTaskToBack(true)
                }
            }
        }
    }

    // A tag held to the phone while no NFC screen is open: look it up and offer its spool.
    val tag by tags.collectAsState()
    val tagOnEntry = remember { tags.value }
    LaunchedEffect(tag) {
        val t = tag ?: return@LaunchedEffect
        if (t === tagOnEntry || overlay != null) return@LaunchedEffect
        val client = ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp())
        val hit = withContext(Dispatchers.IO) {
            try {
                lookUpTag(client, t)?.let { id -> id to client.spool(id).label }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                null
            }
        }
        found = hit ?: (0 to "")
        delay(10_000)
        found = null
    }

    Box(modifier = Modifier.fillMaxSize().systemBarsPadding()) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { ctx ->
                WebView(ctx).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.mediaPlaybackRequiresUserGesture = false
                    settings.loadWithOverviewMode = true
                    settings.useWideViewPort = true
                    settings.userAgentString = settings.userAgentString + " SpoolSyncApp/" + versionName
                    addJavascriptInterface(AppBridge(hasNfc, versionName) { overlay = it }, AppBridge.JS_NAME)
                    webViewClient = object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                            val url = request.url.toString()
                            if (sameServer(Prefs.webUrl(ctx), url)) return false
                            try {
                                ctx.startActivity(Intent(Intent.ACTION_VIEW, request.url))
                            } catch (_: ActivityNotFoundException) {
                            }
                            return true
                        }

                        override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) {
                            loadError = null
                        }

                        override fun onPageFinished(view: WebView, url: String?) {
                            val js = tokenScript(Prefs.token(ctx))
                            if (js.isNotEmpty()) view.evaluateJavascript(js, null)
                        }

                        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                            if (request.isForMainFrame) loadError = error.description?.toString() ?: "Can't reach SpoolSync"
                        }
                    }
                    webChromeClient = object : WebChromeClient() {
                        override fun onShowFileChooser(
                            view: WebView,
                            callback: ValueCallback<Array<Uri>>,
                            params: FileChooserParams
                        ): Boolean {
                            fileCallback?.onReceiveValue(null)
                            fileCallback = callback
                            return try {
                                filePicker.launch(params.createIntent())
                                true
                            } catch (e: ActivityNotFoundException) {
                                fileCallback = null
                                false
                            }
                        }
                    }
                    setDownloadListener { url, _, _, _, _ ->
                        try {
                            ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                        } catch (_: ActivityNotFoundException) {
                        }
                    }
                    loadUrl(baseUrl)
                    webView = this
                }
            },
            update = { }
        )

        // a tapped notification
        LaunchedEffect(openUrl, webView) {
            val url = openUrl ?: return@LaunchedEffect
            val view = webView ?: return@LaunchedEffect
            overlay = null
            view.loadUrl(url)
            onOpened()
        }

        LaunchedEffect(reloadKey) {
            if (reloadKey > 0) webView?.loadUrl(Prefs.webUrl(context).trim().trimEnd('/'))
        }

        loadError?.let { err ->
            Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(modifier = Modifier.padding(24.dp), verticalArrangement = androidx.compose.foundation.layout.Arrangement.Center) {
                    Text("Can't open SpoolSync at $baseUrl", style = MaterialTheme.typography.titleMedium)
                    Spacer(modifier = Modifier.size(8.dp))
                    Text(err)
                    Text("Is the phone on the home Wi-Fi (or Tailscale)?")
                    Spacer(modifier = Modifier.size(16.dp))
                    Button(onClick = { loadError = null; webView?.reload() }, modifier = Modifier.fillMaxWidth()) { Text("Try again") }
                    TextButton(onClick = { overlay = Overlay.Settings }, modifier = Modifier.fillMaxWidth()) { Text("Server settings") }
                }
            }
        }

        found?.let { (id, label) ->
            Surface(
                modifier = Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(12.dp),
                shape = MaterialTheme.shapes.large,
                tonalElevation = 6.dp,
                shadowElevation = 6.dp
            ) {
                Row(modifier = Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        if (id > 0) "Tag: #$id $label" else "Unknown tag",
                        modifier = Modifier.weight(1f)
                    )
                    if (id > 0) {
                        TextButton(onClick = {
                            found = null
                            webView?.loadUrl(webSpoolUrl(Prefs.webUrl(context), id.toString()))
                        }) { Text("Open") }
                    } else {
                        TextButton(onClick = { found = null; overlay = Overlay.Scan }) { Text("Inspect") }
                    }
                    TextButton(onClick = { found = null }) { Text("✕") }
                }
            }
        }

        overlay?.let { current ->
            Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Column(modifier = Modifier.fillMaxSize()) {
                    Row(modifier = Modifier.fillMaxWidth().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            when (current) {
                                is Overlay.Write -> "Write NFC tags"
                                Overlay.Scan -> "Scan a tag"
                                Overlay.Settings -> "Phone app settings"
                            },
                            style = MaterialTheme.typography.titleMedium,
                            modifier = Modifier.weight(1f).padding(start = 8.dp)
                        )
                        TextButton(onClick = { overlay = null }) { Text("Close") }
                    }
                    Box(modifier = Modifier.fillMaxSize().padding(horizontal = 8.dp)) {
                        when (current) {
                            is Overlay.Write -> WriteScreen(context, tags, current.spoolId) {
                                overlay = null
                                webView?.evaluateJavascript(tagWrittenScript(current.spoolId), null)
                            }
                            Overlay.Scan -> ScanScreen(context, tags) { id ->
                                overlay = null
                                webView?.loadUrl(webSpoolUrl(Prefs.webUrl(context), id.toString()))
                            }
                            Overlay.Settings -> SettingsScreen(context) {
                                overlay = null
                                onSettingsSaved()
                            }
                        }
                    }
                }
            }
        }
    }
}
