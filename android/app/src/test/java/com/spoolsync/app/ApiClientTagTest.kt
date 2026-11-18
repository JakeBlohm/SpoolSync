package com.spoolsync.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class ApiClientTagTest {
    private class FakeHttp(private val response: HttpResponse) : Http {
        var lastMethod: String? = null
        var lastUrl: String? = null
        var lastBody: String? = null

        override fun request(
            method: String,
            url: String,
            headers: Map<String, String>,
            body: String?
        ): HttpResponse {
            lastMethod = method
            lastUrl = url
            lastBody = body
            return response
        }
    }

    @Test
    fun tagKeyDecodesResponse() {
        val http = FakeHttp(
            HttpResponse(
                200,
                """{"uid":"60EA1221","key_a_hex":"A1B2C3D4E5F6"}"""
            )
        )
        val client = ApiClient("http://127.0.0.1:8000", "", http)

        val result = client.tagKey("60EA1221")

        assertEquals("60EA1221", result.uid)
        assertEquals("A1B2C3D4E5F6", result.keyAHex)
        assertEquals("GET", http.lastMethod)
        assertTrue(http.lastUrl!!.endsWith("/api/tags/key/60EA1221"))
    }

    @Test
    fun tagKeyThrowsOn400() {
        val http = FakeHttp(HttpResponse(400, """{"detail":"invalid uid"}"""))
        val client = ApiClient("http://127.0.0.1:8000", "", http)

        try {
            client.tagKey("zz")
            fail("expected ApiException")
        } catch (e: ApiException) {
            assertEquals(400, e.code)
        }
    }

    @Test
    fun inspectTagSendsBlocksAndDecodesResponse() {
        val http = FakeHttp(
            HttpResponse(
                200,
                """
                {
                  "results": [
                    {
                      "key": "D_KEY",
                      "plain": "0101240276A21010010FFFFFF014F00010000000000000000",
                      "valid": true,
                      "fields": {
                        "vendor": "0276",
                        "material": "101001",
                        "colour": "0FFFFFF",
                        "serial": "000100"
                      }
                    },
                    {
                      "key": "U_KEY",
                      "plain": null,
                      "valid": false,
                      "fields": null
                    }
                  ],
                  "payload_key_in_use": "D_KEY"
                }
                """.trimIndent()
            )
        )
        val client = ApiClient("http://127.0.0.1:8000", "", http)
        val blocks = mapOf(
            "4" to "00112233445566778899AABBCCDDEEFF",
            "5" to "00112233445566778899AABBCCDDEEFF",
            "6" to "00112233445566778899AABBCCDDEEFF"
        )

        val result = client.inspectTag("60EA1221", blocks)

        assertEquals("D_KEY", result.payloadKeyInUse)
        assertEquals(2, result.results.size)
        assertEquals("D_KEY", result.results[0].key)
        assertEquals("0276", result.results[0].fields?.get("vendor"))
        assertEquals("POST", http.lastMethod)
        assertTrue(http.lastUrl!!.endsWith("/api/tags/inspect"))

        val sent = ApiJson.decodeFromString<TagInspectRequest>(http.lastBody!!)
        assertEquals("60EA1221", sent.uid)
        assertEquals(3, sent.blocks.size)
        assertEquals(blocks["4"], sent.blocks["4"])
    }
}
