package kai.phone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.Call
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

/**
 * Holds one HTTPS stream to ntfy.sh/<topic>/json and plays an alert on the media stream (AlertPlayer) for each
 * new known message. Runs as a foreground service of type specialUse: dataSync is capped at 6 h a day on
 * Android 15, and nothing else fits "keep one socket open". The status notification is silent and low priority.
 * The topic and the stream URL are never logged.
 */
class AlertService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val main = Handler(Looper.getMainLooper())
    private val wake = Channel<Unit>(Channel.CONFLATED)
    private val seen = LinkedHashSet<String>()  // ids already alerted; survives reconnects
    private var player: AlertPlayer? = null
    private val limiter = AlertLogic.RateLimiter()
    @Volatile private var call: Call? = null
    private var netCallback: ConnectivityManager.NetworkCallback? = null
    private var running = false
    private val http: OkHttpClient = OkHttpClient.Builder()
        .readTimeout(120, TimeUnit.SECONDS)  // ntfy sends a keepalive about every 45 s
        .connectTimeout(20, TimeUnit.SECONDS).build()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureChannels(this)
        startForeground(STATUS_ID, statusNotification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        val topic = TopicStore(filesDir, Vault()).load()
        if (topic == null || !enabled(this)) { stopSelf(); return START_NOT_STICKY }
        if (!running) {
            running = true
            player = AlertPlayer(this)
            watchNetwork()
            scope.launch { listen(topic) }
        }
        return START_STICKY
    }

    private suspend fun listen(topic: String) {
        var failures = 0
        var sinceS = 0L
        while (scope.isActive) {
            try {
                val url = "https://ntfy.sh/$topic/json" + if (sinceS > 0) "?since=$sinceS" else ""
                val c = http.newCall(Request.Builder().url(url).build()).also { call = it }
                c.execute().use { r ->
                    if (!r.isSuccessful) throw java.io.IOException("http ${r.code}")
                    val src = r.body.source()
                    while (scope.isActive) {
                        val line = src.readUtf8Line() ?: break
                        if (line.isBlank()) continue
                        failures = 0  // any line (open, keepalive, message) proves the stream is alive
                        val now = System.currentTimeMillis() / 1000
                        sinceS = now
                        val macSign = macSignKey()  // read per line: pairing may finish while the stream is open
                        val text = AlertLogic.acceptSigned(line, seen, now, macSign) ?: continue
                        main.post { onAlert(text) }
                    }
                }
            } catch (e: Exception) { /* offline or cut: fall through to the backoff */ }
            if (!scope.isActive) return
            failures++
            // Wait 5 s, doubling to 2 min; a network-available signal ends the wait early.
            withTimeoutOrNull(AlertLogic.backoffMs(failures)) { wake.receive() }
        }
    }

    /** The Mac's public signing key from pairing (pair.json is plain JSON, no unlock needed). Null if not paired. */
    private fun macSignKey(): ByteArray? = try {
        AppStore(filesDir, Vault()).loadPair()?.macSign?.let { kai.protocol.unb64(it) }
    } catch (e: Exception) { null }

    /** Plays only when [AlertLogic.decide] says PLAY (not quiet hours, Do Not Disturb allows media, under the rate
     *  limit). Every accepted alert still shows the silent notification. */
    private fun onAlert(text: String) {
        val nm = getSystemService(NotificationManager::class.java)
        val mediaOk = try {
            AlertLogic.dndAllowsMedia(nm.currentInterruptionFilter,
                nm.notificationPolicy.priorityCategories and NotificationManager.Policy.PRIORITY_CATEGORY_MEDIA != 0)
        } catch (e: Exception) { true }
        val now = java.time.LocalTime.now()
        val verdict = AlertLogic.decide(text, now.hour * 60 + now.minute, mediaOk, limiter, System.currentTimeMillis() / 1000)
        if (verdict == AlertLogic.Verdict.PLAY) player?.play(text)
        if (verdict == AlertLogic.Verdict.RING) { ring(nm); return }
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val b = Notification.Builder(this, CH_RECORD).setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle("Kai").setContentText(text).setContentIntent(open).setAutoCancel(true)
            .setOnlyAlertOnce(true)
        if (AlertLogic.showsAnswerButtons(text)) {
            b.addAction(answerAction(2, "Approve", AlertLogic.ANSWER_APPROVE))
            b.addAction(answerAction(3, "Deny", AlertLogic.ANSWER_DENY))
        }
        nm.notify(RECORD_ID, b.build())
    }

    /** A button that opens the app with the answer. The app taps the card on screen with its normal signed tap. */
    private fun answerAction(code: Int, label: String, answer: String): Notification.Action {
        val i = Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            .putExtra(AlertLogic.EXTRA_ANSWER, answer)
        val pi = PendingIntent.getActivity(this, code, i, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Action.Builder(null, label, pi).build()
    }

    /** A signed "Kai is calling": a call-style notification with a full-screen intent (CallActivity), and the ring
     *  on the alarm stream. A second ring while one is open is ignored. A ring left unanswered 30 s becomes the
     *  quiet "Kai tried to call" record. The full-screen permission is a manual toggle on Android 14+: without it
     *  the heads-up notification still shows and the ring still sounds. */
    private fun ring(nm: NotificationManager) {
        val started = CallRinger.start(this) { onMissed(nm) }
        if (!started) return
        val screen = PendingIntent.getActivity(this, 1,
            Intent(this, CallActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_USER_ACTION),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CH_CALL).setSmallIcon(android.R.drawable.ic_menu_call)
            .setContentTitle(CallLogic.RING_TITLE).setCategory(Notification.CATEGORY_CALL)
            .setContentIntent(screen).setFullScreenIntent(screen, true)
            .setOngoing(true).setTimeoutAfter(CallLogic.RING_MS).build()
        nm.notify(CALL_ID, n)
    }

    private fun onMissed(nm: NotificationManager) {
        nm.cancel(CALL_ID)
        CallLink.sendOutcome(this, "", CallTalk.RESULT_MISSED)
        val text = CallLogic.recordText(CallLogic.Outcome.MISSED) ?: return
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, CH_RECORD).setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle("Kai").setContentText(text).setContentIntent(open).setAutoCancel(true).build()
        nm.notify(RECORD_ID, n)
    }

    /** When a network appears, drop the (probably dead) stream and retry now. */
    private fun watchNetwork() {
        val cm = getSystemService(ConnectivityManager::class.java)
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { call?.cancel(); wake.trySend(Unit) }
        }
        try { cm.registerDefaultNetworkCallback(cb); netCallback = cb } catch (e: Exception) { /* backoff still retries */ }
    }

    override fun onDestroy() {
        netCallback?.let { try { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(it) } catch (e: Exception) { } }
        call?.cancel()
        scope.cancel()
        player?.release()
        super.onDestroy()
    }

    private fun statusNotification(): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        return Notification.Builder(this, CH_STATUS).setSmallIcon(android.R.drawable.ic_popup_reminder)
            .setContentTitle("Kai is listening for alerts").setContentIntent(open)
            .setOngoing(true).setOnlyAlertOnce(true).build()
    }

    companion object {
        private const val CH_STATUS = "alerts_status"
        private const val CH_RECORD = "alerts_record"
        private const val STATUS_ID = 4101
        private const val RECORD_ID = 4102
        private const val CH_CALL = "kai_call"
        const val CALL_ID = 4103
        private const val PREFS = "kai_alerts"

        fun enabled(c: Context) = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("on", true)
        fun setEnabled(c: Context, on: Boolean) {
            c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("on", on).apply()
        }

        /** Start or stop to match the switch and the saved topic. Call from the app (visible) or the boot receiver. */
        fun sync(c: Context) {
            val i = Intent(c, AlertService::class.java)
            if (enabled(c) && TopicStore(c.filesDir, Vault()).load() != null) {
                try { c.startForegroundService(i) } catch (e: Exception) { /* not allowed right now; next app open retries */ }
            } else c.stopService(i)
        }

        /** After a new topic: restart so the stream uses it. */
        fun restart(c: Context) { c.stopService(Intent(c, AlertService::class.java)); sync(c) }

        private fun ensureChannels(c: Context) {
            val nm = c.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(CH_STATUS, "Alert listener", NotificationManager.IMPORTANCE_MIN)
                .apply { setSound(null, null); enableVibration(false); setShowBadge(false) })
            nm.createNotificationChannel(NotificationChannel(CH_RECORD, "Alert record", NotificationManager.IMPORTANCE_LOW)
                .apply { setSound(null, null); enableVibration(false) })
            // The ring sound comes from CallRinger on the alarm stream, so the channel itself stays silent.
            nm.createNotificationChannel(NotificationChannel(CH_CALL, "Kai calls", NotificationManager.IMPORTANCE_HIGH)
                .apply { setSound(null, null); enableVibration(false); lockscreenVisibility = Notification.VISIBILITY_PUBLIC })
        }
    }
}

/** Starts the listener after a reboot, when the switch is on and a topic is saved. */
class BootReceiver : android.content.BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) AlertService.sync(context)
    }
}
