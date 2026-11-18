@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.spoolsync.app.ui

import android.content.Context
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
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
import com.spoolsync.app.Preset
import com.spoolsync.app.UrlConnectionHttp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
fun PresetsScreen(context: Context) {
    var presets by remember { mutableStateOf<List<Preset>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    if (Prefs.url(context).isEmpty()) {
        Text("Set the server URL in Settings")
        return
    }

    LaunchedEffect(Unit) {
        try {
            presets = withContext(Dispatchers.IO) {
                ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp()).presets()
            }
        } catch (e: Exception) {
            error = e.message ?: "Failed to load presets"
        }
    }

    error?.let {
        Text(it, color = Color.Red)
    }

    presets?.let { list ->
        LazyColumn {
            items(list) { preset ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(12.dp)
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(preset.name)
                        Text("${preset.brand} / ${preset.material}")
                        Text(preset.cfsMaterialCode ?: "")
                    }

                    if (preset.cfsVerified != true) {
                        Spacer(modifier = Modifier.width(8.dp))
                        AssistChip(
                            onClick = {},
                            label = { Text("Unverified") }
                        )
                    }
                }
            }
        }
    }
}
