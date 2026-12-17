package ca.simplesecurity.pixelsleep.record

import android.content.Context
import android.hardware.SensorEvent
import android.os.Build
import android.os.SystemClock
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedWriter
import java.io.File
import java.io.FileOutputStream
import java.io.OutputStreamWriter
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone
import java.util.zip.GZIPOutputStream

/**
 * Writes one gzipped CSV per sensor plus a session manifest.
 *
 * Row format is: ts_ns,accuracy,n,v0 v1 v2 ...
 * ts_ns is SensorEvent.timestamp, nanoseconds on the elapsed-realtime clock.
 * The manifest carries the offset needed to map that onto wall time, so the
 * analysis side never has to guess the timebase.
 */
class SessionWriter(context: Context, label: String) {

    val dir: File
    val sessionId: String

    private val writers = HashMap<String, BufferedWriter>()
    private val counts = HashMap<String, Long>()
    private val sb = StringBuilder(256)
    private val startElapsedNs = SystemClock.elapsedRealtimeNanos()
    private val startWallMs = System.currentTimeMillis()
    private val meta = JSONObject()

    init {
        val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US)
            .apply { timeZone = TimeZone.getDefault() }
            .format(startWallMs)
        sessionId = if (label.isBlank()) stamp else "$stamp-$label"
        val root = File(context.getExternalFilesDir(null), "sessions")
        dir = File(root, sessionId)
        dir.mkdirs()

        meta.put("session_id", sessionId)
        meta.put("start_wall_ms", startWallMs)
        meta.put("start_elapsed_ns", startElapsedNs)
        // wall_ms = ts_ns / 1e6 + wall_minus_elapsed_ms
        meta.put("wall_minus_elapsed_ms", startWallMs - SystemClock.elapsedRealtime())
        meta.put("timezone", TimeZone.getDefault().id)
        meta.put("device_model", Build.MODEL)
        meta.put("device_product", Build.PRODUCT)
        meta.put("android_sdk", Build.VERSION.SDK_INT)
        meta.put("android_release", Build.VERSION.RELEASE)
        meta.put("app_version", "0.1.0")
    }

    @Synchronized
    fun openStream(name: String, header: String) {
        if (writers.containsKey(name)) return
        val f = File(dir, "$name.csv.gz")
        val w = BufferedWriter(
            OutputStreamWriter(GZIPOutputStream(FileOutputStream(f), 32 * 1024), Charsets.US_ASCII),
            64 * 1024
        )
        w.write("# $header\n")
        w.write("ts_ns,accuracy,n,values\n")
        writers[name] = w
        counts[name] = 0L
    }

    @Synchronized
    fun write(name: String, event: SensorEvent, channelCount: Int) {
        val w = writers[name] ?: return
        sb.setLength(0)
        sb.append(event.timestamp).append(',')
            .append(event.accuracy).append(',')
            .append(channelCount).append(',')
        for (i in 0 until channelCount) {
            if (i > 0) sb.append(' ')
            val v = event.values[i]
            // Raw PPG slots are large integral counts. Writing them without a
            // fractional part keeps the files substantially smaller.
            if (v == v.toLong().toFloat()) sb.append(v.toLong()) else sb.append(v)
        }
        sb.append('\n')
        w.write(sb.toString())
        counts[name] = (counts[name] ?: 0L) + 1L
    }

    @Synchronized
    fun count(name: String): Long = counts[name] ?: 0L

    @Synchronized
    fun totalBytes(): Long = dir.listFiles()?.sumOf { it.length() } ?: 0L

    @Synchronized
    fun putMeta(key: String, value: Any) {
        meta.put(key, value)
    }

    @Synchronized
    fun putSensorMeta(key: String, sensors: List<String>) {
        meta.put(key, JSONArray(sensors))
    }

    @Synchronized
    fun close(reason: String) {
        for ((_, w) in writers) {
            runCatching {
                w.flush()
                w.close()
            }
        }
        writers.clear()

        val endWallMs = System.currentTimeMillis()
        meta.put("end_wall_ms", endWallMs)
        meta.put("duration_s", (endWallMs - startWallMs) / 1000.0)
        meta.put("stop_reason", reason)
        val c = JSONObject()
        for ((k, v) in counts) c.put(k, v)
        meta.put("sample_counts", c)
        meta.put("bytes_on_disk", totalBytes())
        File(dir, "session.json").writeText(meta.toString(2))
    }
}
