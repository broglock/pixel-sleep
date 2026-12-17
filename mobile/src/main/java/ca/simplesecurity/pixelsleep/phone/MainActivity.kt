package ca.simplesecurity.pixelsleep.phone

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.LayoutInflater
import android.view.View
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import ca.simplesecurity.pixelsleep.phone.databinding.ActivityMainBinding
import ca.simplesecurity.pixelsleep.phone.databinding.RowSessionBinding
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class MainActivity : AppCompatActivity() {

    private lateinit var binding: ActivityMainBinding
    private lateinit var link: WatchLink
    private lateinit var store: SessionStore

    private val ui = Handler(Looper.getMainLooper())
    private var onPhone: Map<String, Long> = emptyMap()
    private var renderedSignature = ""

    private val tick = object : Runnable {
        override fun run() {
            render()
            ui.postDelayed(this, 1000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)
        link = WatchLink(this)
        store = SessionStore(this)

        binding.btnRefresh.setOnClickListener {
            onPhone = store.stored()
            renderedSignature = ""
            link.refreshAll()
        }
        binding.btnRecord.setOnClickListener {
            if (LinkState.recording()) link.stopRecording() else link.startRecording()
            ui.postDelayed({ link.refreshAll() }, 1500)
        }
    }

    override fun onResume() {
        super.onResume()
        onPhone = store.stored()
        link.refreshAll()
        ui.post(tick)
    }

    override fun onPause() {
        ui.removeCallbacks(tick)
        super.onPause()
    }

    private fun render() {
        val node = LinkState.watchNodeId
        binding.connection.text = if (node == null) {
            "No watch found. It must be paired, nearby, and running Pixel Sleep."
        } else {
            "Connected to ${LinkState.watchName.ifBlank { "watch" }}"
        }
        binding.state.text = LinkState.stateSummary()
        binding.btnRecord.text = if (LinkState.recording()) "Stop" else "Start"
        binding.btnRecord.isEnabled = node != null

        renderTransfer()

        val watchError = LinkState.watchError()
        if (watchError.isNotEmpty()) {
            binding.message.text = watchError
        } else if (LinkState.lastMessage.isNotEmpty()) {
            binding.message.text = LinkState.lastMessage
        }

        // Rebuilding the list every second would fight the user's scrolling, so
        // it is only rebuilt when something in it actually changed.
        val sessions = LinkState.sessions()
        val signature = sessions.joinToString("|") { it.id + it.bytes } +
            "#" + onPhone.keys.sorted().joinToString(",") +
            "#" + LinkState.transferringSession
        if (signature != renderedSignature) {
            renderedSignature = signature
            renderSessions(sessions)
        }
    }

    private fun renderTransfer() {
        val active = LinkState.transferringSession
        if (active.isEmpty()) {
            binding.progress.visibility = View.GONE
            binding.progressLabel.visibility = View.GONE
            return
        }
        binding.progress.visibility = View.VISIBLE
        binding.progressLabel.visibility = View.VISIBLE

        val done = LinkState.transferredBytes
        val total = LinkState.expectedBytes
        val elapsed = (System.currentTimeMillis() - LinkState.transferStartedMs) / 1000.0
        val rate = if (elapsed > 1) done / elapsed else 0.0

        if (total > 0) {
            binding.progress.isIndeterminate = false
            binding.progress.progress = ((done * 100) / total).toInt().coerceIn(0, 100)
        } else {
            binding.progress.isIndeterminate = true
        }

        val remaining = if (rate > 1000 && total > done) (total - done) / rate else -1.0
        binding.progressLabel.text = buildString {
            append(String.format("%s: %.1f of %.1f MB", active,
                done / 1048576.0, total / 1048576.0))
            if (rate > 0) append(String.format(" at %.0f KB/s", rate / 1024.0))
            if (remaining > 0) append(String.format(", about %d min left",
                (remaining / 60).toInt().coerceAtLeast(1)))
        }
    }

    private fun renderSessions(sessions: List<LinkState.Session>) {
        binding.sessionList.removeAllViews()
        if (sessions.isEmpty()) {
            val tv = android.widget.TextView(this)
            tv.text = if (LinkState.watchNodeId == null) {
                "Nothing to show until the watch is reachable."
            } else {
                "No recordings on the watch yet."
            }
            tv.textSize = 14f
            binding.sessionList.addView(tv)
            return
        }

        val inflater = LayoutInflater.from(this)
        val fmt = SimpleDateFormat("EEE d MMM, HH:mm", Locale.getDefault())

        for (s in sessions) {
            val row = RowSessionBinding.inflate(inflater, binding.sessionList, false)
            row.sessionId.text = s.id

            val when_ = if (s.startWallMs > 0) fmt.format(Date(s.startWallMs)) else "time unknown"
            val here = onPhone[s.id]
            row.sessionDetail.text = buildString {
                append(when_)
                append(String.format(", %.1f h, %.1f MB", s.hours, s.megabytes))
                if (s.ppgChannels > 0) append(", ${s.ppgChannels} slots")
                if (s.stopReason.isNotEmpty() && s.stopReason != "user") {
                    append(", stopped: ${s.stopReason}")
                }
                if (here != null) {
                    append("\nOn this phone already, ")
                    append(String.format("%.1f MB in %s", here / 1048576.0,
                        store.displayPath(s.id)))
                }
                // Over Bluetooth this is minutes, not seconds, so say so before
                // they tap and wonder whether it hung.
                val minutes = (s.bytes / 150_000.0 / 60.0)
                if (minutes >= 1) {
                    append(String.format("\nRoughly %.0f min to pull over Bluetooth", minutes))
                }
            }

            val busy = LinkState.transferringSession.isNotEmpty()
            row.btnPull.isEnabled = !busy
            row.btnPull.text = if (here != null) "Pull again" else "Pull to phone"
            row.btnPull.setOnClickListener {
                LinkState.lastMessage = "Asked the watch for ${s.id}. Keep both " +
                    "devices close and the screen on."
                link.fetch(s.id)
            }

            row.btnDelete.isEnabled = !busy
            row.btnDelete.setOnClickListener {
                AlertDialog.Builder(this)
                    .setTitle("Delete from watch")
                    .setMessage(
                        if (here != null) {
                            "${s.id} is already on this phone. Delete it from the watch?"
                        } else {
                            "${s.id} has not been pulled to this phone. Deleting it " +
                                "from the watch cannot be undone."
                        }
                    )
                    .setPositiveButton("Delete") { _, _ ->
                        link.deleteOnWatch(s.id)
                        LinkState.lastMessage = "Deleted ${s.id} from the watch."
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
            binding.sessionList.addView(row.root)
        }
    }
}
