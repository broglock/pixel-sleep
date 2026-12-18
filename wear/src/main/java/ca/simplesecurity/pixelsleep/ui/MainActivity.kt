package ca.simplesecurity.pixelsleep.ui

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import ca.simplesecurity.pixelsleep.databinding.ActivityMainBinding
import ca.simplesecurity.pixelsleep.record.ChannelProbe
import ca.simplesecurity.pixelsleep.record.Prefs
import ca.simplesecurity.pixelsleep.record.RecorderService
import ca.simplesecurity.pixelsleep.record.SensorCatalog

class MainActivity : Activity() {

    private lateinit var binding: ActivityMainBinding
    private lateinit var sensorManager: SensorManager
    private lateinit var prefs: Prefs
    private val ui = Handler(Looper.getMainLooper())

    private val tick = object : Runnable {
        override fun run() {
            refresh()
            ui.postDelayed(this, 1000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        sensorManager = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        prefs = Prefs(this)

        requestPermissions()

        binding.btnStart.setOnClickListener {
            if (!hasBodySensors()) {
                show("Body sensor permission not granted. " +
                    "Grant it in Settings > Apps > Pixel Sleep > Permissions, then reopen.")
                requestPermissions()
                return@setOnClickListener
            }
            RecorderService.start(this, "", true)
            refresh()
        }

        binding.btnStop.setOnClickListener {
            RecorderService.stop(this)
            refresh()
        }

        binding.btnProbe.setOnClickListener { probeChannels() }
        binding.btnSensors.setOnClickListener { showSensors() }
    }

    override fun onResume() {
        super.onResume()
        ui.post(tick)
    }

    override fun onPause() {
        ui.removeCallbacks(tick)
        super.onPause()
    }

    /** The permission that grants body sensors, raw PPG included, on this platform. */
    private val sensorPermission: String
        get() = if (Build.VERSION.SDK_INT >= 36) {
            "android.permission.health.READ_HEART_RATE"
        } else {
            Manifest.permission.BODY_SENSORS
        }

    private fun requestPermissions() {
        val wanted = ArrayList<String>()
        wanted.add(sensorPermission)
        wanted.add(Manifest.permission.POST_NOTIFICATIONS)
        wanted.add(Manifest.permission.ACTIVITY_RECOGNITION)

        val missing = wanted.filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), 100)
        }
    }

    /**
     * Background sensor access is a separate grant from Wear OS 6 on, and
     * Android only allows asking for it once the foreground grant is in place.
     * Without it, recording stops delivering samples when the screen goes off.
     */
    private fun requestBackgroundIfNeeded() {
        val bg = if (Build.VERSION.SDK_INT >= 36) {
            "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"
        } else {
            "android.permission.BODY_SENSORS_BACKGROUND"
        }
        if (hasBodySensors() && checkSelfPermission(bg) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(bg), 101)
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == 100) requestBackgroundIfNeeded()
    }

    private fun hasBodySensors(): Boolean =
        checkSelfPermission(sensorPermission) == PackageManager.PERMISSION_GRANTED

    private fun permissionSummary(): String = buildString {
        val names = listOf(
            sensorPermission,
            if (Build.VERSION.SDK_INT >= 36) "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"
            else "android.permission.BODY_SENSORS_BACKGROUND",
        )
        names.forEach {
            val ok = checkSelfPermission(it) == PackageManager.PERMISSION_GRANTED
            append(it.substringAfterLast('.')).append(if (ok) " granted\n" else " NOT granted\n")
        }
    }

    /** Show a result and scroll to it, since it sits below the buttons. */
    private fun show(text: String) {
        binding.detail.text = text
        binding.scroll.post { binding.scroll.smoothScrollTo(0, binding.detail.top) }
    }

    private fun refresh() {
        val running = RecorderService.running
        binding.btnStart.isEnabled = !running
        binding.btnStop.isEnabled = running
        binding.btnProbe.isEnabled = !running

        binding.status.text = if (running) {
            val mins = (System.currentTimeMillis() - RecorderService.startedAtMs) / 60000
            val mb = RecorderService.bytesOnDisk / (1024.0 * 1024.0)
            String.format(
                "Recording %d min\n%.1f MB\nHR %.0f bpm  n=%d\nHRX n=%d  PPG n=%d",
                mins, mb, RecorderService.lastHeartRate, RecorderService.hrSamples,
                RecorderService.hrxSamples, RecorderService.ppgSamples
            )
        } else {
            "Idle"
        }

        if (RecorderService.lastError.isNotEmpty()) {
            if (binding.detail.text.toString() != RecorderService.lastError) {
                show(RecorderService.lastError)
            }
        }
    }

    private fun showSensors() {
        val ppg = SensorCatalog.findPpg(sensorManager)
        val ecg = SensorCatalog.findEcg(sensorManager)
        val text = buildString {
            append("PPG: ").append(ppg?.stringType ?: "NOT FOUND").append('\n')
            SensorCatalog.ppgCandidates(sensorManager).forEach {
                append("  candidate: ").append(it.name)
                append(if (it.isWakeUpSensor) " (wake)" else "").append('\n')
            }
            append(permissionSummary())
            append("ECG: ").append(ecg?.stringType ?: "NOT FOUND").append('\n')
            append("red=").append(prefs.redChannel)
            append(" ir=").append(prefs.irChannel)
            append(" green=").append(prefs.greenChannel).append('\n')
            append("SpO2 = ").append(prefs.calA).append(" - ")
            append(prefs.calB).append(" * R")
            append(if (prefs.calibrated) " (calibrated)" else " (uncalibrated)")
            append("\n\n--- all sensors ---\n")
            SensorCatalog.all(sensorManager).forEach {
                append(SensorCatalog.describe(it)).append("\n\n")
            }
        }
        show(text)
    }

    /**
     * Listens on every PPG-like sensor for 30 seconds, reports how many events
     * each delivered, remembers the one that worked, and scores its slots to
     * find red, infrared and green. Keep the watch still and snug meanwhile.
     */
    private fun probeChannels() {
        val candidates = SensorCatalog.ppgCandidates(sensorManager) +
            listOfNotNull(SensorCatalog.findHeartRateExtended(sensorManager))
        if (candidates.isEmpty()) {
            show("No PPG-like sensor on this device.")
            return
        }
        if (!hasBodySensors()) {
            show("Body sensor permission not granted.\n" + permissionSummary())
            requestPermissions()
            return
        }

        class Tap(val sensor: Sensor) : SensorEventListener {
            var registered = false
            var events = 0L
            var firstNs = 0L
            var lastNs = 0L
            var width = 0
            var probe: ChannelProbe? = null
            val buffer = ArrayList<FloatArray>(4096)

            override fun onSensorChanged(event: SensorEvent) {
                if (events == 0L) {
                    firstNs = event.timestamp
                    width = event.values.size
                }
                lastNs = event.timestamp
                events++
                if (buffer.size < 6000) buffer.add(event.values.copyOf())
            }

            override fun onAccuracyChanged(s: Sensor?, a: Int) = Unit

            fun rateHz(): Double =
                if (events > 1 && lastNs > firstNs) (events - 1) * 1e9 / (lastNs - firstNs) else 0.0
        }

        val taps = candidates.map { Tap(it) }
        taps.forEach {
            it.registered = sensorManager.registerListener(
                it, it.sensor, SensorManager.SENSOR_DELAY_FASTEST, 0,
            )
        }

        binding.btnProbe.isEnabled = false
        show(buildString {
            append("Probing ${taps.size} sensor(s), hold still 30 s\n")
            taps.forEach {
                append(if (it.registered) "registered: " else "REFUSED: ")
                append(it.sensor.name)
                append(if (it.sensor.isWakeUpSensor) " (wake)" else "").append('\n')
            }
        })

        ui.postDelayed({
            taps.forEach { sensorManager.unregisterListener(it) }
            binding.btnProbe.isEnabled = true

            val report = StringBuilder()
            taps.forEach {
                report.append(if (it.registered) "" else "REFUSED ")
                report.append(it.sensor.name)
                report.append(if (it.sensor.isWakeUpSensor) " (wake)" else "")
                report.append("\n  ").append(it.sensor.stringType)
                report.append("\n  events=").append(it.events)
                report.append(String.format(" rate=%.2fHz width=%d\n", it.rateHz(), it.width))
                // For the extended heart-rate stream, show the last few events
                // whole: its column layout is what we need to learn.
                if (it.sensor.stringType == SensorCatalog.HR_EXTENDED_STRING_TYPE) {
                    it.buffer.takeLast(3).forEach { v ->
                        report.append("  [").append(v.joinToString(" ") {
                            x -> if (x == x.toLong().toFloat()) x.toLong().toString() else String.format("%.3f", x)
                        }).append("]\n")
                    }
                }
            }

            val best = taps.filter {
                it.events >= 64 && it.sensor.stringType != SensorCatalog.HR_EXTENDED_STRING_TYPE
            }.maxByOrNull { it.events }
            if (best == null) {
                show("No raw PPG (locked to Google's apps on this firmware).\n\n$report\n" +
                    permissionSummary())
                return@postDelayed
            }

            prefs.ppgSensorKey = SensorCatalog.key(best.sensor)
            val probe = ChannelProbe(best.width, best.rateHz())
            best.buffer.forEach { probe.add(it, it.size) }
            val stats = probe.analyse()
            val (red, ir, green) = probe.assign(stats)
            prefs.saveChannels(red, ir, green)

            show(buildString {
                append("Using ").append(best.sensor.name).append("\n")
                append("red=").append(red).append(" ir=").append(ir)
                append(" green=").append(green).append("\n\n")
                append(report).append('\n')
                append("ch      DC        PI%    Hz\n")
                stats.forEach { st ->
                    append(String.format(
                        "%2d %11.0f %7.3f %5.2f%s\n",
                        st.index, st.dc, st.perfusionIndex, st.dominantHz,
                        if (!st.active) " off" else ""
                    ))
                }
                append("\nPI is perfusion index, AC/DC as a percentage.\n")
                append("Hz is the dominant pulse frequency in that slot.\n")
                append("Slots marked off are not driven.")
            })
        }, 30_000)
    }
}
