package ca.simplesecurity.pixelsleep.phone

import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import java.io.BufferedInputStream
import java.util.zip.ZipInputStream

/**
 * Receives the watch's replies and its recordings.
 *
 * Started by Google Play services when something arrives, so it has no
 * lifecycle of its own and writes what it learns into LinkState for the
 * activity to pick up.
 */
class TransferService : WearableListenerService() {

    companion object {
        private const val TAG = "PixelSleepPhone"
        private const val BUFFER = 32 * 1024
    }

    override fun onMessageReceived(event: MessageEvent) {
        val body = String(event.data, Charsets.UTF_8)
        when (event.path) {
            Protocol.PATH_LISTING -> {
                LinkState.listingJson = body
                LinkState.watchNodeId = event.sourceNodeId
            }
            Protocol.PATH_STATE -> {
                LinkState.stateJson = body
                LinkState.watchNodeId = event.sourceNodeId
            }
            else -> super.onMessageReceived(event)
        }
    }

    override fun onChannelOpened(channel: ChannelClient.Channel) {
        if (!channel.path.startsWith(Protocol.CHANNEL_FILE)) {
            super.onChannelOpened(channel)
            return
        }
        val sessionId = channel.path.removePrefix(Protocol.CHANNEL_FILE)
        val client = Wearable.getChannelClient(this)
        val store = SessionStore(this)

        LinkState.transferringSession = sessionId
        LinkState.transferredBytes = 0L
        LinkState.transferStartedMs = System.currentTimeMillis()
        LinkState.expectedBytes =
            LinkState.sessions().firstOrNull { it.id == sessionId }?.bytes ?: 0L

        try {
            val input = Tasks.await(client.getInputStream(channel))
            ZipInputStream(BufferedInputStream(input, BUFFER)).use { zip ->
                var entry = zip.nextEntry
                val buf = ByteArray(BUFFER)
                while (entry != null) {
                    val opened = store.open(sessionId, entry.name)
                    if (opened == null) {
                        Log.e(TAG, "could not open ${entry.name} for writing")
                        zip.closeEntry()
                        entry = zip.nextEntry
                        continue
                    }
                    val (uri, out) = opened
                    out.use { sink ->
                        while (true) {
                            val n = zip.read(buf)
                            if (n <= 0) break
                            sink.write(buf, 0, n)
                            LinkState.transferredBytes += n
                        }
                    }
                    store.finish(uri)
                    zip.closeEntry()
                    entry = zip.nextEntry
                }
            }
            val secs = (System.currentTimeMillis() - LinkState.transferStartedMs) / 1000.0
            LinkState.lastMessage = String.format(
                "Pulled %s, %.1f MB in %.0f s, into %s",
                sessionId, LinkState.transferredBytes / (1024.0 * 1024.0), secs,
                store.displayPath(sessionId),
            )
            Log.i(TAG, LinkState.lastMessage)
        } catch (e: Exception) {
            LinkState.lastMessage = "Transfer of $sessionId failed: ${e.message}"
            Log.e(TAG, "transfer failed", e)
        } finally {
            LinkState.transferringSession = ""
            runCatching { Tasks.await(client.close(channel)) }
        }
    }
}
