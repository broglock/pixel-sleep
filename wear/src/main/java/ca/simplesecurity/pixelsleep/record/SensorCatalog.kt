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

    /**
     * Google's extended heart-rate stream. Guarded only by READ_HEART_RATE,
     * unlike the raw PPG. Its event layout is undocumented, so every value is
     * recorded and the analysis works out what each column holds.
     */
    const val HR_EXTENDED_STRING_TYPE = "com.google.sensor.heart_rate_extended"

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

    /**
     * Every sensor that might be the raw optical stream. A watch can publish a
     * wake-up and a non-wake-up variant, or the same front end under two names,
     * and only one may actually deliver events to an app.
     */
    fun ppgCandidates(sm: SensorManager): List<Sensor> = all(sm).filter { s ->
        val name = s.name.lowercase()
        val type = s.stringType.orEmpty().lowercase()
        name.contains("ppg") || type.contains("ppg") || name.contains("afe495")
    }

    /** The PPG sensor that delivered during the last probe, if it is still present. */
    fun findPpg(sm: SensorManager, rememberedName: String?): Sensor? {
        if (!rememberedName.isNullOrEmpty()) {
            ppgCandidates(sm).firstOrNull { key(it) == rememberedName }?.let { return it }
        }
        return findPpg(sm)
    }

    /** Stable identity for a sensor across launches. */
    fun key(s: Sensor): String = "${s.name}|${s.stringType}|${s.isWakeUpSensor}"

    fun findEcg(sm: SensorManager): Sensor? {
        byStringType(sm, ECG_STRING_TYPE)?.let { return it }
        return all(sm).firstOrNull { s ->
            s.type >= VENDOR_TYPE_BASE && s.name.lowercase().contains("ecg")
        }
    }

    /** Non-wake-up variant first; the wake-up one is only needed if batching. */
    fun findHeartRateExtended(sm: SensorManager): Sensor? =
        all(sm).filter { it.stringType == HR_EXTENDED_STRING_TYPE }
            .sortedBy { it.isWakeUpSensor }
            .firstOrNull()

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
