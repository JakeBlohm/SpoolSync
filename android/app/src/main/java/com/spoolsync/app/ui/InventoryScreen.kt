@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.spoolsync.app.ui

import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material3.FloatingActionButton
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Scaffold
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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.roundToInt

@Composable
fun InventoryScreen(context: Context, onNavigate: (String) -> Unit) {
    var spools by remember { mutableStateOf<List<Spool>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }

    if (Prefs.url(context).isEmpty()) {
        Text("Set the server URL in Settings")
        return
    }

    LaunchedEffect(Unit) {
        try {
            spools = withContext(Dispatchers.IO) {
                ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp()).spools()
            }
        } catch (e: Exception) {
            error = e.message ?: "Failed to load spools"
        }
    }

    Scaffold(
        floatingActionButton = {
            FloatingActionButton(onClick = { onNavigate("new") }) {
                Icon(Icons.Filled.Add, contentDescription = "New spool")
            }
        }
    ) { innerPadding ->
        Column(modifier = Modifier.padding(innerPadding)) {
            error?.let {
                Text(it, color = Color.Red)
            }

            spools?.let { list ->
                LazyColumn {
                    items(list) { spool ->
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onNavigate(Routes.spool(spool.id)) }
                                .padding(12.dp)
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(16.dp)
                                    .background(
                                        Color(android.graphics.Color.parseColor(spool.colourHex ?: "#000000")),
                                        CircleShape
                                    )
                            )

                            Spacer(modifier = Modifier.width(8.dp))

                            Column(modifier = Modifier.fillMaxWidth()) {
                                Text(spool.label)
                                Text("${spool.remainingG?.toInt() ?: 0} g · ${spool.percent}%")
                                LinearProgressIndicator(
                                    progress = { (spool.percent / 100f).toFloat() },
                                    modifier = Modifier.fillMaxWidth()
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
