"""Play, pause, next and previous for whatever is playing, when Sonora is not the player.

A browser video (YouTube, Netflix) answers the Mac's media keys. We press the key only when we have
evidence: the Mac reports "Playing audio", or Arc has a video page open. Pressing play with nothing
to play would make macOS start Apple Music. Every command goes through the `run` the caller passes in.
"""
from __future__ import annotations

import re

KEYS = {"playpause": 16, "next": 17, "prev": 18}  # NX_KEYTYPE_PLAY, NEXT, PREVIOUS
# pages that hold a video the media keys control; a page list for evidence, not for understanding speech
VIDEO_PAGES = ("youtube.com/watch", "youtube.com/shorts", "music.youtube.com", "netflix.com/watch",
               "primevideo.com", "hotstar.com", "jiocinema.com", "twitch.tv", "vimeo.com", "soundcloud.com")

_JXA = (
    'ObjC.import("Cocoa");'
    "function post(k, down) {"
    " var e = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2("
    "14, $.NSMakePoint(0, 0), down ? 0xa00 : 0xb00, 0, 0, null, 8, (k << 16) | ((down ? 0xa : 0xb) << 8), -1);"
    " $.CGEventPost(0, e.CGEvent); }"
    "post({k}, true); post({k}, false);"
)
_PLAYING = re.compile(r'pid \d+\(([^)]+)\):.*named: "Playing audio"')


def audio_playing(run) -> bool:
    """True when an app other than Sonora holds a "Playing audio" power assertion."""
    out = run(["pmset", "-g", "assertions"]).stdout or ""
    return any(m.group(1) != "Sonora" for m in _PLAYING.finditer(out))


def browser_video_open(run) -> bool:
    """True when Arc is running and a readable tab shows a video page. Private windows cannot be read."""
    if run(["pgrep", "-x", "Arc"]).returncode != 0:
        return False  # never start Arc just to look
    r = run(["osascript", "-e", 'tell application "Arc" to get URL of every tab of every window'])
    return r.returncode == 0 and any(p in (r.stdout or "") for p in VIDEO_PAGES)


def press(run, key: str) -> None:
    run(["osascript", "-l", "JavaScript", "-e", _JXA.replace("{k}", str(KEYS[key]))])


def handle(action: str, run) -> str | None:
    """Do the action on the active media. None means: nothing to control, the caller falls back."""
    playing = audio_playing(run)
    if action == "pause":
        if not playing:
            return None
        press(run, "playpause")
        return "paused (media key)"
    if action == "resume":
        if playing:
            return "already playing"
        if browser_video_open(run):
            press(run, "playpause")
            return "playing the browser video (media key)"
        return None
    if action in ("next", "prev"):
        if playing or browser_video_open(run):
            press(run, action)
            return f"{action} (media key)"
    return None
