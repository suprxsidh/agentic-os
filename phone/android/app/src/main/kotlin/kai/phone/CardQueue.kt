package kai.phone

import kai.protocol.ConfirmCard

/** Pure rules for the update cards on the home screen (block U3). */
object CardQueue {
    const val KEEP_DISMISSED = 200

    /** New card goes first. A card with the same id replaces the old one. A dismissed id never comes back. */
    fun add(cards: List<ConfirmCard>, card: ConfirmCard, dismissed: Set<String>): List<ConfirmCard> {
        if (card.id in dismissed) return cards
        return listOf(card) + cards.filter { it.id != card.id }
    }

    fun remove(cards: List<ConfirmCard>, id: String): List<ConfirmCard> = cards.filter { it.id != id }

    fun visible(cards: List<ConfirmCard>, dismissed: Set<String>): List<ConfirmCard> =
        cards.filter { it.id !in dismissed }

    /** The newest visible card, or null. */
    fun top(cards: List<ConfirmCard>, dismissed: Set<String>): ConfirmCard? = visible(cards, dismissed).firstOrNull()

    /** How many more cards wait behind the top one. */
    fun moreCount(cards: List<ConfirmCard>, dismissed: Set<String>): Int =
        (visible(cards, dismissed).size - 1).coerceAtLeast(0)

    fun moreLabel(n: Int): String? = if (n > 0) "+$n more" else null

    /** Dismissed ids, oldest first, cut to the newest KEEP_DISMISSED. */
    fun dismiss(dismissed: List<String>, id: String): List<String> {
        if (id in dismissed) return dismissed
        return (dismissed + id).takeLast(KEEP_DISMISSED)
    }

    fun encode(dismissed: List<String>): String = dismissed.joinToString("\n")

    fun decode(raw: String?): List<String> =
        raw.orEmpty().split("\n").map { it.trim() }.filter { it.isNotEmpty() }.takeLast(KEEP_DISMISSED)

    /** A horizontal drag this long (in px) counts as a swipe away. */
    fun isSwipe(totalDragPx: Float, thresholdPx: Float): Boolean = kotlin.math.abs(totalDragPx) >= thresholdPx
}
