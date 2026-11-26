package kai.phone

/** Pure Kotlin: the Claude Code shortcut keys on the Sessions key bar. Names match the Mac allowlist
 *  (claude_sessions.PHONE_KEYS). The Mac refuses any name it does not know. */
object PhoneKeys {
    const val DEBOUNCE_MS = 300L

    data class Key(val name: String, val label: String)

    /** Most useful first. Labels say what the key does when that is not obvious. */
    val ALL = listOf(
        Key("enter", "Enter"),
        Key("esc", "Esc"),
        Key("shift_tab", "Shift+Tab"),
        Key("ctrl_c", "Ctrl+C stop"),
        Key("ctrl_j", "New line"),
        Key("tab", "Tab"),
        Key("up", "↑"),
        Key("down", "↓"),
        Key("left", "←"),
        Key("right", "→"),
        Key("ctrl_r", "Ctrl+R"),
        Key("ctrl_o", "Ctrl+O"),
        Key("send_now", "Ctrl+Enter"),
        Key("esc_esc", "Esc Esc"),
        Key("ctrl_b", "Ctrl+B"),
        Key("ctrl_t", "Ctrl+T"),
        Key("ctrl_g", "Ctrl+G"),
        Key("ctrl_l", "Ctrl+L"),
        Key("alt_p", "Alt+P"),
        Key("alt_t", "Alt+T"),
        Key("ctrl_d", "Ctrl+D exit"),
    )

    val NAMES: List<String> = ALL.map { it.name }

    /** Null when `name` is not on the list, so a bad name never leaves the phone. */
    fun message(pane: Int, name: String): Map<String, Any?>? =
        if (name in NAMES) mapOf("type" to "key", "pane" to pane, "key" to name) else null
}

/** Drops a repeat of the same key inside [gapMs]. Different keys do not block each other. */
class KeyDebounce(private val gapMs: Long = PhoneKeys.DEBOUNCE_MS) {
    private val last = HashMap<String, Long>()

    @Synchronized fun allow(name: String, nowMs: Long): Boolean {
        val prev = last[name]
        if (prev != null && nowMs - prev < gapMs) return false
        last[name] = nowMs
        return true
    }
}
