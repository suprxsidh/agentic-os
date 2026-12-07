package kai.phone

/** When a long screen keeps its newest text in view, and when it lets him read older text. */
object ScrollFollow {
    /** Pixels from the bottom that still count as "at the bottom". */
    const val NEAR_BOTTOM_PX = 48

    /** After he stops scrolling: follow new text only when he sits at (or near) the bottom. */
    fun followAfterScroll(value: Int, max: Int): Boolean = max - value <= NEAR_BOTTOM_PX

    /** Show the "jump to latest" control only when he scrolled up and there is more below. */
    fun showJump(follow: Boolean, canScrollForward: Boolean): Boolean = !follow && canScrollForward
}
