package kai.phone

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Answers three exact questions on the phone (time, date, battery) with no trip to the Mac.
 * Pure Kotlin. Whole-phrase match only: anything else returns null and goes to the Mac.
 * Extra phrases need the owner's yes (spec 2026-11-30-phone-local-answers).
 */
object LocalAnswer {
    enum class Kind { TIME, DATE, BATTERY }

    data class Result(val kind: Kind, val text: String)

    private const val MAX_WORDS = 6

    private val PHRASES: Map<String, Kind> = buildMap {
        for (p in listOf(
            "time", "what time is it", "what time it", "whats time", "whats the time",
            "current time", "the current time", "tell me the time", "tell me time",
        )) put(p, Kind.TIME)
        for (p in listOf(
            "date", "whats the date", "whats date", "what is the date", "what day is it",
            "what day it", "todays date", "what is today",
        )) put(p, Kind.DATE)
        for (p in listOf(
            "battery", "battery level", "how much battery", "whats my battery",
        )) put(p, Kind.BATTERY)
    }

    /** Lowercase, trim, drop punctuation (apostrophes vanish: "what's" is "whats"), collapse spaces. */
    fun normalize(text: String): String {
        val sb = StringBuilder()
        for (ch in text.lowercase(Locale.ROOT)) {
            when {
                ch == '\'' || ch == '’' || ch == '‘' || ch == '`' -> {}
                ch.isLetterOrDigit() -> sb.append(ch)
                else -> sb.append(' ')
            }
        }
        return sb.toString().trim().replace(Regex("\\s+"), " ")
    }

    /** Which local question this text is, or null. */
    fun kindOf(text: String): Kind? {
        val n = normalize(text)
        if (n.isEmpty() || n.split(' ').size > MAX_WORDS) return null
        return PHRASES[n]
    }

    /** Level and scale from the sticky battery intent to a percent, or null when unusable. */
    fun batteryPct(level: Int, scale: Int): Int? {
        if (level < 0 || scale <= 0) return null
        val pct = (level * 100.0 / scale).toInt()
        return if (pct in 0..100) pct else null
    }

    fun resolve(text: String, nowMs: Long, zone: ZoneId, batteryPct: Int?): Result? {
        val kind = kindOf(text) ?: return null
        val at = Instant.ofEpochMilli(nowMs).atZone(zone)
        return when (kind) {
            Kind.TIME -> Result(kind, "It is ${at.format(DateTimeFormatter.ofPattern("h:mm a", Locale.US))}.")
            Kind.DATE -> Result(kind, "${at.format(DateTimeFormatter.ofPattern("EEEE, d MMMM", Locale.US))}.")
            Kind.BATTERY -> batteryPct?.takeIf { it in 0..100 }?.let { Result(kind, "Battery is $it percent.") }
        }
    }

    fun answer(text: String, nowMs: Long, zone: ZoneId, batteryPct: Int?): String? =
        resolve(text, nowMs, zone, batteryPct)?.text
}
