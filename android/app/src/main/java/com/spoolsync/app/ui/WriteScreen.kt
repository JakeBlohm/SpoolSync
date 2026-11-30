package com.spoolsync.app.ui

import android.content.Context
import android.nfc.NfcAdapter
import android.nfc.Tag
import android.nfc.tech.MifareClassic
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.spoolsync.app.ApiClient
import com.spoolsync.app.MifareClassicIo
import com.spoolsync.app.Prefs
import com.spoolsync.app.Spool
import com.spoolsync.app.TagSetupProgress
import com.spoolsync.app.TagWriter
import com.spoolsync.app.UrlConnectionHttp
import com.spoolsync.app.WriteResult
import com.spoolsync.app.hexToBytes
import com.spoolsync.app.toHex
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext

/**
 * Writes the spool's data onto two tags in a row (one per flange: the CFS has one reader between slots A/B and
 * one between C/D, so which flange faces a reader depends on the slot). The second tag can be skipped.
 */
@Composable
fun WriteScreen(context: Context, tags: StateFlow<Tag?>, spoolId: Int, onDone: () -> Unit) {
    if (NfcAdapter.getDefaultAdapter(context) == null) {
        Text("This phone has no NFC")
        return
    }

    val client = remember { ApiClient(Prefs.url(context), Prefs.token(context), UrlConnectionHttp()) }
    val progress = remember { TagSetupProgress(target = 2) }
    var writtenCount by remember { mutableStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }
    var spool by remember { mutableStateOf<Spool?>(null) }

    LaunchedEffect(spoolId) {
        spool = try {
            withContext(Dispatchers.IO) { client.spool(spoolId) }
        } catch (e: Exception) {
            null
        }
    }

    val tag by tags.collectAsState()
    // Only a tag held while this screen is open counts; never write the activity's leftover tag.
    val tagOnEntry = remember { tags.value }

    LaunchedEffect(tag) {
        val currentTag = tag ?: return@LaunchedEffect
        if (currentTag === tagOnEntry || progress.done) return@LaunchedEffect
        val uid = currentTag.id.toHex()
        if (progress.alreadyWritten(uid)) {
            status = "That's the tag you just wrote. Hold the other tag."
            return@LaunchedEffect
        }

        busy = true
        status = "Writing tag ${writtenCount + 1}..."
        val result = withContext(Dispatchers.IO) { writeTag(client, currentTag, spoolId, uid) }
        busy = false
        if (result == null) {
            progress.record(uid)
            writtenCount = progress.written.size
            status = if (progress.done) "Both tags written" else "Tag 1 written. Now hold the second tag."
        } else {
            status = "$result. Hold the tag still and try again."
        }
    }

    Column(modifier = Modifier.padding(16.dp)) {
        Text(spool?.let { "Write tags for ${it.label}" } ?: "Write tags for spool #$spoolId")
        Spacer(modifier = Modifier.size(8.dp))
        Text(
            when {
                progress.done -> "Done. Put one tag on each side of the spool."
                writtenCount == 1 -> "Tag 2 of 2: hold the second tag to the back of the phone"
                else -> "Tag 1 of 2: hold a tag to the back of the phone"
            }
        )
        if (status.isNotEmpty()) {
            Spacer(modifier = Modifier.size(8.dp))
            Text(status)
        }
        Spacer(modifier = Modifier.size(16.dp))
        if (progress.done) {
            Button(onClick = onDone, modifier = Modifier.fillMaxWidth()) { Text("Done") }
        } else if (writtenCount == 1) {
            OutlinedButton(onClick = onDone, enabled = !busy, modifier = Modifier.fillMaxWidth()) {
                Text("Skip, one tag is enough")
            }
        }
    }
}

/** Writes and verifies one tag, then links its UID. Returns null on success, else what went wrong. */
private fun writeTag(client: ApiClient, tag: Tag, spoolId: Int, uid: String): String? {
    // null = not MIFARE Classic, or this phone's NFC chip can't do MIFARE Classic
    val mc = MifareClassic.get(tag) ?: return "Not a MIFARE Classic tag (or this phone can't write MIFARE Classic)"
    return try {
        // Fetch without linking: the UID is saved on the spool only after a verified write.
        val payload = client.tagPayload(spoolId, uid)
        mc.connect()
        when (val result = TagWriter(MifareClassicIo(mc)).write(payload, hexToBytes(uid))) {
            WriteResult.Ok -> {
                client.linkTag(spoolId, uid)
                null
            }
            is WriteResult.Failed -> "Failed at ${result.step}: ${result.message}"
        }
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        "Failed at ${e.message}"
    } finally {
        try {
            mc.close()
        } catch (_: Exception) {
        }
    }
}
