package ca.simplesecurity.pixelsleep.phone

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import java.io.OutputStream

/**
 * Writes pulled recordings into the shared Downloads folder.
 *
 * Downloads rather than the app's own directory, because anything under
 * Android/data is not reachable over USB on a modern Android, and the point of
 * the companion is to get a night onto a PC without adb. A file written here
 * shows up in Files and over MTP.
 */
class SessionStore(private val context: Context) {

    companion object {
        const val FOLDER = "PixelSleep"
    }

    private fun relativePath(sessionId: String) =
        "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER/$sessionId"

    /** Open a stream for one file of a session, replacing any earlier copy. */
    fun open(sessionId: String, fileName: String): Pair<Uri, OutputStream>? {
        val resolver = context.contentResolver
        val collection = MediaStore.Downloads.EXTERNAL_CONTENT_URI

        // MediaStore does not overwrite; without this a second pull of the
        // same night silently becomes ppg.csv (1).gz and the analysis would
        // read the stale copy.
        delete(sessionId, fileName)

        val values = ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, fileName)
            put(MediaStore.Downloads.RELATIVE_PATH, relativePath(sessionId))
            put(MediaStore.Downloads.IS_PENDING, 1)
            put(MediaStore.Downloads.MIME_TYPE, mimeFor(fileName))
        }
        val uri = resolver.insert(collection, values) ?: return null
        val stream = resolver.openOutputStream(uri) ?: return null
        return uri to stream
    }

    fun finish(uri: Uri) {
        val values = ContentValues().apply {
            put(MediaStore.Downloads.IS_PENDING, 0)
        }
        context.contentResolver.update(uri, values, null, null)
    }

    fun delete(sessionId: String, fileName: String) {
        runCatching {
            context.contentResolver.delete(
                MediaStore.Downloads.EXTERNAL_CONTENT_URI,
                "${MediaStore.Downloads.RELATIVE_PATH}=? AND " +
                    "${MediaStore.Downloads.DISPLAY_NAME}=?",
                arrayOf(relativePath(sessionId) + "/", fileName),
            )
        }
    }

    /** Sessions already on the phone, with their total size. */
    fun stored(): Map<String, Long> {
        val out = HashMap<String, Long>()
        val projection = arrayOf(
            MediaStore.Downloads.RELATIVE_PATH,
            MediaStore.Downloads.SIZE,
        )
        val prefix = "${Environment.DIRECTORY_DOWNLOADS}/$FOLDER/%"
        context.contentResolver.query(
            MediaStore.Downloads.EXTERNAL_CONTENT_URI,
            projection,
            "${MediaStore.Downloads.RELATIVE_PATH} LIKE ?",
            arrayOf(prefix),
            null,
        )?.use { c ->
            val pathCol = c.getColumnIndexOrThrow(MediaStore.Downloads.RELATIVE_PATH)
            val sizeCol = c.getColumnIndexOrThrow(MediaStore.Downloads.SIZE)
            while (c.moveToNext()) {
                val id = c.getString(pathCol).trimEnd('/').substringAfterLast('/')
                out[id] = (out[id] ?: 0L) + c.getLong(sizeCol)
            }
        }
        return out
    }

    fun displayPath(sessionId: String): String =
        "Downloads/$FOLDER/$sessionId"

    private fun mimeFor(name: String) = when {
        name.endsWith(".gz") -> "application/gzip"
        name.endsWith(".json") -> "application/json"
        else -> "application/octet-stream"
    }
}
