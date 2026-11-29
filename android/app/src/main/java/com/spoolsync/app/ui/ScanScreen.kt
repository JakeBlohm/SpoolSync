package com.spoolsync.app.ui

import android.content.Context
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.tech.MifareClassic
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import com.spoolsync.app.ApiClient
import com.spoolsync.app.ApiException
import com.spoolsync.app.MifareClassicIo
import com.spoolsync.app.TagPayload
import com.spoolsync.app.Prefs
import com.spoolsync.app.TagLookup
import com.spoolsync.app.TagReader
import com.spoolsync.app.TagWriter
import com.spoolsync.app.UrlConnectionHttp
import com.spoolsync.app.WriteResult
import com.spoolsync.app.hexToBytes
import com.spoolsync.app.toHex
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext

@Composable
fun ScanScreen(
    context: Context,
    tags: StateFlow<Tag?>,
    writeId: Int?,
    onNavigate: (String) -> Unit
) {
    if (NfcAdapter.getDefaultAdapter(context) == null) {
        Text("This phone has no NFC")
        return
    }

    val tag by tags.collectAsState()
    val statusFlow = remember { MutableStateFlow("") }
    val status by statusFlow.collectAsState()
    val unknownUidFlow = remember { MutableStateFlow<String?>(null) }
    val unknownUid by unknownUidFlow.collectAsState()
    val inspectUidFlow = remember { MutableStateFlow<String?>(null) }
    val inspectUid by inspectUidFlow.collectAsState()
    val inspectResultsFlow = remember { MutableStateFlow<List<String>?>(null) }
    val inspectResults by inspectResultsFlow.collectAsState()

    // The activity keeps the last tag it saw. Ignore that one: only a tag held while this screen is open
    // counts, so going Back from the spool doesn't re-open it and write mode never writes a stale tag.
    val tagOnEntry = remember { tags.value }

    LaunchedEffect(tag) {
        val currentTag = tag ?: return@LaunchedEffect
        if (currentTag === tagOnEntry) return@LaunchedEffect

        withContext(Dispatchers.IO) {
            val uid = currentTag.id.toHex()
            val prefs = Prefs.get(context)
            val baseUrl = prefs.getString("url", "") ?: ""
            val token = prefs.getString("token", "") ?: ""
            val client = ApiClient(baseUrl, token, UrlConnectionHttp())

            try {
                if (writeId == null) {
                    val spoolId = client.spoolByUid(uid)?.id ?: spoolIdWrittenOnTag(client, currentTag, uid)
                    if (spoolId != null) {
                        withContext(Dispatchers.Main) {
                            onNavigate(Routes.spool(spoolId))
                        }
                    } else {
                        unknownUidFlow.value = uid
                        statusFlow.value = "Unknown tag $uid"
                    }
                } else {
                    val mc = MifareClassic.get(currentTag)

                    if (mc == null) {
                        // null = not MIFARE Classic, or this phone's NFC chip can't do MIFARE Classic
                        statusFlow.value = "Not a MIFARE Classic tag (or this phone can't write MIFARE Classic)"
                    } else {
                        try {
                            // Fetch without linking: the UID is saved on the spool only after a verified write.
                            val payload: TagPayload = client.tagPayload(writeId, uid)
                            mc.connect()
                            val result = TagWriter(MifareClassicIo(mc))
                                .write(payload, hexToBytes(uid))

                            statusFlow.value = when (result) {
                                WriteResult.Ok -> {
                                    client.linkTag(writeId, uid)
                                    "Tag written"
                                }
                                is WriteResult.Failed -> "Failed at ${result.step}: ${result.message}"
                            }
                        } catch (e: CancellationException) {
                            throw e
                        } catch (e: Exception) {
                            statusFlow.value = "Failed at ${e.message}"
                        } finally {
                            try {
                                mc.close()
                            } catch (_: Exception) {
                            }
                        }
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                statusFlow.value = "Failed at ${e.message}"
            }
        }
    }

    LaunchedEffect(inspectUid) {
        val uid = inspectUid ?: return@LaunchedEffect
        val currentTag = tag ?: return@LaunchedEffect

        withContext(Dispatchers.IO) {
            val prefs = Prefs.get(context)
            val baseUrl = prefs.getString("url", "") ?: ""
            val token = prefs.getString("token", "") ?: ""
            val client = ApiClient(baseUrl, token, UrlConnectionHttp())

            try {
                statusFlow.value = "Inspecting tag..."
                val keyHex = client.tagKey(uid).keyAHex
                val key = hexToBytes(keyHex)
                val mc = MifareClassic.get(currentTag)

                if (mc == null) {
                    statusFlow.value = "Not a MIFARE Classic tag (or this phone can't write MIFARE Classic)"
                } else {
                    try {
                        mc.connect()
                        val blocks = TagReader(MifareClassicIo(mc))
                            .read(key)
                            .mapValues { it.value.toHex() }
                        val response = client.inspectTag(uid, blocks)

                        inspectResultsFlow.value = response.results.map { result ->
                            val fields = result.fields ?: emptyMap()
                            val validity = if (result.valid) "valid" else "invalid"
                            "${result.key}: $validity vendor=${fields["vendor"] ?: "?"} " +
                                "material=${fields["material"] ?: "?"} " +
                                "colour=${fields["colour"] ?: "?"} " +
                                "serial=${fields["serial"] ?: "?"}"
                        }
                        statusFlow.value =
                            if (response.payloadKeyInUse != null) {
                                "Payload key in use: ${response.payloadKeyInUse}"
                            } else {
                                "Inspected tag"
                            }
                    } finally {
                        try {
                            mc.close()
                        } catch (_: Exception) {
                        }
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                statusFlow.value = "Failed at ${e.message}"
            }
        }
    }

    Column {
        Text("Hold a tag to the back of the phone")
        if (status.isNotEmpty()) {
            Text(status)
        }
        if (writeId == null && unknownUid != null) {
            Button(onClick = { inspectUidFlow.value = unknownUid }) {
                Text("Inspect tag")
            }
        }
        inspectResults?.forEach { line ->
            Text(line)
        }
    }
}

/**
 * For a tag the server hasn't linked (e.g. the first of two tags written for one spool): read the spool id
 * SpoolSync wrote on it. Returns null for anything unreadable, foreign, or not matching the spool's colour.
 */
private fun spoolIdWrittenOnTag(client: ApiClient, tag: Tag, uid: String): Int? {
    val mc = MifareClassic.get(tag) ?: return null
    return try {
        val key = hexToBytes(client.tagKey(uid).keyAHex)
        mc.connect()
        val blocks = TagReader(MifareClassicIo(mc)).read(key).mapValues { it.value.toHex() }
        val claim = TagLookup.claimedSpool(client.inspectTag(uid, blocks)) ?: return null
        val spool = try {
            client.spool(claim.spoolId)
        } catch (e: ApiException) {
            return null
        }
        if (TagLookup.matches(claim, spool)) spool.id else null
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        null
    } finally {
        try {
            mc.close()
        } catch (_: Exception) {
        }
    }
}
