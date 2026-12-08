package kai.phone

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.view.HapticFeedbackConstants
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import android.os.Handler
import android.os.Looper
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.ui.Alignment
import android.widget.Toast
import androidx.activity.compose.setContent
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricManager.Authenticators.DEVICE_CREDENTIAL
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import androidx.lifecycle.lifecycleScope
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import kai.protocol.PairPayload
import kai.protocol.PhoneClient
import kai.protocol.PairResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

class MainActivity : FragmentActivity() {
    private companion object { const val HOLD_MIN_MS = 300L }
    private val vault = Vault()
    private lateinit var store: AppStore
    private lateinit var phone: PhoneClient
    private lateinit var topics: TopicStore
    private var hasTopic by mutableStateOf(false)
    private var alertsOn by mutableStateOf(true)
    private val notifPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    private var paired by mutableStateOf(false)
    private var phoneFp by mutableStateOf("(locked)")
    private var macFp by mutableStateOf("")
    private var status by mutableStateOf("")
    private var pasteText by mutableStateOf("")
    private var commandText by mutableStateOf("")
    private var busy by mutableStateOf(false)
    private val inbox = mutableStateListOf<String>()
    /** The card the Mac is waiting on (WhatsApp, build plan, finished build). Only a tap on its buttons answers it. */
    private var cards by mutableStateOf<List<kai.protocol.ConfirmCard>>(emptyList())
    /** Ids he swiped away or answered. Saved on the phone, so a card the Mac sends again stays gone. */
    private var dismissed by mutableStateOf<List<String>>(emptyList())
    private val card: kai.protocol.ConfirmCard? get() = CardQueue.top(cards, dismissed.toSet())
    private val cardPrefs by lazy { getSharedPreferences("kai_cards", MODE_PRIVATE) }

    private fun dismissCard(id: String) {
        dismissed = CardQueue.dismiss(dismissed, id)
        cards = CardQueue.remove(cards, id)
        cardPrefs.edit().putString("dismissed", CardQueue.encode(dismissed)).apply()
    }
    private var cardSeq by mutableStateOf(0L)  // seq of our tap while its reply is pending; 0 = not tapped
    private var pollJob: Job? = null
    private var statusJob: Job? = null
    private var macSeen by mutableStateOf(MacSeen())
    /** True after he taps Ping, until the next pong shows in the Received list. Background pings stay quiet. */
    @Volatile private var manualPing = false
    private var clockNow by mutableStateOf(System.currentTimeMillis() / 1000)
    private val sessions = SessionsModel()
    private var onSessionsTab by mutableStateOf(false)
    private var homeScreen by mutableStateOf(HomeTab.HOME)
    /** True while the mic fills the session reply box instead of sending a command. */
    private var micForReply = false

    private var listening by mutableStateOf(false)
    private var partial by mutableStateOf("")
    private var level by mutableStateOf(0f)  // 0..1 live mic level for the bar
    private val levelStats = LevelStats()
    private var voiceNote by mutableStateOf("")
    private var speechIn: SpeechInput? = null
    private var speechOut: SpeechOutput? = null
    private var feedback: Feedback? = null
    /** True from the moment a command is sent until its reply arrives. */
    private var onIt by mutableStateOf(false)
    private var running by mutableStateOf<kai.protocol.RunningLine?>(null)  // the Mac's running-work line (U4)
    private var runningAt by mutableStateOf(0L)
    private val stillWorking = Runnable { if (onIt) speechOut?.speak("still working") }
    private val mainHandler = Handler(Looper.getMainLooper())
    private val micPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        // The finger is usually up by now, so do not start a recording nobody holds.
        if (granted) voiceNote = "Microphone on. Hold to talk."
        else voiceNote = "Microphone permission denied. Turn it on in Settings > Apps > Kai > Permissions, or type below."
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        FileLog.install(this)
        // No screenshots or recents thumbnails of Kai screens.
        // Screens hold pairing data, so block screenshots in release builds. Debug builds allow them.
        if (applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE == 0) {
            window.setFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE,
                android.view.WindowManager.LayoutParams.FLAG_SECURE)
        }
        store = AppStore(filesDir, vault)
        phone = PhoneClient(store)
        topics = TopicStore(filesDir, vault)
        hasTopic = topics.load() != null
        alertsOn = AlertService.enabled(this)
        if (android.os.Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            notifPermission.launch(Manifest.permission.POST_NOTIFICATIONS)  // for the "listening" icon and alert record
        }
        AlertService.sync(this)  // runs while the app is open and a topic is saved; needs no unlock
        paired = store.loadPair() != null
        speechIn = Voice.input(this)
        speechOut = Voice.output(this)
        feedback = Feedback(this)
        handleAnswerIntent(intent)
        setContent { KaiTheme { Surface(Modifier.fillMaxSize()) { if (!paired) PairScreen() else if (!onSessionsTab) Home() else SessionsTab() } } }
    }

    override fun onStart() {
        super.onStart()
        if (dismissed.isEmpty()) dismissed = CardQueue.decode(cardPrefs.getString("dismissed", null))
        Thread { try { phone.dropIdleConnections() } catch (e: Exception) { } }.start()
        lifecycleScope.launch {
            try {
                unlock()
                phoneFp = withContext(Dispatchers.IO) { phone.phoneFingerprint() }
                macFp = withContext(Dispatchers.IO) { phone.macFingerprint() } ?: ""
                if (paired) {
                    startPolling(); startStatusPings()
                    // Ask the Mac for the alert topic (sealed channel). A reply of "none" leaves "No alert topic yet".
                    try { withContext(Dispatchers.IO) { phone.sendMessage(mapOf("type" to "config"), 120) } } catch (e: Exception) { }
                }
            } catch (e: InvalidatedException) {
                // Android dropped the key (fingerprints changed). Old keys are unreadable: start over.
                withContext(Dispatchers.IO) { store.clear(); topics.clear(); vault.reset() }
                hasTopic = false
                AlertService.sync(this@MainActivity)  // no saved topic now, so the listener stops
                paired = false
                macFp = ""
                status = "Phone key was reset by Android. Run `agentic phone revoke` on the Mac, then pair again."
            } catch (e: Exception) {
                if (Errors.isCancel(e)) throw e
                status = "Locked: ${e.message}"
            }
        }
    }

    override fun onDestroy() {
        speechIn?.cancel()
        speechOut?.shutdown()
        mainHandler.removeCallbacks(stillWorking)
        mainHandler.removeCallbacks(micSafety)
        mainHandler.removeCallbacks(pendingTimeout)
        feedback?.release()
        super.onDestroy()
    }

    override fun onStop() {
        speechIn?.cancel()
        listening = false
        speechOut?.stop()
        sessions.close()  // stops the 3 s tail poll
        pollJob?.cancel()
        pollJob = null
        statusJob?.cancel()
        statusJob = null
        store.lock()
        phoneFp = "(locked)"
        super.onStop()
    }

    /** Needs a fresh fingerprint or PIN if the 60 s window has passed. */
    private suspend fun unlock() {
        try {
            vault.probe()
            return
        } catch (e: LockedException) { /* fall through to prompt */ }
        suspendCancellableCoroutine { cont ->
            val prompt = BiometricPrompt(this, ContextCompat.getMainExecutor(this),
                object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (cont.isActive) cont.resume(Unit)
                    }
                    override fun onAuthenticationError(errorCode: Int, errString: CharSequence) {
                        if (cont.isActive) cont.resumeWithException(Exception(errString.toString()))
                    }
                })
            prompt.authenticate(BiometricPrompt.PromptInfo.Builder()
                .setTitle("Unlock Kai")
                .setAllowedAuthenticators(BIOMETRIC_STRONG or DEVICE_CREDENTIAL)
                .build())
            cont.invokeOnCancellation { prompt.cancelAuthentication() }
        }
    }

    private fun startPolling() {
        if (pollJob?.isActive == true) return
        pollJob = lifecycleScope.launch(Dispatchers.IO) {
            status = "Listening"
            while (isActive) {
                try {
                    for (r in phone.poll(25)) {
                        if (r.type == "sessions_reply" || r.type == "tail_reply" || r.type == "say_reply" || r.type == "key_reply") {
                            withContext(Dispatchers.Main) { onSessionReply(r) }
                            continue
                        }
                        if (r.type == "progress") {  // the Mac's running line: shown on Home, never put in the log
                            val at = System.currentTimeMillis() / 1000
                            withContext(Dispatchers.Main) { running = r.running; runningAt = at }
                            continue
                        }
                        if (r.type == "config_reply") {
                            // The topic is a secret: saved encrypted, never put in status, inbox or logs.
                            val t = r.message["ntfy_topic"]?.takeIf { it.isJsonPrimitive }?.asString
                            if (AlertLogic.validTopic(t)) {
                                val changed = topics.save(t!!)
                                withContext(Dispatchers.Main) {
                                    hasTopic = true
                                    if (changed) AlertService.restart(this@MainActivity) else AlertService.sync(this@MainActivity)
                                }
                            }
                            continue
                        }
                        val line = when (r.type) {
                            "pong" -> {
                                val at = System.currentTimeMillis() / 1000
                                ListenOnly.state.update(r.listenOnly, at)
                                withContext(Dispatchers.Main) { macSeen = macSeen.copy(pongAt = at, idleSeconds = r.idleSeconds) }
                                "pong (signature ok)"
                            }
                            "reply" -> (if (r.ok) "Kai: " else "Kai (failed): ") + (r.text ?: "")
                            else -> "${r.type} (signature ok)"
                        }
                        withContext(Dispatchers.Main) {
                            // Background pongs only update the Mac line; the pong to his own Ping also shows here.
                            if (r.type != "pong" || manualPing) inbox.add(0, "#${r.seq} $line")
                            if (r.type == "pong" && manualPing) { manualPing = false; status = "Pong received. The Mac is awake." }
                            if (r.type == "reply") {
                                Latency.replyReceived(r.macTs)
                                onIt = false
                                mainHandler.removeCallbacks(stillWorking)
                                val c = r.card
                                if (c != null) { tapGuard.release(c.id); cards = CardQueue.add(cards, c, dismissed.toSet()); cardSeq = 0L; applyPendingAnswer(c) }  // the Mac shows it live again
                                else if (cardSeq != 0L && r.ack?.toLongOrNull() == cardSeq) {
                                    val tapped = card
                                    if (tapped != null) {
                                        if (!r.ok) tapGuard.release(tapped.id)
                                        dismissCard(tapped.id)
                                    }
                                    cardSeq = 0L
                                }
                                speechOut?.stop()  // drop a pending "still working"
                                val spoken = r.spoken  // Part 6: the Mac decides; null means an old Mac, use say
                                val fallback = r.say?.takeIf { it.isNotBlank() } ?: r.text ?: ""
                                when {
                                    spoken == null -> if (r.ok && r.quiet) feedback?.done() else speechOut?.speak(fallback)
                                    spoken.isNotBlank() -> speechOut?.speak(spoken)
                                    r.ok -> feedback?.done()  // empty and clean: a tone, no words
                                    else -> speechOut?.speak(fallback)  // never leave a failure silent
                                }
                            }
                        }
                    }
                } catch (e: Exception) {
                    if (Errors.isCancel(e)) throw e  // the poll was stopped on purpose: not an error
                    status = "Poll error: ${e.message}"
                    delay(5000)
                }
            }
        }
    }

    /** While the app is open: ask the Mac every minute if it is there. The ping dies in 30 s, so none waits for a sleeping Mac. */
    private fun startStatusPings() {
        if (statusJob?.isActive == true) return
        statusJob = lifecycleScope.launch(Dispatchers.IO) {
            while (isActive) {
                try {
                    phone.ping("status", MacStatus.PING_EXPIRES_S)
                    val at = System.currentTimeMillis() / 1000
                    withContext(Dispatchers.Main) { macSeen = macSeen.copy(pingAt = at) }
                } catch (e: Exception) { /* offline: the line turns to "no answer" by itself */ }
                repeat(MacStatus.PING_EVERY_S.toInt()) {
                    delay(1000)
                    withContext(Dispatchers.Main) { clockNow = System.currentTimeMillis() / 1000 }
                }
            }
        }
    }

    private fun doPair(text: String) {
        lifecycleScope.launch {
            busy = true
            try {
                val payload = PairPayload.parse(text)
                val res: PairResult = withContext(Dispatchers.IO) { phone.pair(payload) }
                phoneFp = res.phoneFingerprint
                macFp = res.macFingerprint
                status = "Paired. Compare the fingerprint with the Mac, then type yes there."
                paired = true
                startPolling()
                startStatusPings()
            } catch (e: Exception) {
                Errors.text("Pair failed", e)?.let { status = it }
            } finally { busy = false }
        }
    }

    private fun scan() {
        val opts = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
        GmsBarcodeScanning.getClient(this, opts).startScan()
            .addOnSuccessListener { it.rawValue?.let { raw -> pasteText = raw; doPair(raw) } }
            .addOnFailureListener { Toast.makeText(this, "Scan failed: ${it.message}", Toast.LENGTH_LONG).show() }
    }

    private fun doPing() {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                manualPing = true
                val seq = phone.ping("ping")
                status = "Ping #$seq sent. The pong arrives when the Mac is awake."
            } catch (e: Exception) { Errors.text("Ping failed", e)?.let { status = it } }
        }
    }

    /** Reply-box mic in the Sessions tab: still tap to start, tap to stop. */
    private fun onMicTap(forReply: Boolean = false) {
        if (!listening) micForReply = forReply
        if (listening) {
            stopListeningWithSafety()
            return
        }
        if (hasMicPermission()) startListening()
        else micPermission.launch(Manifest.permission.RECORD_AUDIO)
    }

    private fun hasMicPermission() =
        ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    private val micSafety = Runnable {
        if (listening) { speechIn?.cancel(); listening = false; partial = ""; voiceNote = "Heard nothing." }
    }

    /** `speechIn.stop()` makes the final text arrive through the listener. If the engine never answers, free the button after 5 s. */
    private fun stopListeningWithSafety() {
        speechIn?.stop()
        mainHandler.removeCallbacks(micSafety)
        mainHandler.postDelayed(micSafety, 5000)
    }

    private fun haptic(kind: Int) { window.decorView.performHapticFeedback(kind) }

    /** Block U6: a confirm click on send and approve, a reject buzz on deny and error. */
    private fun feel(h: AlertLogic.Haptic) =
        haptic(if (AlertLogic.isSoftHaptic(h)) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.REJECT)

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAnswerIntent(intent)
    }

    /** Approve or Deny pressed in the notification. Answers only a card already on screen, never an unseen one. */
    private fun handleAnswerIntent(intent: android.content.Intent?) {
        val answer = AlertLogic.answerFromExtra(intent?.getStringExtra(AlertLogic.EXTRA_ANSWER)) ?: return
        intent?.removeExtra(AlertLogic.EXTRA_ANSWER)  // a rotation or re-create must not answer twice
        if (card != null) { tapCard(answer); return }
        // Cold start: wait for the Mac to re-send the card. Never answer a card id the app has not received.
        pendingAnswer = AlertLogic.PendingAnswer(answer, android.os.SystemClock.elapsedRealtime())
        status = "Waiting for the card..."
        mainHandler.removeCallbacks(pendingTimeout)
        mainHandler.postDelayed(pendingTimeout, AlertLogic.ANSWER_WAIT_MS)
    }

    private var pendingAnswer: AlertLogic.PendingAnswer? = null
    private val pendingTimeout = Runnable {
        if (pendingAnswer != null) {
            pendingAnswer = null
            status = AlertLogic.NO_CARD_NOTE
            feel(AlertLogic.Haptic.ERROR)
        }
    }

    /** A card just arrived from the Mac: apply a waiting button press to it, once. */
    private fun applyPendingAnswer(arrived: kai.protocol.ConfirmCard) {
        val yes = AlertLogic.answerToApply(pendingAnswer, android.os.SystemClock.elapsedRealtime(), card?.id == arrived.id) ?: return
        pendingAnswer = null
        mainHandler.removeCallbacks(pendingTimeout)
        tapCard(yes)
    }

    private var pressStartMs = 0L
    private var pressActive = false

    /** Finger down on the big button: short tick, start listening. */
    private fun onMicDown() {
        if (listening) return
        haptic(HapticFeedbackConstants.KEYBOARD_TAP)
        micForReply = false
        mainHandler.removeCallbacks(micSafety)
        if (!hasMicPermission()) { micPermission.launch(Manifest.permission.RECORD_AUDIO); return }
        pressActive = true
        pressStartMs = System.currentTimeMillis()
        startListening()
    }

    /** Finger up: firm click. A press under 300 ms is a slip, so drop it. Otherwise send what was heard. */
    private fun onMicUp() {
        if (!pressActive) return
        pressActive = false
        if (System.currentTimeMillis() - pressStartMs < HOLD_MIN_MS) {
            speechIn?.cancel(); listening = false; partial = ""; voiceNote = "Hold to talk"
            return
        }
        haptic(HapticFeedbackConstants.CONFIRM)
        stopListeningWithSafety()
    }

    /** The touch was lost (slid away or stolen by the system): stop and send nothing. */
    private fun onMicCancel() {
        if (!pressActive) return
        pressActive = false
        speechIn?.cancel(); listening = false; partial = ""; voiceNote = "Cancelled"
    }

    private fun startListening() {
        speechOut?.stop()
        partial = ""
        voiceNote = ""
        listening = true
        level = 0f
        levelStats.reset()
        if (!micForReply) Voice.warmUp(this)  // load Piper now, while he talks, so the reply is not slowed by the load
        if (!micForReply) {  // Mac reads what plays while he talks; failure is harmless
            lifecycleScope.launch(Dispatchers.IO) { try { phone.listening() } catch (e: Exception) {} }
        }
        (speechIn as? AndroidSpeechInput)?.captureClips = !micForReply  // listen-only clips match Mac "heard" rows: commands only
        speechIn?.start(object : SpeechInput.Listener {
            override fun onPartial(text: String) { partial = text }
            override fun onLevel(rmsdB: Float) { level = VoiceLevel.fraction(rmsdB); levelStats.add(rmsdB) }
            override fun onAlternatives(alts: List<String>) { heardAlts = alts }
            override fun onFinal(text: String) {
                val speechEndMs = System.currentTimeMillis()
                listening = false
                level = 0f
                levelStats.logAndReset()
                partial = ""
                if (micForReply) {
                    // Fills the box only. The user taps Send.
                    sessions.replyText = (sessions.replyText + " " + text).trim().take(SessionMessages.MAX_TEXT_CHARS)
                } else {
                    feedback?.heard()  // before the send: instant, phone only
                    sendCommand(text, heardAlts, speechEndMs)
                }
                heardAlts = emptyList()
            }
            override fun onError(message: String) {
                listening = false
                level = 0f
                levelStats.logAndReset()
                partial = ""
                voiceNote = message
            }
        })
    }

    private val tapGuard = TapGuard()

    private fun tapCard(yes: Boolean, drop: Boolean = false) {
        val c = card ?: return
        if (drop && c.dropLabel == null) return  // only a reminder card has a third answer
        if (cardSeq != 0L) return
        when (tapGuard.check(c.id)) {
            TapGuard.Verdict.IGNORE -> return
            TapGuard.Verdict.ALREADY_SENT -> { status = "Already sent"; return }
            TapGuard.Verdict.SEND -> {}
        }
        cardSeq = -1L  // buttons off until the Mac answers
        feel(AlertLogic.hapticForCard(yes))
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val seq = if (drop) phone.confirmDrop(c.id) else phone.confirm(c.id, yes)
                tapGuard.sent(c.id)
                val said = if (drop) c.dropLabel else if (yes) c.yesLabel else c.noLabel
                withContext(Dispatchers.Main) { cardSeq = seq; inbox.add(0, "#$seq You: $said") }
            } catch (e: Exception) {
                // A cancelled tap is not an error and the card must stay tappable.
                withContext(NonCancellable + Dispatchers.Main) { cardSeq = 0L }
                if (Errors.isCancel(e)) throw e
                status = "Send failed: ${e.message}"
                withContext(NonCancellable + Dispatchers.Main) { feel(AlertLogic.Haptic.ERROR) }
            }
        }
    }

    private fun doCommand() {
        val text = commandText.trim()
        if (text.isEmpty()) return
        commandText = ""
        feel(AlertLogic.Haptic.SEND)
        sendCommand(text)
    }

    private var heardAlts: List<String> = emptyList()

    /** Time, date and battery questions: answer here, no Mac. Returns false on any failure so the Mac gets the command. */
    private fun answerLocally(text: String): Boolean {
        try {
            val t0 = System.nanoTime()
            if (LocalAnswer.kindOf(text) == null) return false
            val res = LocalAnswer.resolve(text, System.currentTimeMillis(), java.time.ZoneId.systemDefault(), batteryPercent()) ?: return false
            speechOut?.stop()
            speechOut?.speak(res.text)
            inbox.add(0, "You: $text")
            inbox.add(0, "Kai: ${res.text}")
            FileLog.line("KaiLocal", "answered kind=${res.kind.name.lowercase()} ms=${(System.nanoTime() - t0) / 1_000_000}")
            return true
        } catch (e: Exception) {
            return false
        }
    }

    private fun batteryPercent(): Int? {
        val i = registerReceiver(null, android.content.IntentFilter(android.content.Intent.ACTION_BATTERY_CHANGED)) ?: return null
        return LocalAnswer.batteryPct(
            i.getIntExtra(android.os.BatteryManager.EXTRA_LEVEL, -1),
            i.getIntExtra(android.os.BatteryManager.EXTRA_SCALE, -1),
        )
    }

    private fun sendCommand(raw: String, alts: List<String> = emptyList(), speechEndMs: Long = 0L) {
        val text = raw.trim().take(PhoneClient.MAX_COMMAND_CHARS)
        if (text.isEmpty()) return
        if (answerLocally(text)) return
        onIt = true
        mainHandler.removeCallbacks(stillWorking)
        mainHandler.postDelayed(stillWorking, 4000)
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val ts = buildMap { if (speechEndMs > 0) put("speech_end_ms", speechEndMs); put("send_ms", System.currentTimeMillis()) }
                val seq = phone.command(text, alts = alts, phoneTs = ts)
                withContext(Dispatchers.Main) { inbox.add(0, "#$seq You: $text") }
                status = "Sent. The reply arrives when the Mac is awake."
            } catch (e: Exception) {
                Errors.text("Send failed", e)?.let { status = it; withContext(NonCancellable + Dispatchers.Main) { feel(AlertLogic.Haptic.ERROR) } }
                withContext(NonCancellable) { withContext(Dispatchers.Main) { onIt = false; mainHandler.removeCallbacks(stillWorking) } }
            }
        }
    }

    // ---- Sessions tab ----

    private fun sendSession(msg: Map<String, Any?>, kind: String) {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val seq = phone.sendMessage(msg, SessionMessages.EXPIRES_IN_S)
                sessions.pending[seq] = kind
                launch {
                    delay(SessionMessages.REPLY_TIMEOUT_MS)
                    if (sessions.pending.remove(seq) != null) withContext(Dispatchers.Main) {
                        // Only the screen that asked shows the failure; a late timeout must not leak to the other one.
                        if ((kind == "sessions") != sessions.isOpen) setNote(kind, "Mac did not answer", true)
                    }
                }
            } catch (e: Exception) {
                Errors.text("Send failed", e)?.let { msgText -> withContext(Dispatchers.Main) { setNote(kind, msgText, true) } }
            }
        }
    }

    private fun setNote(kind: String, text: String, failed: Boolean) {
        when (kind) {
            "sessions" -> sessions.listNote = text
            "tail" -> sessions.tailNote = text
            else -> { sessions.sayNote = text; sessions.sayFailed = failed }
        }
    }

    private fun onSessionReply(r: kai.protocol.Received) {
        val kind = r.ack?.toLongOrNull()?.let { sessions.pending.remove(it) } ?: return
        val m = r.message
        val ok = SessionMessages.ok(m)
        // Any good reply proves the Mac answers, so drop an old failure note.
        if (ok && (sessions.listNote.startsWith("Mac did not answer") || sessions.listNote.startsWith("Send failed"))) sessions.listNote = ""
        if (ok && sessions.tailNote.startsWith("Mac did not answer")) sessions.tailNote = ""
        if (ok && sessions.sayNote.startsWith("Mac did not answer")) sessions.sayNote = ""
        when (kind) {
            "sessions" -> {
                sessions.rows = SessionMessages.parseSessions(m)
                sessions.listNote = if (!ok) "Mac refused: ${SessionMessages.text(m)}"
                    else if (sessions.rows.isEmpty()) "No Claude sessions found." else ""
            }
            "tail" -> if (!ok || (SessionMessages.paneOf(m) != null && SessionMessages.paneOf(m) == sessions.openPane) ||
                         (SessionMessages.sessionIdOf(m) != null && SessionMessages.sessionIdOf(m) == sessions.openSession)) {
                if (ok) { sessions.lines = TerminalLogic.snapshot(SessionMessages.parseLines(m)); sessions.chat = ChatLogic.fromReply(m); sessions.screenHash = SessionMessages.screenHashOf(m); sessions.tailNote = "" }
                else sessions.tailNote = "Mac refused: ${SessionMessages.text(m)}"
            }
            else -> if (ok) {
                        setNote("say", SessionMessages.text(m).ifEmpty { "sent" }, false)
                        if (kind == "key") sessionsPoll()   // show the screen after the key right away
                    }
                    else {
                        // The screen changed: the Mac re-sends it, so show the new one and tap again.
                        val h = SessionMessages.screenHashOf(m)
                        if (h.isNotEmpty() && SessionMessages.paneOf(m) == sessions.openPane) {
                            sessions.screenHash = h
                            sessionsPoll()   // fetch the fresh chat view; the user then taps again
                        }
                        setNote("say", "Mac refused: ${SessionMessages.text(m)}", true)
                    }
        }
    }

    private fun sessionsRefresh() { sessions.listNote = "Asking the Mac..."; sendSession(SessionMessages.sessions(), "sessions") }

    private fun sessionsPoll() {
        // One tail in flight at a time, so a slow Mac does not stack up requests.
        if (sessions.pending.containsValue("tail")) return
        val pane = sessions.openPane
        val sid = sessions.openSession
        if (pane != null) sendSession(SessionMessages.tail(pane, chat = true), "tail")
        else if (sid != null) sendSession(SessionMessages.tailSession(sid, chat = true), "tail")
    }

    private fun sessionSay(msg: Map<String, Any?>?) {
        if (msg == null) return
        sessions.sayNote = "Sending..."; sessions.sayFailed = false
        sendSession(msg, "say")
    }

    @androidx.compose.runtime.Composable
    private fun SessionsTab() {
        if (!sessions.isOpen) {
            SessionsListScreen(sessions, onRefresh = { sessionsRefresh() }, onBack = { onSessionsTab = false })
        } else {
            SessionDetailScreen(sessions, listening, partial, voiceNote,
                onPoll = { sessionsPoll() },
                onSendText = {
                    val pane = sessions.openPane
                    val msg = if (pane == null) null else SessionMessages.sayText(pane, sessions.replyText)
                    if (msg != null) { sessions.replyText = ""; sessionSay(msg) }
                },
                onShortcut = { name ->
                    sessions.openPane?.let { p -> PhoneKeys.message(p, name) }?.let { msg ->
                        sessions.sayNote = "Sending..."; sessions.sayFailed = false
                        sendSession(msg, "key")
                    }
                },
                onKey = { k -> sessions.openPane?.let { sessionSay(SessionMessages.sayKey(it, k, sessions.screenHash)) } },
                onMic = { onMicTap(forReply = true) },
                onBack = { speechIn?.cancel(); listening = false; sessions.close() })
        }
    }

    @androidx.compose.runtime.Composable
    private fun PairScreen() {
        Column(Modifier.fillMaxSize().systemBarsPadding().imePadding().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Pair with your Mac", style = MaterialTheme.typography.headlineSmall)
            Text("Phone fingerprint: $phoneFp")
            Button(onClick = { scan() }, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("Scan QR code") }
            OutlinedTextField(pasteText, { pasteText = it }, label = { Text("Or paste the pairing text") },
                modifier = Modifier.fillMaxWidth())
            OutlinedButton(onClick = { doPair(pasteText) }, enabled = !busy && pasteText.isNotBlank(),
                modifier = Modifier.fillMaxWidth()) { Text("Pair") }
            Text(status)
        }
    }

    @androidx.compose.runtime.Composable
    private fun Home() {
        when (homeScreen) {
            HomeTab.MORE -> MoreScreen(phoneFp, macFp, alertsOn, hasTopic, onAlerts = {
                alertsOn = it
                AlertService.setEnabled(this@MainActivity, it)
                AlertService.sync(this@MainActivity)
            }, onBack = { homeScreen = HomeTab.HOME })
            HomeTab.LOGS -> LogsScreen(inbox, onBack = { homeScreen = HomeTab.HOME })
            HomeTab.HOME -> HomeScreen(
                HomeState(macSeen, clockNow, card, cardSeq != 0L, listening, partial, level, onIt, voiceNote,
                    commandText, HomeLogic.lastReply(inbox), status,
                    moreCount = CardQueue.moreCount(cards, dismissed.toSet()),
                    runningLine = HomeLogic.runningText(running, runningAt, clockNow)),
                HomeActions(
                    onMicDown = { onMicDown() }, onMicUp = { onMicUp() }, onMicCancel = { onMicCancel() },
                    onCommandText = { commandText = it }, onSend = { doCommand() }, onPing = { doPing() },
                    onTapCard = { tapCard(it) }, onDropCard = { tapCard(false, drop = true) }, onDismissCard = { card?.let { dismissCard(it.id) } },
                    onLogs = { homeScreen = HomeTab.LOGS }, onSessions = { onSessionsTab = true },
                    onMore = { homeScreen = HomeTab.MORE }))
        }
    }
}
