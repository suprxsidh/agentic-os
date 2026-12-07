package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Test

class ScrollFollowTest {
    @Test fun atBottomFollows() = assertEquals(true, ScrollFollow.followAfterScroll(1000, 1000))

    @Test fun nearBottomFollows() = assertEquals(true, ScrollFollow.followAfterScroll(952, 1000))

    @Test fun scrolledUpStopsFollowing() = assertEquals(false, ScrollFollow.followAfterScroll(500, 1000))

    @Test fun shortContentFollows() = assertEquals(true, ScrollFollow.followAfterScroll(0, 0))

    @Test fun jumpShownOnlyWhenScrolledUp() {
        assertEquals(true, ScrollFollow.showJump(follow = false, canScrollForward = true))
        assertEquals(false, ScrollFollow.showJump(follow = true, canScrollForward = true))
        assertEquals(false, ScrollFollow.showJump(follow = false, canScrollForward = false))
    }
}
