package com.spoolsync.app

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.io.IOException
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
data class TagPayloadRequest(
    @SerialName("uid") val uid: String,
    // No default on purpose: kotlinx only encodes non-default values, and the server defaults to true.
    @SerialName("link") val link: Boolean
)

@Serializable
data class TagLinkRequest(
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

    fun spool(id: Int): Spool {
        val response = http.request("GET", "$trimmedBase/api/spools/$id", headers(), null)
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<Spool>(response.body)
    }

    fun presets(): List<Preset> {
        val response = http.request("GET", "$trimmedBase/api/presets", headers(), null)
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<List<Preset>>(response.body)
    }

    fun spoolByUid(uid: String): Spool? {
        val response = http.request("GET", "$trimmedBase/api/spools/by-uid/$uid", headers(), null)
        if (response.code == 404) return null
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<Spool>(response.body)
    }

    fun createSpool(spool: NewSpool): Spool {
        val body = ApiJson.encodeToString(NewSpool.serializer(), spool)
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
        // link=false: the server must not save the UID until the write is verified (see linkTag).
        val body = ApiJson.encodeToString(TagPayloadRequest(uid, link = false))
        val response = http.request(
            "POST",
            "$trimmedBase/api/spools/$spoolId/tag-payload",
            headers() + mapOf("Content-Type" to "application/json"),
            body
        )
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<TagPayload>(response.body)
    }

    fun linkTag(spoolId: Int, uid: String): Spool {
        val body = ApiJson.encodeToString(TagLinkRequest(uid))
        val response = http.request(
            "POST",
            "$trimmedBase/api/spools/$spoolId/tag-link",
            headers() + mapOf("Content-Type" to "application/json"),
            body
        )
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<Spool>(response.body)
    }

    fun tagKey(uid: String): TagKeyResponse {
        val response = http.request("GET", "$trimmedBase/api/tags/key/$uid", headers(), null)
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<TagKeyResponse>(response.body)
    }

    fun inspectTag(uid: String, blocks: Map<String, String>): TagInspectResponse {
        val body = ApiJson.encodeToString(TagInspectRequest.serializer(), TagInspectRequest(uid, blocks))
        val response = http.request(
            "POST",
            "$trimmedBase/api/tags/inspect",
            headers() + mapOf("Content-Type" to "application/json"),
            body
        )
        if (response.code >= 400) throw ApiException(response.code, response.body)
        return ApiJson.decodeFromString<TagInspectResponse>(response.body)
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
        val connection = try {
            URL(url).openConnection() as HttpURLConnection
        } catch (e: Exception) {
            throw IOException("Cannot open connection to $url", e)
        }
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
