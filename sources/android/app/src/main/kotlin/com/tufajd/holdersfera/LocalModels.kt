package com.tufajd.holdersfera

import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** Сохранённый вид списка аккаунтов. */
@Serializable
data class SavedView(
    val name: String,
    val folder: String = "",
    val q: String = "",
    val status: String = "",
    val sort: String = "status",
)

/** Локальный порядок профилей устройств (id в порядке Drag-and-drop). */
@Serializable
data class ProfileOrder(val ids: List<Int> = emptyList())

internal val localJson = Json {
    ignoreUnknownKeys = true
    encodeDefaults = true
}

internal fun encodeSavedViews(views: List<SavedView>): String =
    localJson.encodeToString(ListSerializer(SavedView.serializer()), views)

/** Читает и новый список, и старую карту `{"имя": {...}}` без потери сохранённых видов. */
internal fun decodeSavedViews(raw: String?): List<SavedView> {
    if (raw.isNullOrBlank()) return emptyList()
    return runCatching {
        when (val root = localJson.parseToJsonElement(raw)) {
            is JsonArray -> localJson.decodeFromJsonElement(ListSerializer(SavedView.serializer()), root)
            is JsonObject -> root.mapNotNull { (name, value) ->
                val obj = value as? JsonObject ?: return@mapNotNull null
                SavedView(
                    name = name,
                    folder = obj.text("folder"),
                    q = obj.text("q"),
                    status = obj.text("status"),
                    sort = obj.text("sort").ifBlank { "status" },
                )
            }
            else -> emptyList()
        }
    }.getOrDefault(emptyList())
}

private fun JsonObject.text(key: String): String {
    val element = this[key] as? JsonPrimitive ?: return ""
    return element.contentOrNull ?: ""
}

internal fun encodeProfileOrder(ids: List<Int>): String =
    localJson.encodeToString(ProfileOrder.serializer(), ProfileOrder(ids))

internal fun decodeProfileOrder(raw: String?): List<Int> {
    if (raw.isNullOrBlank()) return emptyList()
    return runCatching { localJson.decodeFromString(ProfileOrder.serializer(), raw).ids }
        .getOrDefault(emptyList())
}
