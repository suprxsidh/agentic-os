package kai.phone

/** What a card swipe does. UNDO_OPEN: dismissed, undo bar still showing. */
enum class SwipeAction { SPRING_BACK, DISMISS, UNDO_OPEN, UNDO_WINDOW_OVER }

object SwipeRule {
    /** A swipe shorter than this share of the card width springs back. */
    const val DISMISS_FRACTION = 1f / 3f
    const val SLIDE_MS = 200L
    const val UNDO_WINDOW_MS = 5000L

    /**
     * dragPx: how far the card was dragged (either direction). cardWidthPx: card width.
     * sinceDismissMs: null while the finger is on the card, else the time since it was dismissed.
     */
    fun action(dragPx: Float, cardWidthPx: Float, sinceDismissMs: Long?): SwipeAction {
        if (sinceDismissMs != null) {
            return if (sinceDismissMs >= UNDO_WINDOW_MS) SwipeAction.UNDO_WINDOW_OVER else SwipeAction.UNDO_OPEN
        }
        if (cardWidthPx <= 0f) return SwipeAction.SPRING_BACK
        return if (kotlin.math.abs(dragPx) >= cardWidthPx * DISMISS_FRACTION) SwipeAction.DISMISS else SwipeAction.SPRING_BACK
    }
}
