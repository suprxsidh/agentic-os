"""Play, pause, next and previous for whatever is playing, when Sonora is not the player.

A browser video (YouTube, Netflix) answers the Mac's media keys. We press the key only when we have
evidence: the Mac reports "Playing audio", or Arc has a video page open. Pressing play with nothing
to play would make macOS start Apple Music. Every command goes through the `run` the caller passes in.
"""
from __future__ import annotations

import re

from . import hands_ardia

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
    """True when Ardia or Arc has a readable tab on a video page. Private windows cannot be read."""
    if hands_ardia.video_page_open(run, VIDEO_PAGES):
        return True
    if not hands_ardia.arc_fallback():
        return False  # Arc is dropped: never look at it (HANDS_ARC_FALLBACK=1 brings it back)
    if run(["pgrep", "-x", "Arc"]).returncode != 0:
        return False  # never start Arc just to look
    r = run(["osascript", "-e", 'tell application "Arc" to get URL of every tab of every window'])
    return r.returncode == 0 and any(p in (r.stdout or "") for p in VIDEO_PAGES)


_STATE_JS = "(function(){var v=document.querySelector('video,audio');return v?(v.paused?'paused':'playing'):'none'})()"
_ACT_JS = {
    "pause": "(function(){var v=document.querySelector('video,audio');if(v)v.pause();return 'ok'})()",
    "resume": "(function(){var v=document.querySelector('video,audio');if(v)v.play();return 'ok'})()",
    "next": "(function(){var b=document.querySelector('.ytp-next-button');if(b)b.click();return 'ok'})()",
}
_GESTURE_CLICK = (".ytp-play-button", "video")  # YouTube's button first, then the video element


def _ardia_video_tabs(run):
    """video_tabs with up to 3 tries when Ardia should answer (its socket exists) but does not. Waits 1 s, then
    2 s; each retry first calls ensure_up. After 3 failures: one alert, then None (the media key may still work).
    No socket = Ardia is closed on purpose: one try, no start, no alert. Arc on: old single try."""
    got = hands_ardia.video_tabs(run, VIDEO_PAGES, _STATE_JS)
    if got is not None or hands_ardia.arc_fallback() or not hands_ardia.socket_exists():
        return got
    from . import hands_tools  # late: keeps this module light
    for wait in hands_tools.RETRY_WAITS:
        hands_tools.SLEEP(wait)
        hands_ardia.ensure_up(run, hands_tools.SLEEP)
        got = hands_ardia.video_tabs(run, VIDEO_PAGES, _STATE_JS)
        if got is not None:
            return got
    hands_tools._alert_failure()
    return None


def browser_tabs(run) -> list[tuple[int, int, str]] | None:
    """(window, tab, state) for tabs on a video page, state paused or playing. [] when there are none.
    Ardia tabs come first as ("ardia", tab id, state). Then Arc tabs as (window, tab, state).
    None when neither can be asked (not running, or JavaScript from Apple Events is off): use the media key."""
    ardia = _ardia_video_tabs(run)
    if ardia:
        return ardia
    if not hands_ardia.arc_fallback():
        return ardia  # [] or None: Arc is dropped
    arc = _arc_browser_tabs(run)
    if arc is None and ardia is not None:
        return []  # Ardia answered: it has no video tab, and Arc cannot be asked
    return arc


def _arc_browser_tabs(run) -> list[tuple[int, int, str]] | None:
    if run(["pgrep", "-x", "Arc"]).returncode != 0:
        return None
    test = " or ".join(f'u contains "{p}"' for p in VIDEO_PAGES)
    script = (
        'tell application "Arc"\n set out to ""\n set wi to 0\n repeat with w in windows\n set wi to wi + 1\n'
        ' try\n set ti to 0\n repeat with t in tabs of w\n set ti to ti + 1\n set u to URL of t\n'
        f' if {test} then\n set r to (execute t javascript "{_STATE_JS}")\n'
        ' set out to out & wi & "," & ti & "," & r & linefeed\n end if\n end repeat\n end try\n'
        ' end repeat\n return out\nend tell')
    r = run(["osascript", "-e", script])
    if r.returncode != 0:
        return None
    tabs = []
    for line in (r.stdout or "").splitlines():
        parts = line.strip().split(",")
        state = parts[2].strip().strip('"') if len(parts) == 3 else ""  # Arc hands the JavaScript result back quoted
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and state in ("paused", "playing"):
            tabs.append((int(parts[0]), int(parts[1]), state))
    return tabs


def _do_in_tab(run, action: str, win, tab) -> None:
    if win == "ardia":  # tab is an Ardia tab id
        hands_ardia.eval_in_tab(run, tab, _ACT_JS[action])
        want = {"pause": "paused", "resume": "playing"}.get(action)
        if want and hands_ardia.eval_in_tab(run, tab, _STATE_JS) != want:
            # page JavaScript play() needs a user gesture; a real click from the browser is one
            hands_ardia.click_in_tab(run, tab, _GESTURE_CLICK)
        return
    run(["osascript", "-e", f'tell application "Arc" to execute (tab {tab} of window {win}) javascript "{_ACT_JS[action]}"'])


def _handle_tabs(action: str, tabs: list[tuple[int, int, str]], run) -> str | None:
    playing = [t for t in tabs if t[2] == "playing"]
    paused = [t for t in tabs if t[2] == "paused"]
    if action == "pause" and playing:
        for w, t, _ in playing:
            _do_in_tab(run, "pause", w, t)
        state = _after_state(run)
        if state is None:
            return "browser video: pressed, state unknown"
        return "paused the browser video" if state == "paused" else "browser video: pressed, but it is still playing"
    if action == "resume":
        if playing:
            return "already playing"
        if paused:
            _do_in_tab(run, "resume", paused[0][0], paused[0][1])
            state = _after_state(run)
            if state is None:
                return "browser video: pressed, state unknown"
            return "playing the browser video" if state == "playing" else "browser video: pressed, but it is still paused"
    if action == "next" and playing:
        _do_in_tab(run, "next", playing[0][0], playing[0][1])
        return "next video"
    return None


def press(run, key: str) -> None:
    run(["osascript", "-l", "JavaScript", "-e", _JXA.replace("{k}", str(KEYS[key]))])


def _after_state(run) -> str | None:
    """The browser video state after a key press: "playing", "paused", or None when it cannot be read."""
    tabs = browser_tabs(run)
    if not tabs:
        return None
    return "playing" if any(t[2] == "playing" for t in tabs) else "paused"


def _pressed(run, action: str, label: str, said_pause: str, said_play: str) -> str:
    """Press play/pause, then read the video back. Claim a state only when the read shows it."""
    press(run, "playpause")
    state = _after_state(run)
    if state is None:
        return f"{label}: pressed, state unknown"
    if action == "pause":
        return said_pause if state == "paused" else f"{label}: pressed, but a video is still playing"
    return said_play if state == "playing" else f"{label}: pressed, but the video is still paused"


def handle(action: str, run) -> str | None:
    """Do the action on the active media. None means: nothing to control, the caller falls back."""
    tabs = browser_tabs(run)
    if tabs:  # Arc answers: control the page itself, no guessing about what the media key reaches
        said = _handle_tabs(action, tabs, run)
        if said:
            return said
    playing = audio_playing(run)
    if action == "pause":
        if not playing:
            return None
        return _pressed(run, "pause", "media key", "paused (media key)", "")
    if action == "resume":
        if playing:
            return "already playing"
        if browser_video_open(run):
            return _pressed(run, "resume", "media key", "", "playing the browser video (media key)")
        return None
    if action in ("next", "prev"):
        if playing or browser_video_open(run):
            press(run, action)
            return f"{action} (media key)"
    return None
