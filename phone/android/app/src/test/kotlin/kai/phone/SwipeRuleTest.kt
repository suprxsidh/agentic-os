package kai.phone

import org.junit.Assert.assertEquals
import org.junit.Test

class SwipeRuleTest {
    @Test fun shortSwipeSpringsBack() = assertEquals(SwipeAction.SPRING_BACK, SwipeRule.action(90f, 360f, null))

    @Test fun thirdOfWidthDismissesBothWays() {
        assertEquals(SwipeAction.DISMISS, SwipeRule.action(121f, 360f, null))
        assertEquals(SwipeAction.DISMISS, SwipeRule.action(-121f, 360f, null))
    }

    @Test fun unknownWidthSpringsBack() = assertEquals(SwipeAction.SPRING_BACK, SwipeRule.action(500f, 0f, null))

    @Test fun undoStaysOpenForFiveSeconds() = assertEquals(SwipeAction.UNDO_OPEN, SwipeRule.action(0f, 360f, 4999))

    @Test fun undoWindowEndsAtFiveSeconds() = assertEquals(SwipeAction.UNDO_WINDOW_OVER, SwipeRule.action(0f, 360f, 5000))
}
