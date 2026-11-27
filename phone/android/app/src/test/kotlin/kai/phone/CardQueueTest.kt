package kai.phone

import kai.protocol.ConfirmCard
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CardQueueTest {
    private fun card(id: String) = ConfirmCard("proj", "text $id", id, "build_ready")

    @Test fun newestCardIsOnTop() {
        val l = CardQueue.add(CardQueue.add(emptyList(), card("a"), emptySet()), card("b"), emptySet())
        assertEquals("b", CardQueue.top(l, emptySet())?.id)
        assertEquals(1, CardQueue.moreCount(l, emptySet()))
        assertEquals("+1 more", CardQueue.moreLabel(1))
        assertNull(CardQueue.moreLabel(0))
    }

    @Test fun sameIdReplacesNotDoubles() {
        val l = CardQueue.add(CardQueue.add(emptyList(), card("a"), emptySet()), card("a"), emptySet())
        assertEquals(1, l.size)
        assertEquals(0, CardQueue.moreCount(l, emptySet()))
    }

    @Test fun dismissedCardNeverComesBack() {
        val l = CardQueue.add(emptyList(), card("a"), setOf("a"))
        assertTrue(l.isEmpty())
        val both = listOf(card("b"), card("a"))
        assertEquals("b", CardQueue.top(both, setOf("a"))?.id)
        assertEquals(0, CardQueue.moreCount(both, setOf("a")))
        assertNull(CardQueue.top(both, setOf("a", "b")))
    }

    @Test fun removeDropsOneCard() {
        assertEquals(listOf("b"), CardQueue.remove(listOf(card("a"), card("b")), "a").map { it.id })
    }

    @Test fun dismissedListSavesAndLoads() {
        val d = CardQueue.dismiss(CardQueue.dismiss(emptyList(), "a"), "b")
        assertEquals(listOf("a", "b"), CardQueue.decode(CardQueue.encode(d)))
        assertEquals(d, CardQueue.dismiss(d, "a"))
        assertEquals(emptyList<String>(), CardQueue.decode(null))
        assertEquals(emptyList<String>(), CardQueue.decode(""))
    }

    @Test fun dismissedListKeepsNewest() {
        var d = emptyList<String>()
        for (i in 1..(CardQueue.KEEP_DISMISSED + 5)) d = CardQueue.dismiss(d, "id$i")
        assertEquals(CardQueue.KEEP_DISMISSED, d.size)
        assertEquals("id${CardQueue.KEEP_DISMISSED + 5}", d.last())
        assertFalse("id1" in d)
    }

    @Test fun swipeNeedsALongDrag() {
        assertTrue(CardQueue.isSwipe(-200f, 120f))
        assertTrue(CardQueue.isSwipe(200f, 120f))
        assertFalse(CardQueue.isSwipe(50f, 120f))
    }
}
