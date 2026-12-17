package ca.simplesecurity.pixelsleep.record

import android.hardware.Sensor
import android.hardware.SensorManager

/**
 * Locates the sensors this app records.
 *
 * The raw optical front end on a Pixel Watch is not part of the documented
 * Android sensor set. It is published as a vendor sensor, so it has to be
 * found by its string type rather than by a TYPE_ constant.
 */
object SensorCatalog {

    const val PPG_STRING_TYPE = "com.google.wear.sensor.ppg"
    const val ECG_STRING_TYPE = "com.google.sensor.ecg"

    /** Vendor sensor types start here. */
    private const val VENDOR_TYPE_BASE = 65536

    fun all(sm: SensorManager): List<Sensor> = sm.getSensorList(Sensor.TYPE_ALL)

    fun byStringType(sm: SensorManager, stringType: String): Sensor? =
        all(sm).firstOrNull { it.stringType == stringType }

    /**
     * Preferred match is the documented string type. If a firmware revision
     * renames it, fall back to any vendor sensor whose name looks optical.
     * On Pixel Watch hardware that is the Texas Instruments AFE4950 front end.
     */
    fun findPpg(sm: SensorManager): Sensor? {
        byStringType(sm, PPG_STRING_TYPE)?.let { return it }
        return all(sm).firstOrNull { s ->
            val name = s.name.lowercase()
            s.type >= VENDOR_TYPE_BASE &&
                (name.contains("ppg") || name.contains("afe4950") || name.contains("afe495"))
        }
    }

    fun findEcg(sm: SensorManager): Sensor? {
        byStringType(sm, ECG_STRING_TYPE)?.let { return it }
        return all(sm).firstOrNull { s ->
            s.type >= VENDOR_TYPE_BASE && s.name.lowercase().contains("ecg")
        }
    }

    fun findHeartRate(sm: SensorManager): Sensor? =
        sm.getDefaultSensor(Sensor.TYPE_HEART_RATE)

    fun findAccelerometer(sm: SensorManager): Sensor? =
        sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)

    /** Human readable dump used by the diagnostics screen. */
    fun describe(s: Sensor): String = buildString {
        append(s.name)
        append("\n  type=").append(s.type)
        append(" string=").append(s.stringType)
        append("\n  vendor=").append(s.vendor)
        append(" ver=").append(s.version)
        append("\n  minDelay=").append(s.minDelay).append("us")
        if (s.minDelay > 0) {
            append(" (~").append(1_000_000 / s.minDelay).append(" Hz)")
        }
        append(" maxRange=").append(s.maximumRange)
        append("\n  fifo=").append(s.fifoReservedEventCount)
        append("/").append(s.fifoMaxEventCount)
        append(" power=").append(s.power).append("mA")
    }
}
