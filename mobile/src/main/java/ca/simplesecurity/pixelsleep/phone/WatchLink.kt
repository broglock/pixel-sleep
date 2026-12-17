package ca.simplesecurity.pixelsleep.phone

import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.CapabilityClient
import com.google.android.gms.wearable.Wearable

/**
 * Finds the watch and sends it requests.
 *
 * The watch is located by the capability it declares rather than by taking the
 * first connected node, because a phone can be paired with more than one
 * wearable and only the one running this app can answer.
 */
class WatchLink(private val context: Context) {

    companion object {
        private const val TAG = "PixelSleepPhone"
    }

    fun refreshNode(onResult: (String?) -> Unit) {
        Wearable.getCapabilityClient(context)
            .getCapability(Protocol.CAPABILITY_WATCH, CapabilityClient.FILTER_REACHABLE)
            .addOnSuccessListener { info ->
                val node = info.nodes.firstOrNull { it.isNearby } ?: info.nodes.firstOrNull()
                LinkState.watchNodeId = node?.id
                LinkState.watchName = node?.displayName.orEmpty()
                onResult(node?.id)
            }
            .addOnFailureListener {
                Log.w(TAG, "capability lookup failed", it)
                LinkState.watchNodeId = null
                onResult(null)
            }
    }

    private fun send(path: String, payload: String = "") {
        val node = LinkState.watchNodeId
        if (node == null) {
            LinkState.lastMessage = "No watch reachable. Is it paired, nearby and " +
                "running Pixel Sleep?"
            return
        }
        Wearable.getMessageClient(context)
            .sendMessage(node, path, payload.toByteArray(Charsets.UTF_8))
            .addOnFailureListener {
                LinkState.lastMessage = "Sending $path failed: ${it.message}"
                Log.w(TAG, "send $path failed", it)
            }
    }

    fun requestListing() = send(Protocol.PATH_LIST)
    fun requestState() = send(Protocol.PATH_STATUS)
    fun startRecording() = send(Protocol.PATH_START)
    fun stopRecording() = send(Protocol.PATH_STOP)
    fun fetch(sessionId: String) = send(Protocol.PATH_SEND, sessionId)
    fun deleteOnWatch(sessionId: String) = send(Protocol.PATH_DELETE, sessionId)

    /** Poll both the state and the listing, which is what the UI needs. */
    fun refreshAll() {
        refreshNode {
            if (it != null) {
                requestState()
                requestListing()
            }
        }
    }
}
