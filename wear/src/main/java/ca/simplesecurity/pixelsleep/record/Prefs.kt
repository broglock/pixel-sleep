package ca.simplesecurity.pixelsleep.record

import android.content.Context

/**
 * Channel mapping and SpO2 calibration, kept between runs.
 *
 * The red and infrared slots in the raw PPG frame are not documented, so the
 * mapping is discovered by probing and then stored. Calibration holds the two
 * coefficients in SpO2 = a - b * R, where R is the ratio of ratios.
 */
class Prefs(context: Context) {

    private val sp = context.getSharedPreferences("pixelsleep", Context.MODE_PRIVATE)

    var redChannel: Int
        get() = sp.getInt("ch_red", -1)
        set(v) = sp.edit().putInt("ch_red", v).apply()

    var irChannel: Int
        get() = sp.getInt("ch_ir", -1)
        set(v) = sp.edit().putInt("ch_ir", v).apply()

    var greenChannel: Int
        get() = sp.getInt("ch_green", -1)
        set(v) = sp.edit().putInt("ch_green", v).apply()

    /** Intercept a in SpO2 = a - b * R. Uncalibrated default from the literature. */
    var calA: Float
        get() = sp.getFloat("cal_a", 110f)
        set(v) = sp.edit().putFloat("cal_a", v).apply()

    /** Slope b in SpO2 = a - b * R. */
    var calB: Float
        get() = sp.getFloat("cal_b", 25f)
        set(v) = sp.edit().putFloat("cal_b", v).apply()

    var calibrated: Boolean
        get() = sp.getBoolean("calibrated", false)
        set(v) = sp.edit().putBoolean("calibrated", v).apply()

    /** SensorCatalog.key of the PPG sensor that delivered events in the last probe. */
    var ppgSensorKey: String
        get() = sp.getString("ppg_sensor_key", "").orEmpty()
        set(v) = sp.edit().putString("ppg_sensor_key", v).apply()

    fun channelsKnown(): Boolean = redChannel >= 0 && irChannel >= 0

    fun saveChannels(red: Int, ir: Int, green: Int) {
        sp.edit()
            .putInt("ch_red", red)
            .putInt("ch_ir", ir)
            .putInt("ch_green", green)
            .apply()
    }
}
