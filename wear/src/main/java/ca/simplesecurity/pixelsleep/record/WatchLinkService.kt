package ca.simplesecurity.pixelsleep.record

import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedOutputStream
import java.io.File
import java.util.concurrent.Executors
import java.util.zip.Deflater
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * Answers the phone over the Data Layer.
 *
 * Small answers go back as messages. Recordings go over a channel, because a
 * night is tens of megabytes and messages are capped near 100 KB.
 */
class WatchLinkService : WearableListenerService() {

    companion object {
        private const val TAG = "PixelSleepLink"
        private const val BUFFER = 32 * 1024
    }

    private val transfers = Executors.newSingleThreadExecutor()

    @Volatile
    private var remoteStartError: String = ""

    private fun sessionsDir(): File =
        File(getExternalFilesDir(null), "sessions")

    override fun onMessageReceived(event: MessageEvent) {
        when (event.path) {
            Protocol.PATH_LIST -> reply(event.sourceNodeId, Protocol.PATH_LISTING, listing())
            Protocol.PATH_STATUS -> reply(event.sourceNodeId, Protocol.PATH_STATE, state())
            Protocol.PATH_START -> {
                // Android 12 and later refuse a foreground service started
                // from the background, and a message from the phone arrives in
                // the background. There is no exemption that fits here, so the
                // remote start works on some builds and not others. Report the
                // refusal rather than leaving the phone showing Start forever.
                remoteStartError = try {
                    RecorderService.start(this, "", true)
                    ""
                } catch (e: Exception) {
                    Log.w(TAG, "remote start refused", e)
                    "The watch refused a remote start. Press Start on the watch."
                }
                reply(event.sourceNodeId, Protocol.PATH_STATE, state())
            }
            Protocol.PATH_STOP -> {
                RecorderService.stop(this)
                reply(event.sourceNodeId, Protocol.PATH_STATE, state())
            }
            Protocol.PATH_DELETE -> {
                val id = String(event.data, Charsets.UTF_8)
                File(sessionsDir(), id).deleteRecursively()
                reply(event.sourceNodeId, Protocol.PATH_LISTING, listing())
            }
            Protocol.PATH_SEND -> {
                val id = String(event.data, Charsets.UTF_8)
                transfers.execute { sendSession(event.sourceNodeId, id) }
            }
            else -> super.onMessageReceived(event)
        }
    }

    private fun reply(nodeId: String, path: String, payload: String) {
        Wearable.getMessageClient(this)
            .sendMessage(nodeId, path, payload.toByteArray(Charsets.UTF_8))
            .addOnFailureListener { Log.w(TAG, "reply $path failed", it) }
    }

    private fun listing(): String {
        val arr = JSONArray()
        sessionsDir().listFiles()?.sortedBy { it.name }?.forEach { dir ->
            if (!dir.isDirectory) return@forEach
            val files = dir.listFiles().orEmpty()
            val o = JSONObject()
            o.put("id", dir.name)
            o.put("bytes", files.sumOf { it.length() })
            o.put("modified", dir.lastModified())
            // The manifest is small, so the phone gets the useful parts of it
            // in the listing and does not have to pull a night to see them.
            val meta = File(dir, "session.json")
            if (meta.exists()) {
                runCatching {
                    val m = JSONObject(meta.readText())
                    o.put("duration_s", m.optDouble("duration_s", 0.0))
                    o.put("start_wall_ms", m.optLong("start_wall_ms", 0L))
                    o.put("ppg_channels", m.optInt("ppg_channels", 0))
                    o.put("stop_reason", m.optString("stop_reason", ""))
                }
            }
            o.put("files", JSONArray(files.map { it.name }))
            arr.put(o)
        }
        return arr.toString()
    }

    private fun state(): String = JSONObject().apply {
        put("recording", RecorderService.running)
        put("session_id", RecorderService.sessionId)
        put("started_at_ms", RecorderService.startedAtMs)
        put("ppg_samples", RecorderService.ppgSamples)
        put("ppg_channels", RecorderService.ppgChannels)
        put("last_heart_rate", RecorderService.lastHeartRate.toDouble())
        put("bytes_on_disk", RecorderService.bytesOnDisk)
        put("last_error", RecorderService.lastError)
        put("remote_start_error", remoteStartError)
    }.toString()

    /**
     * Streams one session to the phone as a zip over a channel.
     *
     * The files inside are already gzipped, so the zip is stored rather than
     * deflated. Recompressing would cost the watch battery and save nothing.
     */
    private fun sendSession(nodeId: String, id: String) {
        val dir = File(sessionsDir(), id)
        if (!dir.isDirectory) {
            Log.w(TAG, "no session $id")
            return
        }
        if (RecorderService.running && RecorderService.sessionId == id) {
            Log.w(TAG, "refusing to send $id while it is still being written")
            return
        }

        val channelClient = Wearable.getChannelClient(this)
        var channel: com.google.android.gms.wearable.ChannelClient.Channel? = null
        try {
            channel = Tasks.await(channelClient.openChannel(nodeId, Protocol.CHANNEL_FILE + id))
            val raw = Tasks.await(channelClient.getOutputStream(channel))
            ZipOutputStream(BufferedOutputStream(raw, BUFFER)).use { zip ->
                zip.setLevel(Deflater.NO_COMPRESSION)
                dir.listFiles().orEmpty().sortedBy { it.name }.forEach { f ->
                    if (!f.isFile) return@forEach
                    zip.putNextEntry(ZipEntry(f.name))
                    f.inputStream().use { it.copyTo(zip, BUFFER) }
                    zip.closeEntry()
                }
            }
            Log.i(TAG, "sent $id")
        } catch (e: Exception) {
            Log.e(TAG, "send $id failed", e)
            channel?.let { runCatching { Tasks.await(channelClient.close(it)) } }
        }
    }

    override fun onDestroy() {
        transfers.shutdown()
        super.onDestroy()
    }
}
