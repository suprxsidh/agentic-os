package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class HomeLogicTest {
    private fun card(kind: String) = kai.protocol.ConfirmCard("t", "text", "abcd", kind)

    @Test fun reminderCardShowsThreeButtons() {
        assertEquals(listOf("Done", "Snooze", "Not needed"), HomeLogic.cardButtonLabels(card("nudge")))
        assertEquals(listOf("Done", "Snooze", "Not needed"), HomeLogic.cardButtonLabels(card("nudge_overdue")))
    }

    @Test fun otherCardsKeepTwoButtons() {
        assertEquals(listOf("Send", "Cancel"), HomeLogic.cardButtonLabels(card("whatsapp")))
        assertEquals(listOf("Start", "Drop"), HomeLogic.cardButtonLabels(card("build_start")))
    }

    private val running = kai.protocol.RunningLine("fix it", "Code", 2, 6, 4, 3)

    @Test fun runningTextShowsLabelAndStage() =
        assertEquals("fix it: Code, about 3 min left", HomeLogic.runningText(running, 1000, 1060))

    @Test fun runningTextWithoutLabelHasNoColon() =
        assertEquals("Plan", HomeLogic.runningText(kai.protocol.RunningLine("", "Plan", 0, 0, 0, null), 1000, 1000))

    @Test fun runningTextHiddenWhenStale() =
        assertNull(HomeLogic.runningText(running, 1000, 1000 + HomeLogic.RUNNING_STALE_S + 1))

    @Test fun runningTextHiddenWhenNoJob() = assertNull(HomeLogic.runningText(null, 1000, 1001))

    @Test fun awakeAfterPong() = assertEquals(MacDot.AWAKE, HomeLogic.dot(MacSeen(100, 105, 5), 110))

    @Test fun queuedBeforeAnyPong() = assertEquals(MacDot.QUEUED, HomeLogic.dot(MacSeen(100, 0, null), 105))

    @Test fun queuedNeverSeenUntilWaitEnds() = assertEquals(MacDot.ASLEEP, HomeLogic.dot(MacSeen(100, 0, null), 125))

    @Test fun shortWaitKeepsAwake() = assertEquals(MacDot.AWAKE, HomeLogic.dot(MacSeen(200, 105, 5), 210))

    @Test fun asleepAfterTwentySeconds() = assertEquals(MacDot.ASLEEP, HomeLogic.dot(MacSeen(200, 105, 5), 220))

    @Test fun labelAwake() = assertEquals("Mac on", HomeLogic.dotLabel(MacSeen(100, 105, 5), 110))

    @Test fun labelChecking() = assertEquals("Mac checking", HomeLogic.dotLabel(MacSeen(100, 0, null), 105))

    @Test fun labelAsleepShowsTime() =
        assertEquals("Mac asleep, seen 5 min ago", HomeLogic.dotLabel(MacSeen(400, 100, 5), 430))

    @Test fun labelAsleepNeverSeen() =
        assertEquals("Mac asleep, never seen", HomeLogic.dotLabel(MacSeen(100, 0, null), 130))

    @Test fun imeSendNeedsText() {
        assertEquals(true, HomeLogic.sendOnImeAction("volume 30"))
        assertEquals(false, HomeLogic.sendOnImeAction("   "))
        assertEquals(false, HomeLogic.sendOnImeAction(""))
    }

    @Test fun agoUnits() {
        assertEquals("30s", HomeLogic.ago(30))
        assertEquals("2 min", HomeLogic.ago(125))
        assertEquals("3 h", HomeLogic.ago(3 * 3600 + 5))
        assertEquals("2 d", HomeLogic.ago(2 * 86400))
        assertEquals("0s", HomeLogic.ago(-4))
    }

    @Test fun lastReplyPicksNewestKaiLine() =
        assertEquals("Kai: done", HomeLogic.lastReply(listOf("#5 You: hi", "#4 Kai: done", "#3 Kai: old")))

    @Test fun lastReplyKeepsFailedMark() =
        assertEquals("Kai (failed): no net", HomeLogic.lastReply(listOf("#6 Kai (failed): no net")))

    @Test fun lastReplyNullWhenNone() = assertNull(HomeLogic.lastReply(listOf("#2 You: hi", "#1 pong (signature ok)")))
}
