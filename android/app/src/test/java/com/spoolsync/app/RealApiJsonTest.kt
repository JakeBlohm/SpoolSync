package com.spoolsync.app

import kotlinx.serialization.decodeFromString
import org.junit.Assert.*
import org.junit.Test

class RealApiJsonTest {
    private fun real(name: String): String =
        javaClass.classLoader!!.getResource("real_api/$name.json")!!.readText()

    private class FakeHttp(private val responseBody: String) : Http {
        val calls = mutableListOf<Triple<String, String, String?>>()

        override fun request(method: String, url: String, headers: Map<String, String>, body: String?): HttpResponse {
            calls.add(Triple(method, url, body))
            return HttpResponse(200, responseBody)
        }
    }

    @Test
    fun spools_decode() {
        val list = ApiJson.decodeFromString<List<Spool>>(real("spools"))
        assertTrue(list.isNotEmpty())
        list.forEach { spool ->
            spool.place?.let { place ->
                assertTrue(place.label.isNotEmpty())
            }
        }
    }

    @Test
    fun spool_decode() {
        val s = ApiJson.decodeFromString<Spool>(real("spool"))
        assertNotNull(s.id)
        s.place?.let { place ->
            assertTrue(place.label.isNotEmpty())
        }
    }

    @Test
    fun presets_decode() {
        val list = ApiJson.decodeFromString<List<Preset>>(real("presets"))
        assertTrue(list.isNotEmpty())
        list.forEach { assertTrue(it.cfsVerified is Boolean) }
    }

    @Test
    fun tag_payload_decode() {
        val tp = ApiJson.decodeFromString<TagPayload>(real("tag_payload"))
        assertTrue(tp.blocks.containsKey("4"))
        assertTrue(tp.blocks.containsKey("5"))
        assertTrue(tp.blocks.containsKey("6"))
        assertTrue(tp.blocks.containsKey("7"))
    }

    @Test
    fun spool_method() {
        val fakeHttp = FakeHttp(real("spool"))
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val spool = client.spool(1)

        assertNotNull(spool)
    }

    @Test
    fun presets_method() {
        val fakeHttp = FakeHttp(real("presets"))
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val presets = client.presets()

        assertTrue(presets.isNotEmpty())
    }

    @Test
    fun createSpool_method() {
        val fakeHttp = FakeHttp(real("spool"))
        val client = ApiClient("http://localhost:8000", "", fakeHttp)

        val spool = client.createSpool(
            NewSpool(
                presetId = 1,
                colourHex = "#FF0000",
                colourName = "Red",
                remainingG = 100.0,
                location = "test"
            )
        )

        assertNotNull(spool)
    }
}
