package com.spoolsync.app

import kotlinx.serialization.*
import kotlinx.serialization.json.Json

val ApiJson = Json { ignoreUnknownKeys = true }

@Serializable
data class Place(
    @SerialName("kind") val kind: String = "",
    @SerialName("label") val label: String = ""
)

@Serializable
data class Spool(
    @SerialName("id") val id: Int,
    @SerialName("preset_id") val presetId: Int,
    @SerialName("preset_name") val presetName: String,
    @SerialName("brand") val brand: String,
    @SerialName("material") val material: String,
    @SerialName("colour_hex") val colourHex: String,
    @SerialName("colour_name") val colourName: String,
    @SerialName("label") val label: String,
    @SerialName("remaining_g") val remainingG: Double,
    @SerialName("initial_g") val initialG: Double,
    @SerialName("full_g") val fullG: Double,
    @SerialName("percent") val percent: Int,
    @SerialName("low") val low: Boolean,
    @SerialName("low_threshold_g") val lowThresholdG: Double,
    @SerialName("tag_uid") val tagUid: String?,
    @SerialName("serial") val serial: String,
    @SerialName("location") val location: String,
    @SerialName("notes") val notes: String,
    @SerialName("archived") val archived: Boolean,
    @SerialName("opened_at") val openedAt: String?,
    @SerialName("created_at") val createdAt: String?,
    @SerialName("place") val place: Place? = null,
    @SerialName("moisture_status") val moisture_status: String? = null
)

@Serializable
data class Preset(
    @SerialName("id") val id: Int,
    @SerialName("name") val name: String,
    @SerialName("brand") val brand: String,
    @SerialName("material") val material: String,
    @SerialName("colour_hex") val colourHex: String,
    @SerialName("colour_name") val colourName: String = "",
    @SerialName("net_weight_g") val netWeightG: Double,
    @SerialName("spool_weight_g") val spoolWeightG: Double,
    @SerialName("diameter_mm") val diameterMm: Double,
    @SerialName("cfs_material_code") val cfsMaterialCode: String?,
    @SerialName("cfs_vendor_code") val cfsVendorCode: String?,
    @SerialName("cfs_verified") val cfsVerified: Boolean
)

@Serializable
data class TagPayload(
    @SerialName("spool_id") val spoolId: Int,
    @SerialName("plain") val plain: String,
    @SerialName("blocks") val blocks: Map<String, String>,
    @SerialName("key_a_hex") val keyAHex: String?,
    @SerialName("key_b_hex") val keyBHex: String?,
    @SerialName("trailer_hex") val trailerHex: String?
)

@Serializable
data class NewSpool(
    @SerialName("preset_id") val presetId: Int,
    @SerialName("colour_hex") val colourHex: String,
    @SerialName("colour_name") val colourName: String,
    @SerialName("remaining_g") val remainingG: Double,
    @SerialName("location") val location: String
)

@Serializable
data class TagKeyResponse(
    @SerialName("uid") val uid: String,
    @SerialName("key_a_hex") val keyAHex: String
)

@Serializable
data class TagInspectRequest(
    @SerialName("uid") val uid: String,
    @SerialName("blocks") val blocks: Map<String, String>
)

@Serializable
data class TagInspectResult(
    @SerialName("key") val key: String,
    @SerialName("plain") val plain: String?,
    @SerialName("valid") val valid: Boolean,
    @SerialName("fields") val fields: Map<String, String>?
)

@Serializable
data class TagInspectResponse(
    @SerialName("results") val results: List<TagInspectResult>,
    @SerialName("payload_key_in_use") val payloadKeyInUse: String?
)
