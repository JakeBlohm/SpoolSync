package com.spoolsync.app

import android.content.Intent
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.spoolsync.app.ui.AppNav
import com.spoolsync.app.ui.SpoolSyncTheme
import kotlinx.coroutines.flow.MutableStateFlow

class MainActivity : ComponentActivity() {
    val tags = MutableStateFlow<Tag?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handleConnectIntent(intent)
        setContent {
            SpoolSyncTheme {
                AppNav(this, tags)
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
    }

    private fun handleConnectIntent(intent: Intent?) {
        val data = intent?.data ?: return
        val result = parseConnectLink(data.toString()) ?: return
        Prefs.save(this, result.first, result.second)
        Toast.makeText(this, "Connected to ${result.first}", Toast.LENGTH_SHORT).show()
    }
}
