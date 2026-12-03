package com.spoolsync.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import com.spoolsync.app.ui.SettingsScreen
import com.spoolsync.app.ui.SpoolSyncTheme
import com.spoolsync.app.ui.WebAppScreen
import kotlinx.coroutines.flow.MutableStateFlow

/** The SpoolSync web app in a WebView, plus NFC tag read/write (see ui/WebAppScreen.kt). */
class MainActivity : ComponentActivity() {
    val tags = MutableStateFlow<Tag?>(null)
    private val connected = mutableStateOf(false)
    private val reloadKey = mutableIntStateOf(0)
    private val openUrl = mutableStateOf<String?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        connected.value = Prefs.url(this).isNotBlank()
        handleConnectIntent(intent)
        handleOpenIntent(intent)
        NotifyService.createChannels(this)
        askNotificationPermission()
        NotifyService.sync(this)
        val versionName = try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: ""
        } catch (e: Exception) {
            ""
        }
        setContent {
            SpoolSyncTheme {
                Surface(color = MaterialTheme.colorScheme.background) {
                    if (connected.value) {
                        WebAppScreen(this, tags, versionName, reloadKey.intValue, openUrl.value,
                            onOpened = { openUrl.value = null }) {
                            reloadKey.intValue += 1
                            NotifyService.sync(this@MainActivity)
                        }
                    } else {
                        Box(modifier = Modifier.fillMaxSize().systemBarsPadding()) {
                            SettingsScreen(this@MainActivity) {
                                connected.value = Prefs.url(this@MainActivity).isNotBlank()
                                NotifyService.sync(this@MainActivity)
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        NfcAdapter.getDefaultAdapter(this)?.enableReaderMode(
            this,
            { tag -> tags.value = tag },
            NfcAdapter.FLAG_READER_NFC_A or NfcAdapter.FLAG_READER_SKIP_NDEF_CHECK,
            null
        )
    }

    override fun onPause() {
        super.onPause()
        NfcAdapter.getDefaultAdapter(this)?.disableReaderMode(this)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleConnectIntent(intent)
        handleOpenIntent(intent)
    }

    /** A tapped notification: open its page. */
    private fun handleOpenIntent(intent: Intent?) {
        val url = intent?.getStringExtra(EXTRA_OPEN_URL) ?: return
        intent.removeExtra(EXTRA_OPEN_URL)
        openUrl.value = url
    }

    private fun askNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33 && Prefs.notifications(this) &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
    }

    private fun handleConnectIntent(intent: Intent?) {
        val data = intent?.data ?: return
        val result = parseConnectLink(data.toString()) ?: return
        Prefs.save(this, result.first, result.second)
        Toast.makeText(this, "Connected to ${result.first}", Toast.LENGTH_SHORT).show()
        connected.value = true
        reloadKey.intValue += 1
        NotifyService.sync(this)
    }

    companion object {
        const val EXTRA_OPEN_URL = "open_url"
    }
}
