package kai.phone

import java.util.concurrent.CancellationException

/** Error text for the screen. A cancelled coroutine ("StandaloneCoroutine was cancelled") is not an error. */
object Errors {
    fun isCancel(e: Throwable): Boolean = e is CancellationException

    /** The line to show for `e`, or null when it must stay silent (a cancellation). */
    fun text(prefix: String, e: Throwable): String? =
        if (isCancel(e)) null else "$prefix: ${e.message ?: e.javaClass.simpleName}"
}

/** One signed tap per card id. A second tap on a card already sent is ignored; "Already sent" shows once. */
class TapGuard {
    enum class Verdict { SEND, ALREADY_SENT, IGNORE }

    private val sent = HashSet<String>()
    private val told = HashSet<String>()

    @Synchronized fun check(id: String): Verdict = when {
        id !in sent -> Verdict.SEND
        told.add(id) -> Verdict.ALREADY_SENT
        else -> Verdict.IGNORE
    }

    @Synchronized fun sent(id: String) { sent.add(id) }

    /** The Mac sent the card again or refused the tap: the card is live, so it may be tapped again. */
    @Synchronized fun release(id: String) { sent.remove(id); told.remove(id) }
}
