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
                binding.detail.text = "Body sensor permission not granted. " +
                    "Grant it in Settings > Apps > Pixel Sleep > Permissions, then reopen."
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

    private fun requestPermissions() {
        val wanted = ArrayList<String>()
        wanted.add(Manifest.permission.BODY_SENSORS)
        if (Build.VERSION.SDK_INT >= 33) {
            wanted.add(Manifest.permission.POST_NOTIFICATIONS)
            wanted.add("android.permission.BODY_SENSORS_BACKGROUND")
        }
        wanted.add(Manifest.permission.ACTIVITY_RECOGNITION)
        // Requested as well in case the platform enforces the granular health
        // permissions. An unrecognised name is simply ignored by the framework.
        wanted.add("android.permission.health.READ_HEART_RATE")

        val missing = wanted.filter {
            checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), 100)
        }
    }

    private fun hasBodySensors(): Boolean =
        checkSelfPermission(Manifest.permission.BODY_SENSORS) == PackageManager.PERMISSION_GRANTED ||
            checkSelfPermission("android.permission.health.READ_HEART_RATE") ==
            PackageManager.PERMISSION_GRANTED

    private fun refresh() {
        val running = RecorderService.running
        binding.btnStart.isEnabled = !running
        binding.btnStop.isEnabled = running
        binding.btnProbe.isEnabled = !running

        binding.status.text = if (running) {
            val mins = (System.currentTimeMillis() - RecorderService.startedAtMs) / 60000
            val mb = RecorderService.bytesOnDisk / (1024.0 * 1024.0)
            String.format(
                "Recording %d min\n%.1f MB  %d ch\nPPG %d  HR %.0f bpm",
                mins, mb, RecorderService.ppgChannels,
                RecorderService.ppgSamples, RecorderService.lastHeartRate
            )
        } else {
            "Idle"
        }

        if (RecorderService.lastError.isNotEmpty()) {
            binding.detail.text = RecorderService.lastError
        }
    }

    private fun showSensors() {
        val ppg = SensorCatalog.findPpg(sensorManager)
        val ecg = SensorCatalog.findEcg(sensorManager)
        val text = buildString {
            append("PPG: ").append(ppg?.stringType ?: "NOT FOUND").append('\n')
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
        binding.detail.text = text
    }

    /**
     * Collects 30 seconds of raw PPG, scores every slot and stores the best
     * guess at which slots are red, infrared and green. Keep the watch still
     * and worn snugly while this runs.
     */
    private fun probeChannels() {
        val sensor = SensorCatalog.findPpg(sensorManager)
        if (sensor == null) {
            binding.detail.text = "No raw PPG sensor found on this device."
            return
        }
        if (!hasBodySensors()) {
            binding.detail.text = "Body sensor permission not granted."
            requestPermissions()
            return
        }

        val delayUs = if (sensor.minDelay > 0) sensor.minDelay else 10_000
        val rateHz = 1_000_000.0 / delayUs
        var probe: ChannelProbe? = null
        binding.btnProbe.isEnabled = false
        binding.detail.text = "Probing, hold still for 30 s..."

        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent) {
                if (probe == null) {
                    probe = ChannelProbe(event.values.size, rateHz)
                }
                probe?.add(event.values, event.values.size)
            }

            override fun onAccuracyChanged(s: Sensor?, a: Int) = Unit
        }

        sensorManager.registerListener(listener, sensor, delayUs)
        ui.postDelayed({
            sensorManager.unregisterListener(listener)
            binding.btnProbe.isEnabled = true
            val p = probe
            if (p == null || p.samples() < 64) {
                binding.detail.text = "Probe got no data. Samples: ${p?.samples() ?: 0}"
                return@postDelayed
            }
            val stats = p.analyse()
            val (red, ir, green) = p.assign(stats)
            prefs.saveChannels(red, ir, green)

            binding.detail.text = buildString {
                append("samples=").append(p.samples())
                append(" rate~").append(String.format("%.0f", rateHz)).append("Hz\n")
                append("red=").append(red).append(" ir=").append(ir)
                append(" green=").append(green).append("\n\n")
                append("ch      DC        PI%    Hz\n")
                stats.forEach { s ->
                    append(String.format(
                        "%2d %11.0f %7.3f %5.2f%s\n",
                        s.index, s.dc, s.perfusionIndex, s.dominantHz,
                        if (!s.active) " off" else ""
                    ))
                }
                append("\nPI is perfusion index, AC/DC as a percentage.\n")
                append("Hz is the dominant pulse frequency in that slot.\n")
                append("Slots marked off are not driven.")
            }
        }, 30_000)
    }
}
