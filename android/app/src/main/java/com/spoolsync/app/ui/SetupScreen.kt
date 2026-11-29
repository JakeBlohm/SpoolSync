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
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import com.spoolsync.app.spoolsSetUp
import com.spoolsync.app.spoolsToSetUp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Spools that still need tags. A spool drops off once a tag is linked to it; "Show done" brings them back. */
@Composable
fun SetupScreen(context: Context, onNavigate: (String) -> Unit) {
    if (Prefs.url(context).isEmpty()) {
        Text("Set the server URL in Settings")
        return
    }

    var spools by remember { mutableStateOf<List<Spool>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var showDone by remember { mutableStateOf(false) }

    // Reloads each time the screen is opened, so a spool just written disappears.
    LaunchedEffect(Unit) {
        try {
            spools = withContext(Dispatchers.IO) {
                ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp()).spools()
            }
        } catch (e: Exception) {
            error = e.message ?: "Failed to load spools"
        }
    }

    Column {
        error?.let { Text(it, color = Color.Red, modifier = Modifier.padding(12.dp)) }
        val all = spools ?: return@Column
        val todo = spoolsToSetUp(all)
        val done = spoolsSetUp(all)

        Text(
            if (todo.isEmpty()) "Every spool has a tag" else "${todo.size} spools to tag. Tap one to write its tags.",
            modifier = Modifier.padding(12.dp)
        )
        LazyColumn {
            items(todo) { spool -> SetupRow(spool, onNavigate) }
            if (done.isNotEmpty()) {
                item {
                    TextButton(onClick = { showDone = !showDone }, modifier = Modifier.padding(horizontal = 4.dp)) {
                        Text(if (showDone) "Hide done (${done.size})" else "Show done (${done.size})")
                    }
                }
                if (showDone) {
                    items(done) { spool -> SetupRow(spool, onNavigate, doneLabel = true) }
                }
            }
        }
    }
}

@Composable
private fun SetupRow(spool: Spool, onNavigate: (String) -> Unit, doneLabel: Boolean = false) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { onNavigate(Routes.write(spool.id)) }
            .padding(12.dp)
    ) {
        Box(
            modifier = Modifier
                .size(16.dp)
                .background(Color(android.graphics.Color.parseColor(spool.colourHex)), CircleShape)
        )
        Spacer(modifier = Modifier.width(8.dp))
        Column {
            Text(spool.label)
            Text(if (doneLabel) "Done · tap to write again" else "${spool.material} · #${spool.id}")
        }
    }
}
