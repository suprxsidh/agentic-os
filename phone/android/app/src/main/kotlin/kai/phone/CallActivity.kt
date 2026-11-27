package kai.phone

import android.app.NotificationManager
import android.content.Context
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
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
        if (Build.VERSION.SDK_INT >= 27) {
            setShowWhenLocked(true); setTurnScreenOn(true)
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON)
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent {
            KaiTheme {
                Surface(Modifier.fillMaxSize(), color = Night.Background) {
                    RingScreen(
                        onAnswer = { end(CallLogic.Outcome.ANSWERED) },
                        onDecline = { end(CallLogic.Outcome.DECLINED) },
                        open = { CallRinger.current()?.open(System.currentTimeMillis()) == true },
                        onClosed = { finishAndRemoveTask() },
                    )
                }
            }
        }
    }

    private fun end(o: CallLogic.Outcome) {
        CallRinger.finish(this, o)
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
