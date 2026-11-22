package kai.phone

import android.content.Context
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.VibrationEffect
import android.os.Vibrator

/** Short soft tones and a light buzz. Runs on the phone only, no Mac needed. */
class Feedback(context: Context) {
    private val tone: ToneGenerator? = try { ToneGenerator(AudioManager.STREAM_MUSIC, 35) } catch (e: Exception) { null }
    private val vibrator: Vibrator? = try { context.getSystemService(Vibrator::class.java) } catch (e: Exception) { null }

    /** Speech ended and the text is being sent: one short tone and a light buzz. */
    fun heard() {
        try { tone?.startTone(ToneGenerator.TONE_PROP_BEEP, 90) } catch (e: Exception) { /* no sound is fine */ }
        try { vibrator?.vibrate(VibrationEffect.createOneShot(25, 60)) } catch (e: Exception) { /* no buzz is fine */ }
    }

    /** The Mac finished a simple action: a second, higher short tone, no speech. */
    fun done() {
        try { tone?.startTone(ToneGenerator.TONE_PROP_ACK, 120) } catch (e: Exception) { /* no sound is fine */ }
    }

    fun release() { try { tone?.release() } catch (e: Exception) { } }
}
