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
import androidx.compose.material3.OutlinedTextField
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
fun SettingsScreen(context: Context) {
    val urlState = remember { mutableStateOf(Prefs.url(context)) }
    val webUrlState = remember { mutableStateOf(Prefs.webUrl(context)) }
    val tokenState = remember { mutableStateOf(Prefs.token(context)) }
    val linkState = remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .verticalScroll(rememberScrollState())
            .padding(16.dp)
    ) {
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
            label = { Text("Web app URL") },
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

        Button(
            onClick = {
                Prefs.save(context, urlState.value, tokenState.value)
            },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Save")
        }
    }
}
