package ca.simplesecurity.pixelsleep.phone

import org.json.JSONArray
import org.json.JSONObject

/**
 * What the phone currently believes about the watch.
 *
 * Written from Data Layer callbacks on binder threads, read by the activity on
 * the main thread, so every field is volatile and the activity polls rather
 * than subscribing. There is little enough state here that polling once a
 * second costs nothing and avoids a lifecycle-aware observer for no gain.
 */
object LinkState {

    @Volatile var watchNodeId: String? = null
    @Volatile var watchName: String = ""
    @Volatile var listingJson: String = "[]"
    @Volatile var stateJson: String = "{}"
    @Volatile var lastMessage: String = ""

    @Volatile var transferringSession: String = ""
    @Volatile var transferredBytes: Long = 0L
    @Volatile var expectedBytes: Long = 0L
    @Volatile var transferStartedMs: Long = 0L

    fun sessions(): List<Session> {
        val out = ArrayList<Session>()
        runCatching {
            val arr = JSONArray(listingJson)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                out.add(
                    Session(
                        id = o.optString("id"),
                        bytes = o.optLong("bytes"),
                        durationS = o.optDouble("duration_s", 0.0),
                        startWallMs = o.optLong("start_wall_ms", 0L),
                        ppgChannels = o.optInt("ppg_channels", 0),
                        stopReason = o.optString("stop_reason", ""),
                    )
                )
            }
        }
        return out.sortedByDescending { it.id }
    }

    fun recording(): Boolean =
        runCatching { JSONObject(stateJson).optBoolean("recording") }.getOrDefault(false)

    /** Non-empty when the watch would not honour a remote start or had an error. */
    fun watchError(): String = runCatching {
        val o = JSONObject(stateJson)
        listOf(o.optString("remote_start_error"), o.optString("last_error"))
            .firstOrNull { it.isNotBlank() }.orEmpty()
    }.getOrDefault("")

    fun stateSummary(): String = runCatching {
        val o = JSONObject(stateJson)
        if (!o.optBoolean("recording")) return@runCatching "Watch idle"
        val mins = (System.currentTimeMillis() - o.optLong("started_at_ms")) / 60000
        val mb = o.optLong("bytes_on_disk") / (1024.0 * 1024.0)
        String.format(
            "Recording %d min, %.0f MB, %d PPG slots, %.0f bpm",
            mins, mb, o.optInt("ppg_channels"), o.optDouble("last_heart_rate"),
        )
    }.getOrDefault("Watch state unknown")

    data class Session(
        val id: String,
        val bytes: Long,
        val durationS: Double,
        val startWallMs: Long,
        val ppgChannels: Int,
        val stopReason: String,
    ) {
        val megabytes: Double get() = bytes / (1024.0 * 1024.0)
        val hours: Double get() = durationS / 3600.0
    }
}
