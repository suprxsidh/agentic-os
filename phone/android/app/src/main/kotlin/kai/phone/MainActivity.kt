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
    private var card by mutableStateOf<kai.protocol.ConfirmCard?>(null)
    private var cardSeq by mutableStateOf(0L)  // seq of our tap while its reply is pending; 0 = not tapped
    private var pollJob: Job? = null
    private var statusJob: Job? = null
    private var macSeen by mutableStateOf(MacSeen())
    /** True after he taps Ping, until the next pong shows in the Received list. Background pings stay quiet. */
    @Volatile private var manualPing = false
    private var clockNow by mutableStateOf(System.currentTimeMillis() / 1000)
    private val sessions = SessionsModel()
    private var onSessionsTab by mutableStateOf(false)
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
    private val stillWorking = Runnable { if (onIt) speechOut?.speak("still working") }
    private val mainHandler = Handler(Looper.getMainLooper())
    private val micPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        // The finger is usually up by now, so do not start a recording nobody holds.
        if (granted) voiceNote = "Microphone on. Hold to talk."
        else voiceNote = "Microphone permission denied. Turn it on in Settings > Apps > Kai > Permissions, or type below."
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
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
        setContent { KaiTheme { Surface(Modifier.fillMaxSize()) { if (!paired) PairScreen() else if (!onSessionsTab) Home() else SessionsTab() } } }
    }

    override fun onStart() {
        super.onStart()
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
                                if (c != null) { tapGuard.release(c.id); card = c; cardSeq = 0L }  // the Mac shows it live again
                                else if (cardSeq != 0L && r.ack?.toLongOrNull() == cardSeq) {
                                    if (!r.ok) card?.let { tapGuard.release(it.id) }
                                    card = null; cardSeq = 0L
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

    private fun tapCard(yes: Boolean) {
        val c = card ?: return
        if (cardSeq != 0L) return
        when (tapGuard.check(c.id)) {
            TapGuard.Verdict.IGNORE -> return
            TapGuard.Verdict.ALREADY_SENT -> { status = "Already sent"; return }
            TapGuard.Verdict.SEND -> {}
        }
        cardSeq = -1L  // buttons off until the Mac answers
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val seq = phone.confirm(c.id, yes)
                tapGuard.sent(c.id)
                withContext(Dispatchers.Main) { cardSeq = seq; inbox.add(0, "#$seq You: " + if (yes) c.yesLabel else c.noLabel) }
            } catch (e: Exception) {
                // A cancelled tap is not an error and the card must stay tappable.
                withContext(NonCancellable + Dispatchers.Main) { cardSeq = 0L }
                if (Errors.isCancel(e)) throw e
                status = "Send failed: ${e.message}"
            }
        }
    }

    private fun doCommand() {
        val text = commandText.trim()
        if (text.isEmpty()) return
        commandText = ""
        sendCommand(text)
    }

    private var heardAlts: List<String> = emptyList()

    private fun sendCommand(raw: String, alts: List<String> = emptyList(), speechEndMs: Long = 0L) {
        val text = raw.trim().take(PhoneClient.MAX_COMMAND_CHARS)
        if (text.isEmpty()) return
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
                Errors.text("Send failed", e)?.let { status = it }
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
                if (ok) { sessions.lines = SessionMessages.parseLines(m); sessions.screenHash = SessionMessages.screenHashOf(m); sessions.tailNote = "" }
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
                            sessions.lines = SessionMessages.parseLines(m); sessions.screenHash = h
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
        if (pane != null) sendSession(SessionMessages.tail(pane), "tail")
        else if (sid != null) sendSession(SessionMessages.tailSession(sid), "tail")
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
        Column(Modifier.fillMaxSize().systemBarsPadding().padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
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
        Column(Modifier.fillMaxSize().systemBarsPadding().padding(16.dp)) {
            Text("Kai", style = MaterialTheme.typography.headlineSmall)
            Text("Phone fingerprint: $phoneFp")
            if (macFp.isNotEmpty()) Text("Mac fingerprint: $macFp")
            Text(MacStatus.line(macSeen, clockNow))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween) {
                Column(Modifier.weight(1f)) {
                    Text(if (alertsOn) "Alerts on" else "Alerts off")
                    if (!hasTopic) Text("No alert topic yet", color = Night.TextDim,
                        style = MaterialTheme.typography.bodySmall)
                }
                androidx.compose.material3.Switch(checked = alertsOn, onCheckedChange = {
                    alertsOn = it
                    AlertService.setEnabled(this@MainActivity, it)
                    AlertService.sync(this@MainActivity)
                })
            }
            Spacer(Modifier.height(8.dp))
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                val bg = if (listening) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceVariant
                val fg = if (listening) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.primary
                Box(Modifier.size(144.dp).clip(CircleShape).background(bg)
                    .pointerInput(Unit) {
                        awaitEachGesture {
                            awaitFirstDown()
                            onMicDown()
                            val up = waitForUpOrCancellation()
                            if (up != null) onMicUp() else onMicCancel()
                        }
                    }, contentAlignment = Alignment.Center) {
                    Text(if (listening) "Listening... release to send" else "Hold to talk", color = fg,
                        textAlign = androidx.compose.ui.text.style.TextAlign.Center, modifier = Modifier.padding(16.dp))
                }
            }
            if (listening) {
                androidx.compose.material3.LinearProgressIndicator(
                    progress = { level },
                    modifier = Modifier.fillMaxWidth().height(6.dp).padding(top = 4.dp))
            }
            Text(if (listening && partial.isEmpty()) "Listening..." else partial,
                modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
            card?.let { c ->
                Column(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
                    Text(c.title, style = MaterialTheme.typography.titleMedium)
                    Text(c.text, modifier = Modifier.padding(vertical = 4.dp))
                    if (c.hasButtons) {
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Button(onClick = { tapCard(true) }, enabled = cardSeq == 0L) { Text(c.yesLabel) }
                            OutlinedButton(onClick = { tapCard(false) }, enabled = cardSeq == 0L) { Text(c.noLabel) }
                        }
                        if (cardSeq != 0L) Text("Waiting for the Mac...")
                    } else {
                        OutlinedButton(onClick = { card = null }) { Text("Dismiss") }
                    }
                }
            }
            if (onIt) Text("On it", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(bottom = 4.dp))
            if (voiceNote.isNotEmpty()) Text(voiceNote, color = MaterialTheme.colorScheme.error)
            OutlinedTextField(commandText, { commandText = it.take(PhoneClient.MAX_COMMAND_CHARS) },
                label = { Text("Or type (for example: volume 30)") }, modifier = Modifier.fillMaxWidth(),
                singleLine = true)
            Button(onClick = { doCommand() }, enabled = commandText.isNotBlank(),
                modifier = Modifier.fillMaxWidth()) { Text("Send to Kai") }
            OutlinedButton(onClick = { doPing() }, modifier = Modifier.fillMaxWidth()) { Text("Ping") }
            OutlinedButton(onClick = { onSessionsTab = true }, modifier = Modifier.fillMaxWidth()) { Text("Sessions") }
            Text(status, modifier = Modifier.padding(vertical = 8.dp))
            Text("Received", style = MaterialTheme.typography.titleMedium)
            LazyColumn { items(inbox) { Text(it, modifier = Modifier.padding(vertical = 4.dp)) } }
        }
    }
}
