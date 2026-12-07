package kai.phone

/** Hint words for Android's speech recogniser (EXTRA_BIASING_STRINGS, API 33+). Add new words here; keep at most MAX. */
object VoiceVocab {
    const val MAX = 60

    val HINTS: List<String> = listOf(
        // names and apps
        "Suprasidh", "Kai", "Ardia", "Arc", "Vyoma", "ntfy", "agentic-os", "agentic OS", "Gmail", "EEN", "IITM",
        "Gemini", "Claude", "WhatsApp", "Wezterm", "Sonora", "Antigravity",
        // browser words
        "Space", "Spaces", "incognito", "ad blocker", "pinned tabs", "tabs",
        // work words
        "relay", "build", "branch", "suite", "migration", "project", "status", "merge", "approve",
        // everyday commands
        "volume", "reminder", "alarm", "inbox", "timer", "task", "calendar", "routine", "shortcut",
        "pause", "resume", "next", "previous",
        // short answers
        "Stop", "Cancel", "Never mind",
    )
}
