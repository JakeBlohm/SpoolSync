package com.spoolsync.app.ui

import android.content.Context
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.ui.Alignment
import com.spoolsync.app.NotifyService
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.spoolsync.app.Prefs
import com.spoolsync.app.parseConnectLink

@Composable
fun SettingsScreen(context: Context, onSaved: () -> Unit = {}) {
    val urlState = remember { mutableStateOf(Prefs.url(context)) }
    val webUrlState = remember { mutableStateOf(Prefs.webUrl(context)) }
    val tokenState = remember { mutableStateOf(Prefs.token(context)) }
    val linkState = remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .verticalScroll(rememberScrollState())
            .padding(16.dp)
    ) {
        Text("Connect to SpoolSync: scan the QR code under Settings on the web app with the phone camera, or fill this in.")
        Spacer(modifier = Modifier.height(12.dp))
        OutlinedTextField(
            value = urlState.value,
            onValueChange = { urlState.value = it },
            label = { Text("Server URL") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(12.dp))

        OutlinedTextField(
            value = webUrlState.value,
            onValueChange = {
                webUrlState.value = it
                Prefs.saveWebUrl(context, it)
            },
            label = { Text("Web app URL (blank = server URL)") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(12.dp))

        OutlinedTextField(
            value = tokenState.value,
            onValueChange = { tokenState.value = it },
            label = { Text("Token") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(12.dp))

        OutlinedTextField(
            value = linkState.value,
            onValueChange = { linkState.value = it },
            label = { Text("Paste connect link") },
            singleLine = true,
            trailingIcon = {
                TextButton(
                    onClick = {
                        parseConnectLink(linkState.value)?.let { (url, token) ->
                            urlState.value = url
                            tokenState.value = token
                        }
                    }
                ) {
                    Text("Apply")
                }
            },
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(16.dp))

        val notifyState = remember { mutableStateOf(Prefs.notifications(context)) }
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            Text("Phone notifications (print done or failed, spool low, CFS stuck)", modifier = Modifier.weight(1f))
            Switch(
                checked = notifyState.value,
                onCheckedChange = {
                    notifyState.value = it
                    Prefs.setNotifications(context, it)
                    NotifyService.sync(context)
                }
            )
        }
        Text("Which alerts are sent is set on the web app under Settings > Phone notifications. They arrive while the phone can reach the server (home Wi-Fi or Tailscale).")
        Spacer(modifier = Modifier.height(8.dp))
        OutlinedButton(
            onClick = {
                try {
                    context.startActivity(
                        Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + context.packageName))
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    )
                } catch (_: Exception) {
                }
            },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Let alerts through battery saver")
        }

        Spacer(modifier = Modifier.height(16.dp))

        Button(
            onClick = {
                Prefs.save(context, urlState.value.trim(), tokenState.value.trim())
                onSaved()
            },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Save")
        }
    }
}
