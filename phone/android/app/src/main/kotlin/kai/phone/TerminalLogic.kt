package kai.phone

/** What the Session screen shows. Pure, so it is unit tested. */
object TerminalLogic {
    /** The screen is the latest snapshot the Mac sent, whole. Old lines are never kept, merged or
     *  appended: the Mac's own terminal redraws in place, so a merge would mix different moments. */
    fun snapshot(incoming: List<String>): List<String> = incoming.toList()
}
