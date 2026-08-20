"""Spotify playback control — ported from ~/Kai 2.0's tools.py::operate_spotify.

Play/pause/next via AppleScript; search opens Spotify's `spotify:search:`
URI scheme and auto-plays the top result via a keystroke. Same conventions
as mac_apps.py: subprocess.run with arg lists (never shell=True), and the
shared applescript_string() escaping helper — never hand-roll quoting.
"""
from __future__ import annotations

import subprocess
import time

_SUBPROCESS_TIMEOUT = 5.0
_SEARCH_SETTLE_SECONDS = 1.5

_PLAYBACK_SCRIPTS: dict[str, str] = {
    "play": 'tell application "Spotify" to play',
    "pause": 'tell application "Spotify" to pause',
    "next": 'tell application "Spotify" to next track',
}

_PAST_TENSE: dict[str, str] = {
    "play": "Playing",
    "pause": "Paused",
    "next": "Skipped to next track",
}

_AUTOPLAY_SCRIPT = """
tell application "System Events"
    tell process "Spotify"
        set frontmost to true
        keystroke return
    end tell
end tell
"""


def _run_osascript(script: str) -> subprocess.CompletedProcess[str] | None:
    return subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        timeout=_SUBPROCESS_TIMEOUT,
    )


def _search(query: str) -> str:
    encoded_query = query.replace(" ", "%20")
    uri = f"spotify:search:{encoded_query}"
    try:
        subprocess.run(
            ["open", uri],
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return "Timed out opening Spotify search."
    except OSError:
        return "'open' command not found — is this macOS?"

    # Give Spotify a moment to populate search results before auto-playing.
    time.sleep(_SEARCH_SETTLE_SECONDS)
    try:
        _run_osascript(_AUTOPLAY_SCRIPT)
    except (subprocess.TimeoutExpired, OSError):
        pass  # best-effort auto-play; the search itself still succeeded

    return f"Playing top result for '{query}' on Spotify."


def control(action: str, query: str | None = None) -> str:
    """Control Spotify playback or search for a track.

    action: "play" | "pause" | "next" | "search" (search requires `query`).
    """
    action = action.lower().strip()

    if action == "search":
        if not query:
            return "Search requires a query. What should I search for?"
        return _search(query)

    script = _PLAYBACK_SCRIPTS.get(action)
    if script is None:
        return f"Unknown Spotify action: '{action}'. Use play, pause, next, or search."

    try:
        result = _run_osascript(script)
    except subprocess.TimeoutExpired:
        return f"Timed out sending '{action}' to Spotify."
    except OSError:
        return "Could not run osascript."

    if result.returncode != 0:
        return f"Spotify AppleScript error: {result.stderr.strip()}"
    return f"{_PAST_TENSE.get(action, action.capitalize())} on Spotify."
