package kai.phone

import android.app.NotificationManager
import android.content.Context
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/**
 * Process-wide call-ring state and the ring sound. One ring at a time. The ring plays on the ALARM stream,
 * which passes most Do Not Disturb settings. Main thread only. B5 reads [lastOutcome] to tell the Mac.
 */
object CallRinger {
    private val main = Handler(Looper.getMainLooper())
    private var ring: CallLogic.Ring? = null
    private var tone: android.media.Ringtone? = null
    @Volatile var lastOutcome: CallLogic.Outcome? = null
        private set
    private val expire = Runnable { finish(null, CallLogic.Outcome.MISSED) }
    private var onMissed: (() -> Unit)? = null

    fun current(): CallLogic.Ring? = ring

    /** Starts a ring if none is open. [missed] runs once if the 30 s pass unanswered. */
    fun start(c: Context, missed: () -> Unit): Boolean {
        val now = System.currentTimeMillis()
        if (!CallLogic.shouldStartRing(ring, now)) return false
        ring = CallLogic.Ring(now)
        lastOutcome = null
        onMissed = missed
        playTone(c.applicationContext)
        main.removeCallbacks(expire)
        main.postDelayed(expire, CallLogic.RING_MS)
        return true
    }

    /** Ends the ring with [o]. Stops the sound. Runs the missed hook only for a miss. */
    fun finish(c: Context?, o: CallLogic.Outcome) {
        val r = ring ?: return
        main.removeCallbacks(expire)
        r.finish(o, System.currentTimeMillis())
        val result = r.outcome ?: o
        lastOutcome = result
        stopTone()
        ring = null
        if (result == CallLogic.Outcome.MISSED) onMissed?.invoke()
        onMissed = null
    }

    private fun playTone(app: Context) {
        try {
            val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)
            val t = RingtoneManager.getRingtone(app, uri) ?: return
            t.audioAttributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
            t.isLooping = true
            t.play()
            tone = t
        } catch (e: Exception) { /* the full-screen ring still shows */ }
    }

    private fun stopTone() {
        try { tone?.stop() } catch (e: Exception) { }
        tone = null
    }
}

/**
 * The call-style ring screen. Opens over the lock screen from the full-screen intent of the "Kai is calling"
 * notification. Answer and Decline end the ring. The 30 s timeout is owned by [CallRinger], not this screen.
 * The talk loop starts in block B5: Answer here only ends the ring and records the outcome.
 */
class CallActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setShowWhenLocked(true); setTurnScreenOn(true)  // minSdk is 30, so no version check
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent {
            KaiTheme {
                Surface(Modifier.fillMaxSize(), color = Night.Background) {
                    if (talking) TalkScreen(talkStatus, talkLine, onRed = { redButton() }) else
                    RingScreen(
                        onAnswer = { answer() },
                        onDecline = { end(CallLogic.Outcome.DECLINED) },
                        open = { CallRinger.current()?.open(System.currentTimeMillis()) == true },
                        onClosed = { if (!talking) finishAndRemoveTask() },
                    )
                }
            }
        }
    }

    // ---- talk loop (block B5). The Mac decides every line; CallTalk.Machine only maps words to messages. ----
    private var talking by mutableStateOf(false)
    private var talkStatus by mutableStateOf("Connecting")
    private var talkLine by mutableStateOf("")
    private val machine = CallTalk.Machine { System.currentTimeMillis() }
    private var talkJob: Job? = null
    private var speechIn: SpeechInput? = null
    private var speechOut: SpeechOutput? = null
    private var hungUp = false

    private fun answer() {
        talking = true
        CallRinger.finish(this, CallLogic.Outcome.ANSWERED)
        getSystemService(NotificationManager::class.java).cancel(AlertService.CALL_ID)
        speechIn = Voice.input(this)
        speechOut = Voice.output(this)
        Voice.warmUp(this)
        talkJob = lifecycleScope.launch { talkLoop(machine.start()) }
    }

    /** Runs acts until the call ends. Each Send waits for its own call_reply (matched by ack). */
    private suspend fun talkLoop(first: CallTalk.Act) {
        var act = first
        while (true) {
            act = when (val a = act) {
                is CallTalk.Act.Send -> {
                    talkStatus = "Kai is thinking"
                    val r = withContext(Dispatchers.IO) { CallLink.exchange(this@CallActivity, a.msg) }
                    if (r == null) machine.onNoReply()
                    else machine.onReply(r.say, r.end, r.call)
                }
                is CallTalk.Act.Say -> {
                    talkStatus = "Kai is speaking"
                    if (a.text.isNotEmpty()) { talkLine = a.text; speak(a.text) }
                    talkStatus = "Listening"
                    machine.onHeard(if (a.listenAfter) listen() else null)
                }
                is CallTalk.Act.HangUp -> { hangUp(a); return }
            }
        }
    }

    private suspend fun speak(text: String) {
        val out = speechOut ?: return
        withTimeoutOrNull(30_000L) {
            suspendCancellableCoroutine<Unit> { c -> out.speak(text) { if (c.isActive) c.resume(Unit) } }
        }
    }

    /** Opens the mic. Stops on the engine's own end of speech (about 1.5 s of silence). 20 s of nothing gives null. */
    private suspend fun listen(): String? {
        val input = speechIn ?: return null
        if (androidx.core.content.ContextCompat.checkSelfPermission(this, android.Manifest.permission.RECORD_AUDIO)
            != android.content.pm.PackageManager.PERMISSION_GRANTED) { delay(2_000L); return null }
        val heard = withTimeoutOrNull(CallTalk.SILENCE_MS) {
            suspendCancellableCoroutine<String?> { c ->
                input.start(object : SpeechInput.Listener {
                    override fun onPartial(text: String) {}
                    override fun onFinal(text: String) { if (c.isActive) c.resume(text) }
                    override fun onError(message: String) { if (c.isActive) c.resume(null) }
                })
                c.invokeOnCancellation { try { input.cancel() } catch (e: Exception) { } }
            }
        }
        try { input.cancel() } catch (e: Exception) { }
        return heard
    }

    private suspend fun hangUp(a: CallTalk.Act.HangUp) {
        if (hungUp) return
        hungUp = true
        talkStatus = "Ending"
        a.say?.let { talkLine = it; speak(it) }
        a.result?.let { CallLink.sendOutcome(this, machine.callId, it) }
        finishAndRemoveTask()
    }

    private fun redButton() {
        talkJob?.cancel()
        speechOut?.stop()
        try { speechIn?.cancel() } catch (e: Exception) { }
        talkJob = lifecycleScope.launch { talkLoop(machine.onRedButton()) }
    }

    override fun onDestroy() {
        // The app closed mid-call: tell the Mac once so it can drop the session and let the Mac sleep.
        if (talking && !hungUp && !machine.done) {
            hungUp = true
            CallLink.sendOutcome(this, machine.callId, CallTalk.RESULT_ENDED)
        }
        try { speechIn?.cancel() } catch (e: Exception) { }
        speechOut?.stop()
        super.onDestroy()
    }

    private fun end(o: CallLogic.Outcome) {
        CallRinger.finish(this, o)
        if (o == CallLogic.Outcome.DECLINED) CallLink.sendOutcome(this, "", CallTalk.RESULT_DECLINED)
        getSystemService(NotificationManager::class.java).cancel(AlertService.CALL_ID)
        finishAndRemoveTask()
    }
}

@Composable
private fun RingScreen(onAnswer: () -> Unit, onDecline: () -> Unit, open: () -> Boolean, onClosed: () -> Unit) {
    var tick by remember { mutableStateOf(0) }
    LaunchedEffect(Unit) {
        while (open()) { delay(500); tick++ }
        onClosed()  // the ring ended (missed or answered elsewhere): close the screen
    }
    Column(
        Modifier.fillMaxSize().padding(horizontal = 32.dp, vertical = 72.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Kai", color = Night.Text, fontSize = 40.sp, textAlign = TextAlign.Center)
            Spacer(Modifier.height(8.dp))
            Text(CallLogic.RING_TITLE, color = Night.TextDim, fontSize = 18.sp)
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
            RingButton("Decline", Night.Warn, onDecline)
            RingButton("Answer", Night.Accent, onAnswer)
        }
    }
}

@Composable
private fun RingButton(label: String, color: Color, onClick: () -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.size(84.dp).clip(CircleShape).background(color).clickable(onClick = onClick),
            contentAlignment = Alignment.Center,
        ) { Text(label.take(1), color = Night.Background, fontSize = 28.sp) }
        Spacer(Modifier.height(10.dp))
        Text(label, color = Night.Text, fontSize = 16.sp)
    }
}
