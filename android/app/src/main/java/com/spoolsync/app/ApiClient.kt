package com.spoolsync.app

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLDecoder
import java.nio.charset.StandardCharsets

data class HttpResponse(val code: Int, val body: String)

interface Http {
    fun request(method: String, url: String, headers: Map<String, String>, body: String?): HttpResponse
}

class ApiException(val code: Int, val body: String) : Exception("HTTP $code: $body")

typealias TagPayloadResponse = TagPayload

@Serializable
data class CreateSpoolRequest(
    @SerialName("preset_id") val presetId: Int,
    @SerialName("colour_hex") val colourHex: String? = null,
    @SerialName("colour_name") val colourName: String? = null,
    @SerialName("remaining_g") val remainingG: Double? = null,
    @SerialName("location") val location: String? = null,
    @SerialName("notes") val notes: String? = null,
    @SerialName("low_threshold_g") val lowThresholdG: Double? = null,
    @SerialName("tag_uid") val tagUid: String? = null
)

@Serializable
data class TagPayloadRequest(
    @SerialName("uid") val uid: String
)

class ApiClient(
    private val baseUrl: String,
    private val token: String,
    private val http: Http
) {
    private val trimmedBase = baseUrl.trimEnd('/')

    private fun headers(): Map<String, String> =
        if (token.isNotEmpty()) mapOf("Authorization" to "Bearer $token") else emptyMap()

    fun spools(): List<Spool> {
        val response = http.request("GET", "$trimmedBase/api/spools", headers(), null)
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<List<Spool>>(response.body)
    }

    fun spoolByUid(uid: String): Spool? {
        val response = http.request("GET", "$trimmedBase/api/spools/by-uid/$uid", headers(), null)
        if (response.code == 404) return null
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<Spool>(response.body)
    }

    fun createSpool(
        presetId: Int,
        colourHex: String? = null,
        colourName: String? = null,
        remainingG: Double? = null,
        location: String? = null,
        notes: String? = null,
        lowThresholdG: Double? = null,
        tagUid: String? = null
    ): Spool {
        val body = ApiJson.encodeToString(
            CreateSpoolRequest(
                presetId = presetId,
                colourHex = colourHex,
                colourName = colourName,
                remainingG = remainingG,
                location = location,
                notes = notes,
                lowThresholdG = lowThresholdG,
                tagUid = tagUid
            )
        )
        val response = http.request(
            "POST",
            "$trimmedBase/api/spools",
            headers() + mapOf("Content-Type" to "application/json"),
            body
        )
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<Spool>(response.body)
    }

    fun tagPayload(spoolId: Int, uid: String): TagPayloadResponse {
        val body = ApiJson.encodeToString(TagPayloadRequest(uid))
        val response = http.request(
            "POST",
            "$trimmedBase/api/spools/$spoolId/tag-payload",
            headers() + mapOf("Content-Type" to "application/json"),
            body
        )
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<TagPayload>(response.body)
    }
}

fun parseConnectLink(link: String): Pair<String, String>? {
    val uri = try {
        URI(link)
    } catch (e: Exception) {
        return null
    }
    if (uri.scheme?.lowercase() != "spoolsync" || uri.host != "connect") return null
    val query = uri.query ?: return null
    val params = query.split('&').associate { pair ->
        val separator = pair.indexOf('=')
        if (separator < 0) {
            pair to ""
        } else {
            pair.substring(0, separator) to pair.substring(separator + 1)
        }
    }
    val url = params["url"]?.let { URLDecoder.decode(it, StandardCharsets.UTF_8) } ?: return null
    val token = params["token"]?.let { URLDecoder.decode(it, StandardCharsets.UTF_8) } ?: return null
    return Pair(url, token)
}

class UrlConnectionHttp : Http {
    override fun request(method: String, url: String, headers: Map<String, String>, body: String?): HttpResponse {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = 5000
            connection.readTimeout = 5000
            connection.doInput = true
            for ((name, value) in headers) {
                connection.setRequestProperty(name, value)
            }
            if (body != null) {
                connection.doOutput = true
                connection.outputStream.use { output ->
                    OutputStreamWriter(output, StandardCharsets.UTF_8).use { writer ->
                        writer.write(body)
                    }
                }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.use { input ->
                InputStreamReader(input, StandardCharsets.UTF_8).use { reader ->
                    reader.readText()
                }
            }.orEmpty()
            return HttpResponse(code, text)
        } finally {
            connection.disconnect()
        }
    }
}
