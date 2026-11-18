package com.spoolsync.app

import org.junit.Assert.*
import org.junit.Test

private const val SPOOL_JSON = """{"id":100,"preset_id":3,"preset_name":"Sunlu PETG","brand":"Sunlu","material":"PETG","colour_hex":"#1a1a1a","colour_name":"Black","label":"Sunlu PETG Black","remaining_g":620.0,"initial_g":1000.0,"full_g":1000.0,"percent":62,"low":false,"low_threshold_g":100.0,"tag_uid":"60EA1221","serial":"000100","location":"","notes":"","archived":false,"opened_at":"2024-01-01T00:00:00","created_at":"2024-01-01T00:00:00","extra_unknown_field":"ignored"}"""

private class FakeHttp : Http {
    val calls = mutableListOf<Triple<String, String, String?>>()
    val requestHeaders = mutableListOf<Map<String, String>>()
    var response = HttpResponse(200, "")

    override fun request(method: String, url: String, headers: Map<String, String>, body: String?): HttpResponse {
        calls.add(Triple(method, url, body))
        requestHeaders.add(headers)
        return response
    }
}

class ApiClientTest {
    @Test
    fun spools_parses_json_with_unknown_keys() {
        val fakeHttp = FakeHttp()
        fakeHttp.response = HttpResponse(200, """[$SPOOL_JSON]""")
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val spools = client.spools()

        assertEquals(1, spools.size)
        val spool = spools[0]
        assertEquals(100, spool.id)
        assertEquals(3, spool.presetId)
        assertEquals("Sunlu PETG Black", spool.label)
        assertEquals(620.0, spool.remainingG, 0.0)
        assertEquals(1000.0, spool.fullG, 0.0)
        assertEquals(62, spool.percent)
        assertEquals("60EA1221", spool.tagUid)
        assertFalse(spool.low)
    }

    @Test
    fun authorization_header_sent_only_with_token() {
        val fakeHttp = FakeHttp()
        fakeHttp.response = HttpResponse(200, "[]")
        val client = ApiClient("http://localhost:8000/", "mytoken", fakeHttp)

        client.spools()

        assertEquals("http://localhost:8000/api/spools", fakeHttp.calls[0].second)
        assertEquals("Bearer mytoken", fakeHttp.requestHeaders[0]["Authorization"])

        val fakeHttp2 = FakeHttp()
        fakeHttp2.response = HttpResponse(200, "[]")
        val client2 = ApiClient("http://localhost:8000", "", fakeHttp2)

        client2.spools()

        assertNull(fakeHttp2.requestHeaders[0]["Authorization"])
    }

    @Test
    fun create_spool_posts_json_with_preset_id() {
        val fakeHttp = FakeHttp()
        fakeHttp.response = HttpResponse(201, SPOOL_JSON)
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val spool = client.createSpool(
            NewSpool(
                presetId = 3,
                colourHex = "#1a1a1a",
                colourName = "Black",
                remainingG = 620.0,
                location = "Shelf"
            )
        )

        assertEquals("POST", fakeHttp.calls[0].first)
        assertEquals("http://localhost:8000/api/spools", fakeHttp.calls[0].second)
        val body = fakeHttp.calls[0].third
        assertNotNull(body)
        assertTrue(body!!.contains("\"preset_id\":3"))
        assertTrue(body.contains("\"remaining_g\":620.0"))
        assertTrue(body.contains("\"colour_hex\":\"#1a1a1a\""))
        assertEquals(100, spool.id)
    }

    @Test
    fun tag_payload_posts_uid_and_parses_block_7() {
        val fakeHttp = FakeHttp()
        val trailer = "0123456789abcdef0123456789abcdef"
        fakeHttp.response = HttpResponse(
            200,
            """{"spool_id":100,"plain":"payload","blocks":{"4":"aaaa","5":"bbbb","6":"cccc","7":"$trailer"},"key_a_hex":"derived","key_b_hex":"derived","trailer_hex":"$trailer"}"""
        )
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val payload = client.tagPayload(100, "60EA1221")

        assertEquals("POST", fakeHttp.calls[0].first)
        assertEquals("http://localhost:8000/api/spools/100/tag-payload", fakeHttp.calls[0].second)
        assertEquals("""{"uid":"60EA1221","link":false}""", fakeHttp.calls[0].third)
        assertEquals(100, payload.spoolId)
        assertEquals(trailer, payload.blocks["7"])
        assertEquals(trailer, payload.trailerHex)
    }

    @Test
    fun spool_by_uid_404_returns_null() {
        val fakeHttp = FakeHttp()
        fakeHttp.response = HttpResponse(404, "spool not found")
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val spool = client.spoolByUid("60EA1221")

        assertNull(spool)
        assertEquals("http://localhost:8000/api/spools/by-uid/60EA1221", fakeHttp.calls[0].second)
    }

    @Test
    fun spools_500_throws_api_exception() {
        val fakeHttp = FakeHttp()
        fakeHttp.response = HttpResponse(500, "boom")
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        try {
            client.spools()
            fail("expected ApiException")
        } catch (e: ApiException) {
            assertEquals(500, e.code)
            assertEquals("boom", e.body)
        }
    }

    @Test
    fun parse_connect_link_valid() {
        assertEquals(
            Pair("http://192.168.1.5:8000", "abc"),
            parseConnectLink("spoolsync://connect?url=http%3A%2F%2F192.168.1.5%3A8000&token=abc")
        )
    }

    @Test
    fun parse_connect_link_non_spoolsync_returns_null() {
        assertNull(parseConnectLink("https://example.com/connect?url=http%3A%2F%2F192.168.1.5%3A8000&token=abc"))
    }

    @Test
    fun link_tag_posts_uid_and_parses_spool() {
        val fakeHttp = FakeHttp()
        fakeHttp.response = HttpResponse(200, SPOOL_JSON)
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val spool = client.linkTag(100, "60EA1221")

        assertEquals("POST", fakeHttp.calls[0].first)
        assertEquals("http://localhost:8000/api/spools/100/tag-link", fakeHttp.calls[0].second)
        assertEquals("""{"uid":"60EA1221"}""", fakeHttp.calls[0].third)
        assertEquals("60EA1221", spool.tagUid)
    }
}
