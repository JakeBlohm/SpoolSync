@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.spoolsync.app.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.ui.Alignment
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.spoolsync.app.ApiClient
import com.spoolsync.app.Prefs
import com.spoolsync.app.Spool
import com.spoolsync.app.UrlConnectionHttp
import com.spoolsync.app.webSpoolUrl
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
fun SpoolDetailScreen(context: Context, spoolId: Int, onNavigate: (String) -> Unit) {
    var spool by remember { mutableStateOf<Spool?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    if (Prefs.url(context).isEmpty()) {
        Text("Set the server URL in Settings")
        return
    }

    LaunchedEffect(spoolId) {
        try {
            spool = withContext(Dispatchers.IO) {
                ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp()).spool(spoolId)
            }
        } catch (e: Exception) {
            error = e.message ?: "Failed to load spool"
        }
    }

    Column(modifier = Modifier.padding(16.dp)) {
        error?.let {
            Text(it, color = Color.Red)
            Spacer(modifier = Modifier.size(8.dp))
        }

        spool?.let { s ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(16.dp)
                        .background(
                            Color(android.graphics.Color.parseColor(s.colourHex.ifEmpty { "#000000" })),
                            CircleShape
                        )
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(s.label)
            }

            Spacer(modifier = Modifier.size(8.dp))
            Text("Colour: ${s.colourHex}")
            Text("${s.remainingG?.toInt() ?: 0} g · ${s.percent}%")
            Text("Location: ${s.location.ifEmpty { "—" }}")
            Text("Place: ${s.place?.label?.takeIf { it.isNotBlank() } ?: "—"}")
            Text("Moisture: ${s.moisture_status?.takeIf { it.isNotBlank() } ?: "—"}")
            Text("Serial: ${s.serial.ifEmpty { "—" }}")
            Text("Tag: ${s.tagUid ?: "No tag"}")

            Spacer(modifier = Modifier.size(16.dp))

            Button(
                onClick = { onNavigate(Routes.write(spoolId)) },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Write tags")
            }

            Spacer(modifier = Modifier.size(8.dp))

            Button(
                onClick = {
                    val url = webSpoolUrl(Prefs.webUrl(context), s.id.toString())
                    context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Open in web app")
            }
        }
    }
}
