@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.spoolsync.app.ui

import android.content.Context
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExposedDropdownMenuBox
import androidx.compose.material3.ExposedDropdownMenuDefaults
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.spoolsync.app.ApiClient
import com.spoolsync.app.NewSpool
import com.spoolsync.app.Prefs
import com.spoolsync.app.Preset
import com.spoolsync.app.UrlConnectionHttp
import com.spoolsync.app.validateNewSpool
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
fun NewSpoolScreen(context: Context, onNavigate: (String) -> Unit) {
    val scope = rememberCoroutineScope()
    var presets by remember { mutableStateOf<List<Preset>?>(null) }
    var selectedPreset by remember { mutableStateOf<Preset?>(null) }
    var expanded by remember { mutableStateOf(false) }
    var colourHex by remember { mutableStateOf("") }
    var colourName by remember { mutableStateOf("") }
    var grams by remember { mutableStateOf("") }
    var location by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var saving by remember { mutableStateOf(false) }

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

    LaunchedEffect(selectedPreset) {
        selectedPreset?.let { preset ->
            colourHex = preset.colourHex
            grams = preset.netWeightG.toString()
        }
    }

    Column(modifier = Modifier.padding(16.dp)) {
        error?.let {
            Text(it, color = Color.Red)
            Spacer(modifier = Modifier.height(8.dp))
        }

        ExposedDropdownMenuBox(
            expanded = expanded,
            onExpandedChange = { expanded = it }
        ) {
            OutlinedTextField(
                value = selectedPreset?.name ?: "",
                onValueChange = {},
                readOnly = true,
                label = { Text("Preset") },
                trailingIcon = { ExposedDropdownMenuDefaults.TrailingIcon(expanded) },
                modifier = Modifier
                    .fillMaxWidth()
            )

            DropdownMenu(
                expanded = expanded,
                onDismissRequest = { expanded = false }
            ) {
                presets?.forEach { preset ->
                    DropdownMenuItem(
                        text = { Text(preset.name) },
                        onClick = {
                            selectedPreset = preset
                            expanded = false
                        }
                    )
                }
            }
        }

        Spacer(modifier = Modifier.height(8.dp))

        OutlinedTextField(
            value = colourHex,
            onValueChange = { colourHex = it },
            label = { Text("Colour hex") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(8.dp))

        OutlinedTextField(
            value = colourName,
            onValueChange = { colourName = it },
            label = { Text("Colour name") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(8.dp))

        OutlinedTextField(
            value = grams,
            onValueChange = { grams = it },
            label = { Text("Grams") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(8.dp))

        OutlinedTextField(
            value = location,
            onValueChange = { location = it },
            label = { Text("Location") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth()
        )

        Spacer(modifier = Modifier.height(16.dp))

        Button(
            onClick = {
                val validationError = validateNewSpool(colourHex, grams)
                if (validationError != null) {
                    error = validationError
                    return@Button
                }

                val preset = selectedPreset
                if (preset == null) {
                    error = "Choose a preset"
                    return@Button
                }

                saving = true
                error = null

                scope.launch {
                    try {
                        val created = withContext(Dispatchers.IO) {
                            ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp())
                                .createSpool(
                                    NewSpool(
                                        presetId = preset.id,
                                        colourHex = colourHex,
                                        colourName = colourName,
                                        remainingG = grams.toDouble(),
                                        location = location
                                    )
                                )
                        }
                        onNavigate(Routes.spool(created.id))
                    } catch (e: Exception) {
                        error = e.message ?: "Failed to create spool"
                    } finally {
                        saving = false
                    }
                }
            },
            enabled = !saving,
            modifier = Modifier.fillMaxWidth()
        ) {
            Text(if (saving) "Saving..." else "Save")
        }
    }
}
