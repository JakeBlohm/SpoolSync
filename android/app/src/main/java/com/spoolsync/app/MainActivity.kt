package com.spoolsync.app

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.spoolsync.app.ui.AppNav

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handleConnectIntent(intent)
        setContent {
            AppNav(this)
        }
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
