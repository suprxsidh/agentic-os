package kai.phone

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.os.Handler
import android.os.Looper
import kotlin.math.PI
import kotlin.math.sin

/**
 * Plays one alert on the MEDIA stream, so a phone on silent still sounds: duck other audio, lift media volume
 * to at least 50% (restored afterwards), a short chime, then the alert text through Voice.output(media = true).
 * Main thread only.
 */
class AlertPlayer(context: Context) {
    private val app = context.applicationContext
    private val am = app.getSystemService(AudioManager::class.java)
    private val main = Handler(Looper.getMainLooper())
    private val attrs = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
    private var speech: SpeechOutput? = null
    private var focus: AudioFocusRequest? = null
    private var original = -1      // the user's volume before we lifted it; -1 = not lifted
    private var raisedTo = -1
    private var pendingSpeak: Runnable? = null
    private val finish = Runnable { restore() }

    fun play(text: String) {
        main.removeCallbacks(finish)
        pendingSpeak?.let { main.removeCallbacks(it) }
        val req = focus ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(attrs).build().also { focus = it }
        am.requestAudioFocus(req)
        raise()
        chime()
        val say = Runnable {
            val out = speech ?: Voice.output(app, media = true).also { speech = it }
            out.speak(text)
        }
        pendingSpeak = say
        main.postDelayed(say, CHIME_MS + 100)
        // The speech engine reports no end, so wait a fixed time: chime, model load, and a short fixed phrase.
        main.postDelayed(finish, CHIME_MS + SPEECH_BUDGET_MS)
    }

    private fun raise() {
        val cur = am.getStreamVolume(AudioManager.STREAM_MUSIC)
        if (original < 0) original = cur  // a second alert keeps the first original
        val up = AlertLogic.raisedVolume(cur, am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)) ?: return
        am.setStreamVolume(AudioManager.STREAM_MUSIC, up, 0)
        raisedTo = up
    }

    private fun restore() {
        if (original >= 0 && raisedTo >= 0) {
            val back = AlertLogic.restoreVolume(original, raisedTo, am.getStreamVolume(AudioManager.STREAM_MUSIC))
            if (back != null) am.setStreamVolume(AudioManager.STREAM_MUSIC, back, 0)
        }
        original = -1; raisedTo = -1
        focus?.let { am.abandonAudioFocusRequest(it) }
        speech?.stop()
    }

    /** Two soft notes (A5 then E6), about 0.7 s, on the media stream. */
    private fun chime() {
        try {
            val rate = 22050
            val note = rate * 35 / 100
            val pcm = ShortArray(note * 2)
            for ((n, f) in listOf(880.0, 1318.5).withIndex()) {
                for (i in 0 until note) {
                    val env = 1.0 - i.toDouble() / note
                    pcm[n * note + i] = (sin(2 * PI * f * i / rate) * env * 0.8 * Short.MAX_VALUE).toInt().toShort()
                }
            }
            val t = AudioTrack.Builder().setAudioAttributes(attrs)
                .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setBufferSizeInBytes(pcm.size * 2).setTransferMode(AudioTrack.MODE_STATIC).build()
            t.write(pcm, 0, pcm.size)
            t.setNotificationMarkerPosition(pcm.size)
            t.setPlaybackPositionUpdateListener(object : AudioTrack.OnPlaybackPositionUpdateListener {
                override fun onMarkerReached(track: AudioTrack) { track.release() }
                override fun onPeriodicNotification(track: AudioTrack) {}
            }, main)
            t.play()
        } catch (e: Exception) { /* no chime is fine: the words still play */ }
    }

    fun release() {
        main.removeCallbacks(finish)
        pendingSpeak?.let { main.removeCallbacks(it) }
        restore()
        speech?.shutdown(); speech = null
    }

    private companion object {
        const val CHIME_MS = 700L
        const val SPEECH_BUDGET_MS = 8000L
    }
}
