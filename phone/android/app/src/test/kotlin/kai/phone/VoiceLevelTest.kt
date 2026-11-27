package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class VoiceLevelTest {
    @Test fun silenceIsEmpty() = assertEquals(0f, VoiceLevel.fraction(-2f), 0.001f)

    @Test fun loudIsFull() = assertEquals(1f, VoiceLevel.fraction(10f), 0.001f)

    @Test fun middleIsHalf() = assertEquals(0.5f, VoiceLevel.fraction(4f), 0.001f)

    @Test fun outOfRangeIsClamped() {
        assertEquals(0f, VoiceLevel.fraction(-30f), 0.001f)
        assertEquals(1f, VoiceLevel.fraction(40f), 0.001f)
    }

    @Test fun nanIsEmpty() = assertEquals(0f, VoiceLevel.fraction(Float.NaN), 0.001f)

    @Test fun noSamplesNoSummary() = assertNull(LevelStats().summary())

    @Test fun summaryHasMinMaxAverage() {
        val s = LevelStats()
        listOf(0f, 2f, 10f).forEach { s.add(it) }
        assertEquals("level_min_db=0.0 level_max_db=10.0 level_avg_db=4.0 samples=3", s.summary())
    }

    @Test fun nanSampleIsIgnored() {
        val s = LevelStats()
        s.add(Float.NaN)
        assertNull(s.summary())
    }

    @Test fun resetClears() {
        val s = LevelStats()
        s.add(5f)
        s.reset()
        assertNull(s.summary())
    }
}
