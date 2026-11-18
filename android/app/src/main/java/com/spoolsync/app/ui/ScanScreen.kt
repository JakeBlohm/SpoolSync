package com.spoolsync.app.ui

import android.content.Context
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.tech.MifareClassic
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import com.spoolsync.app.ApiClient
import com.spoolsync.app.MifareClassicIo
import com.spoolsync.app.TagPayload
import com.spoolsync.app.Prefs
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

    LaunchedEffect(tag) {
        val currentTag = tag ?: return@LaunchedEffect

        withContext(Dispatchers.IO) {
            val uid = currentTag.id.toHex()
            val prefs = Prefs.get(context)
            val baseUrl = prefs.getString("url", "") ?: ""
            val token = prefs.getString("token", "") ?: ""
            val client = ApiClient(baseUrl, token, UrlConnectionHttp())

            try {
                if (writeId == null) {
                    val spool = client.spoolByUid(uid)
                    if (spool != null) {
                        withContext(Dispatchers.Main) {
                            onNavigate("detail/${spool.id}")
                        }
                    } else {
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

    Column {
        Text("Hold a tag to the back of the phone")
        if (status.isNotEmpty()) {
            Text(status)
        }
    }
}
