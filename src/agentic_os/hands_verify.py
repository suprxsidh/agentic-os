"""Step 1 of the Kai generic fixes: after a tool acts, read the effect back.

Each verifier is verify(args, result) -> None | str. None means the effect is there. A string is a
short reason it is not. A verifier returns None when it cannot tell (never a false failure).
Every outside command goes through hands_tools._run or hands_mac._run, so tests stub them.
Verifiers run in a background thread, after the reply, with a 3 s cap (see hands.run).
"""
from __future__ import annotations

import json
import time
from urllib.parse import quote_plus, urlparse

from . import hands_ardia, hands_mac, hands_media, hands_tools
from .hands_store import HandsError


def _osa_out(run, script: str) -> str | None:
    try:
        r = run(["osascript", "-e", script])
    except HandsError:
        return None
    return (r.stdout or "").strip() if r.returncode == 0 else None


# ---- mac_control ----
def mac_control(args: dict, result: str) -> str | None:
    action, value = args.get("action"), (args.get("value") or "")
    run = hands_mac.RUNNER

    def read(script: str) -> str | None:
        try:
            r = run(["osascript", "-e", script], 5)
        except Exception:
            return None
        return (r.stdout or "").strip() if r.returncode == 0 else None

    if action == "volume" and str(value).isdigit():
        got = read("output volume of (get volume settings)")
        if got is None or not got.lstrip("-").isdigit():
            return None
        return None if abs(int(got) - int(value)) <= 1 else f"volume is {got}, not {value}"
    if action in ("mute", "unmute"):
        got = read("output muted of (get volume settings)")
        if got not in ("true", "false"):
            return None
        want = "true" if action == "mute" else "false"
        return None if got == want else f"Mac is {'muted' if got == 'true' else 'not muted'}"
    if action == "dark_mode" and value in ("on", "off"):
        got = read('tell application "System Events" to tell appearance preferences to get dark mode')
        if got not in ("true", "false"):
            return None
        return None if got == ("true" if value == "on" else "false") else f"dark mode is {'on' if got == 'true' else 'off'}"
    return None


# ---- transport ----
def _sonora_playing() -> bool | None:
    return hands_tools.sonora_playing()


RETRY_WAIT_S = 3.0  # an app can start playing a few seconds after it opens
SLEEP = time.sleep  # tests replace this so they never really wait


def transport(args: dict, result: str) -> str | None:
    action = args.get("action")
    if action not in ("pause", "resume"):
        return None
    low = (result or "").lower()
    if "not running" in low or "already playing" in low:
        return None
    if "browser" in low or "media key" in low:
        tabs = hands_media.browser_tabs(hands_tools._run)
        if tabs is None:
            return None  # Arc cannot be asked: no evidence either way
        playing = any(t[2] == "playing" for t in tabs)
        if action == "pause" and playing:
            return "a browser video is still playing"
        if action == "resume" and tabs and not playing:
            return "the browser video is still paused"
        return None
    playing = _sonora_playing()
    if playing is None:
        return None
    if action == "pause" and playing:
        return "Sonora is still playing"
    if action == "resume" and not playing:
        SLEEP(RETRY_WAIT_S)  # first look may be too early: look once more
        playing = _sonora_playing()
        if playing is None or playing:
            return None
        return "Sonora is not playing"
    return None


# ---- open_app ----
def open_app(args: dict, result: str) -> str | None:
    name = (args.get("name") or "").strip()
    try:
        app = hands_tools._exact_app(name)
    except HandsError:
        app = name
    for i in range(4):  # an app can take a moment to show as running
        out = _osa_out(hands_tools._run, f"application {hands_tools.applescript_string(app)} is running")
        if out is None:
            return None
        if out == "true":
            return None
        if i < 3:
            hands_tools.SLEEP(0.5)
    return f"{app} is not running"


def close_app(args: dict, result: str) -> str | None:
    name = (args.get("name") or "").strip()
    try:
        app = hands_tools._exact_app(name)
    except HandsError:
        app = name
    for i in range(4):  # an app can take a moment to quit
        out = _osa_out(hands_tools._run, f"application {hands_tools.applescript_string(app)} is running")
        if out is None:
            return None
        if out == "false":
            return None
        if i < 3:
            hands_tools.SLEEP(0.5)
    return f"{app} is still running"


# ---- browser tabs (Ardia, Arc fallback) ----
def _norm_host(host: str | None) -> str:
    h = (host or "").lower()
    return h[4:] if h.startswith("www.") else h


def _first_seg(path: str) -> str:
    return path.strip("/").split("/")[0].lower() if path.strip("/") else ""


def _same_page(want: str, have: str) -> bool:
    """Loose match: same host, and the same first path part. Arc may redirect or add parts."""
    w, h = urlparse(want), urlparse(have)
    if not w.hostname or _norm_host(w.hostname) != _norm_host(h.hostname):
        return False
    return _first_seg(w.path) == "" or _first_seg(w.path) == _first_seg(h.path)


def _arc_tab_urls() -> list[str] | None:
    """URLs of every readable browser tab. Ardia first; Arc when Ardia does not answer.
    None when neither can be asked."""
    try:
        urls = hands_ardia.tab_urls(hands_tools._run)
    except Exception:
        urls = None
    if urls is not None:
        return urls
    try:
        if hands_tools._run(["pgrep", "-x", "Arc"], 5).returncode != 0:
            return []
        r = hands_tools._run(["osascript", "-e", 'tell application "Arc" to get URL of every tab of every window'], 5)
    except HandsError:
        return None
    if r.returncode != 0:
        return None
    return [u.strip() for u in (r.stdout or "").replace("\n", ",").split(",") if u.strip().startswith("http")]


def _check_tab(wants: list[str], what: str, incognito: bool) -> str | None:
    if not wants:
        return None
    # A new tab shows no address until its page starts loading (about 4 s for Netflix, measured
    # 2026-11-20): look again every 0.8 s for up to TAB_WAIT_S. Incognito tabs are readable too.
    tries = max(1, int(TAB_WAIT_S / 1.2) + 1)  # one try = a 0.8 s wait plus about 0.3 s to read the tabs
    for attempt in range(tries):
        urls = _arc_tab_urls()
        if urls is None:
            return None
        if any(_same_page(w, u) for w in wants for u in urls):
            return None
        if attempt < tries - 1:
            hands_tools.SLEEP(0.8)
    return f"no browser tab for {what}"


TAB_WAIT_S = 1.6  # inside the 3 s thread cap; the detached child raises it


def arc_open(args: dict, result: str) -> str | None:
    item = (args.get("item") or "").strip()
    try:
        entries = hands_tools.arc_entries()
        space = (args.get("space") or "").strip().lower()
        if space and space not in ("any", "all"):
            entries = [e for e in entries if space in e["space"].lower()]
        wants = [e["url"] for e in hands_tools._match_items(entries, item)]
    except Exception:
        return None
    return _check_tab(wants, item or "that page", False)


def open_url(args: dict, result: str) -> str | None:
    url = (args.get("url") or "").strip()
    return _check_tab([url], urlparse(url).hostname or url, not args.get("normal"))


def web_search(args: dict, result: str) -> str | None:
    q = (args.get("query") or "").strip()
    url = "https://www.google.com/search?q=" + quote_plus(q)
    return _check_tab([url], "the search", not args.get("normal"))


VERIFY = {
    "mac_control": mac_control,
    "transport": transport,
    "open_app": open_app,
    "close_app": close_app,
    "arc_open": arc_open,
    "open_url": open_url,
    "web_search": web_search,
}
