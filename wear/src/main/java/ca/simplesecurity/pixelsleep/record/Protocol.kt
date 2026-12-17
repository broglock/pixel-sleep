package ca.simplesecurity.pixelsleep.record

/**
 * Message paths shared with the phone module.
 *
 * There is a byte-identical copy of this file in :mobile. The two modules do
 * not share code, so if a path changes here it has to change there too, and a
 * mismatch shows up as nothing happening rather than as an error.
 */
object Protocol {
    const val PATH_LIST = "/ps/list"
    const val PATH_LISTING = "/ps/listing"
    const val PATH_SEND = "/ps/send"
    const val PATH_DELETE = "/ps/delete"
    const val PATH_STATUS = "/ps/status"
    const val PATH_STATE = "/ps/state"
    const val PATH_START = "/ps/start"
    const val PATH_STOP = "/ps/stop"

    /** Channel path prefix. The session id is appended. */
    const val CHANNEL_FILE = "/ps/file/"

    const val CAPABILITY_WATCH = "pixel_sleep_watch"
    const val CAPABILITY_PHONE = "pixel_sleep_phone"
}
