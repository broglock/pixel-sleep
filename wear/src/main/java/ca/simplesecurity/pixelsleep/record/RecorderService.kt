package ca.simplesecurity.pixelsleep.record

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.PowerManager
import android.util.Log
import ca.simplesecurity.pixelsleep.R
import ca.simplesecurity.pixelsleep.ui.MainActivity

/**
 * Records a night.
 *
 * Runs as a health foreground service holding a partial wake lock, because the
 * watch would otherwise suspend the CPU and stop delivering sensor events. The
 * raw PPG stream is the expensive part: roughly 13 percent of battery and tens
 * of megabytes per hour.
 */
class RecorderService : Service(), SensorEventListener {

    companion object {
        private const val TAG = "PixelSleep"
        private const val CHANNEL_ID = "recording"
        private const val NOTIFICATION_ID = 1

        const val ACTION_START = "ca.simplesecurity.pixelsleep.START"
        const val ACTION_STOP = "ca.simplesecurity.pixelsleep.STOP"
        const val EXTRA_LABEL = "label"
        const val EXTRA_PPG = "ppg"

        /** Observed by the UI. Written from the sensor thread. */
        @Volatile var running: Boolean = false; private set
        @Volatile var sessionId: String = ""; private set
        @Volatile var startedAtMs: Long = 0L; private set
        @Volatile var ppgSamples: Long = 0L; private set
        @Volatile var accelSamples: Long = 0L; private set
        @Volatile var hrSamples: Long = 0L; private set
        @Volatile var hrxSamples: Long = 0L; private set
        @Volatile var lastHeartRate: Float = 0f; private set
        @Volatile var ppgChannels: Int = 0; private set
        @Volatile var bytesOnDisk: Long = 0L; private set
        @Volatile var lastError: String = ""; private set

        fun start(context: Context, label: String, withPpg: Boolean) {
            val i = Intent(context, RecorderService::class.java).apply {
                action = ACTION_START
                putExtra(EXTRA_LABEL, label)
                putExtra(EXTRA_PPG, withPpg)
            }
            context.startForegroundService(i)
        }

        fun stop(context: Context) {
            context.startService(
                Intent(context, RecorderService::class.java).apply { action = ACTION_STOP }
            )
        }
    }

    private lateinit var sensorManager: SensorManager
    private var wakeLock: PowerManager.WakeLock? = null
    private var sensorThread: HandlerThread? = null
    private var sensorHandler: Handler? = null
    private var writer: SessionWriter? = null

    private var ppg: Sensor? = null
    private var accel: Sensor? = null
    private var hr: Sensor? = null
    private var hrx: Sensor? = null
    private var hrxWidth = 0

    private var declaredPpgChannels = 0
    private var lastSizeCheckMs = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        sensorManager = getSystemService(Context.SENSOR_SERVICE) as SensorManager
        createNotificationChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopRecording("user")
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_START -> {
                if (!running) {
                    val label = intent.getStringExtra(EXTRA_LABEL).orEmpty()
                    val withPpg = intent.getBooleanExtra(EXTRA_PPG, true)
                    startRecording(label, withPpg)
                }
            }
        }
        return START_STICKY
    }

    private fun startRecording(label: String, withPpg: Boolean) {
        lastError = ""
        try {
            startForeground(
                NOTIFICATION_ID,
                buildNotification("Starting"),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH
            )
        } catch (e: Exception) {
            // Thrown when the health permission is missing. Without the
            // foreground service the recording cannot survive the screen going
            // off, so there is no point continuing.
            lastError = "Foreground service refused: ${e.message}"
            Log.e(TAG, lastError, e)
            stopSelf()
            return
        }

        val w = SessionWriter(this, label)
        writer = w

        val thread = HandlerThread("sensor", android.os.Process.THREAD_PRIORITY_URGENT_AUDIO)
        thread.start()
        sensorThread = thread
        val handler = Handler(thread.looper)
        sensorHandler = handler

        accel = SensorCatalog.findAccelerometer(sensorManager)
        hr = SensorCatalog.findHeartRate(sensorManager)
        hrx = SensorCatalog.findHeartRateExtended(sensorManager)
        ppg = if (withPpg) SensorCatalog.findPpg(sensorManager, Prefs(this).ppgSensorKey) else null

        val registered = ArrayList<String>()

        accel?.let {
            w.openStream("accel", "${it.name} | ax ay az m/s^2")
            // 25 Hz: enough for posture, movement and a breathing estimate.
            if (sensorManager.registerListener(this, it, 40_000, handler)) {
                registered.add("accel:${it.name}")
            }
            w.putMeta("accel_sensor", SensorCatalog.describe(it))
        }

        hr?.let {
            w.openStream("hr", "${it.name} | bpm")
            if (sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL, handler)) {
                registered.add("hr:${it.name}")
            }
            w.putMeta("hr_sensor", SensorCatalog.describe(it))
        }

        hrx?.let {
            hrxWidth = 0
            w.openStream("hrx", "${it.name} | ${it.stringType} | layout undocumented")
            if (sensorManager.registerListener(this, it, SensorManager.SENSOR_DELAY_FASTEST, 0, handler)) {
                registered.add("hrx:${it.name}")
            }
            w.putMeta("hrx_sensor", SensorCatalog.describe(it))
        }

        ppg?.let {
            // The frame width is not published. maximumRange on this vendor
            // sensor is not a channel count, so record what actually arrives
            // and let the first event confirm it.
            declaredPpgChannels = 0
            w.openStream("ppg", "${it.name} | raw optical slots, order undocumented")
            // Fastest rate and no batching, as in the implementation confirmed
            // on Pixel Watch 5. The hardware decides the real rate (~100 Hz).
            val delayUs = SensorManager.SENSOR_DELAY_FASTEST
            if (sensorManager.registerListener(this, it, delayUs, 0, handler)) {
                registered.add("ppg:${it.name}")
            } else {
                lastError = "PPG sensor found but registerListener refused it"
            }
            w.putMeta("ppg_sensor", SensorCatalog.describe(it))
            w.putMeta("ppg_requested_delay_us", delayUs)
        }

        if (ppg == null && withPpg) {
            lastError = "No raw PPG sensor on this device"
        }

        w.putSensorMeta("registered", registered)
        w.putMeta("all_sensors", SensorCatalog.all(sensorManager).joinToString("\n") {
            SensorCatalog.describe(it)
        })

        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PixelSleep:record").apply {
            setReferenceCounted(false)
            acquire(14 * 60 * 60 * 1000L)
        }

        ppgSamples = 0
        accelSamples = 0
        hrSamples = 0
        hrxSamples = 0
        bytesOnDisk = 0
        ppgChannels = 0
        sessionId = w.sessionId
        startedAtMs = System.currentTimeMillis()
        running = true
        updateNotification()
        Log.i(TAG, "recording ${w.sessionId} into ${w.dir}")
    }

    private fun stopRecording(reason: String) {
        if (!running && writer == null) return
        running = false
        runCatching { sensorManager.unregisterListener(this) }
        runCatching { wakeLock?.release() }
        wakeLock = null
        writer?.close(reason)
        writer = null
        sensorThread?.quitSafely()
        sensorThread = null
        sensorHandler = null
        stopForeground(STOP_FOREGROUND_REMOVE)
    }

    override fun onDestroy() {
        stopRecording("service_destroyed")
        super.onDestroy()
    }

    override fun onSensorChanged(event: SensorEvent) {
        val w = writer ?: return
        when (event.sensor) {
            ppg -> {
                if (declaredPpgChannels == 0) {
                    declaredPpgChannels = event.values.size
                    ppgChannels = declaredPpgChannels
                    w.putMeta("ppg_channels", declaredPpgChannels)
                }
                w.write("ppg", event, declaredPpgChannels)
                ppgSamples = w.count("ppg")
            }
            accel -> {
                w.write("accel", event, 3)
                accelSamples = w.count("accel")
            }
            hrx -> {
                if (hrxWidth == 0) {
                    hrxWidth = event.values.size
                    w.putMeta("hrx_width", hrxWidth)
                }
                w.write("hrx", event, hrxWidth)
                hrxSamples = w.count("hrx")
            }
            hr -> {
                w.write("hr", event, 1)
                hrSamples = w.count("hr")
                lastHeartRate = event.values[0]
            }
        }

        val now = System.currentTimeMillis()
        if (now - lastSizeCheckMs > 30_000) {
            lastSizeCheckMs = now
            bytesOnDisk = w.totalBytes()
            updateNotification()
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    private fun createNotificationChannel() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(
                CHANNEL_ID,
                "Sleep recording",
                NotificationManager.IMPORTANCE_LOW
            ).apply { setShowBadge(false) }
        )
    }

    private fun buildNotification(status: String): Notification {
        val tap = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        return Notification.Builder(this, CHANNEL_ID)
            .setContentTitle("Recording sleep")
            .setContentText(status)
            .setSmallIcon(R.drawable.ic_stat_record)
            .setOngoing(true)
            .setContentIntent(tap)
            .build()
    }

    private fun updateNotification() {
        val mins = (System.currentTimeMillis() - startedAtMs) / 60000
        val mb = bytesOnDisk / (1024.0 * 1024.0)
        val status = String.format("%d min, %.0f MB, %d PPG", mins, mb, ppgSamples)
        getSystemService(NotificationManager::class.java)
            .notify(NOTIFICATION_ID, buildNotification(status))
    }
}
