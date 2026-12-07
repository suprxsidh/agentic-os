"""Kai's browser hand for Ardia (CLI `ardia`). Arc stops 2026-12-22. Arc code stays, OFF unless
env HANDS_ARC_FALLBACK=1 (or HANDS_ARDIA=off, which tests use).

Rules:
- Every function takes `run(argv, timeout)` (the caller's runner, so tests stub it) and never raises
  for "Ardia is not there". A reader returns None when Ardia cannot answer. The caller then uses Arc.
- Nothing here starts Ardia, except ensure_up(), which only act-tools call.
- Tabs are found by id, url or title, never by "the front window".
- Page text from `ardia browse` is data. This module reads only JSON fields it knows.
- An Arc Space maps to the Ardia profile with the same name.
Set HANDS_ARDIA=off to turn this module off (tests do).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

SESSION = "kai-hands"  # own `ardia browse` session, so it never shares tabs with other agents
UP_WAIT_S = 15
KNOWN_SITE_NAMES = {"mail.google.com": "Gmail", "calendar.google.com": "Google Calendar",
                    "gemini.google.com": "Gemini", "netflix.com": "Netflix"}


class ArdiaError(Exception):
    """Ardia answered, but the action failed (bad profile, open not confirmed)."""


class OpenUnverified(ArdiaError):
    """`tabs open` ran but the read-back failed. A tab may exist, so callers must not open it again in Arc."""

    def __init__(self, msg: str, tab_id: str | None = None):
        super().__init__(msg)
        self.tab_id = tab_id


class NoProfile(ArdiaError):
    """The named profile does not exist. Not transient: callers never retry it."""


def enabled() -> bool:
    return os.environ.get("HANDS_ARDIA", "").strip().lower() != "off"


def arc_fallback() -> bool:
    """True when Arc may be used: env HANDS_ARC_FALLBACK=1, or Ardia switched off (HANDS_ARDIA=off).
    Default False: Arc is dropped on 2026-12-22."""
    return os.environ.get("HANDS_ARC_FALLBACK", "").strip() == "1" or not enabled()


def binary() -> str:
    env = os.environ.get("HANDS_ARDIA_BIN")
    if env:
        return env
    local = Path.home() / ".local" / "bin" / "ardia"  # launchd PATH has no ~/.local/bin
    return str(local) if local.exists() else "ardia"


def socket_path() -> Path:
    return Path(os.environ.get("HANDS_ARDIA_SOCK")
                or "~/Library/Application Support/com.ardia.browser/ArdiaControl.sock").expanduser()


def socket_exists() -> bool:
    try:
        return enabled() and socket_path().exists()
    except OSError:
        return False


def _exec(run, argv: list[str], timeout: float = 8):
    """The finished process, or None when it could not run at all."""
    try:
        return run([binary(), *argv], timeout)
    except Exception:
        return None


def _json(run, argv: list[str], timeout: float = 8):
    r = _exec(run, argv, timeout)
    if r is None or r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout or "")
    except ValueError:
        return None


def tree(run) -> dict | None:
    """`ardia tabs --json`, or None when Ardia is not running or does not answer."""
    if not socket_exists():
        return None
    data = _json(run, ["tabs", "--json"])
    return data if isinstance(data, dict) and isinstance(data.get("windows"), list) else None


def is_up(run) -> bool:
    return tree(run) is not None


def _flat(items, depth: int = 0):
    """Tabs inside a list that may hold groups (a group has `items`)."""
    for it in items or []:
        if not isinstance(it, dict) or depth > 6:
            continue
        if it.get("type") == "group" or "items" in it:
            yield from _flat(it.get("items"), depth + 1)
        elif it.get("url") is not None or it.get("id"):
            yield it


def _walk(data: dict):
    """(profile name, kind, tab) for every tab. kind: top, pinned or tab."""
    for w in data.get("windows") or []:
        for sp in (w.get("spaces") or []) if isinstance(w, dict) else []:
            if not isinstance(sp, dict):
                continue
            name = sp.get("profileName") or ""
            for kind, key in (("top", "topApps"), ("pinned", "pinned"), ("tab", "tabs")):
                for t in _flat(sp.get(key)):
                    yield name, kind, t


def list_tabs(run) -> list[dict] | None:
    """Every tab: {id, url, title, profile, kind, pinned, active, asleep, muted}. None = Ardia cannot answer."""
    data = tree(run)
    if data is None:
        return None
    return [{"id": t.get("id", ""), "url": t.get("url") or "", "title": t.get("title") or "",
             "profile": name, "kind": kind, "pinned": bool(t.get("pinned")), "active": bool(t.get("active")),
             "asleep": bool(t.get("asleep")), "muted": bool(t.get("muted"))}
            for name, kind, t in _walk(data)]


def _site_label(t: dict) -> str:
    """A name for a Top App tile. Never the page title: it can hold an e-mail subject."""
    url = t.get("url") or ""
    host = (urlparse(url).hostname or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return (t.get("customTitle") or KNOWN_SITE_NAMES.get(host) or host or t.get("title") or "").strip()


def list_pinned_and_top_apps(run) -> list[dict] | None:
    """The data arc_entries gave: [{space, title, url, kind}], kind top or pinned. space = profile name."""
    data = tree(run)
    if data is None:
        return None
    out = []
    for name, kind, t in _walk(data):
        if kind == "tab":
            continue
        url = t.get("url") or ""
        if urlparse(url).scheme not in ("http", "https"):
            continue
        title = _site_label(t) if kind == "top" else (t.get("customTitle") or t.get("title") or "").strip()
        out.append({"space": name, "title": title, "url": url, "kind": kind})
    return out


def profiles(run) -> list[dict] | None:
    data = tree(run)
    if data is None:
        return None
    return [p for p in data.get("profiles") or [] if isinstance(p, dict) and p.get("name")]


def profile_for_space(run, space: str) -> dict | None:
    """The Ardia profile named like an Arc Space (case-insensitive, exact). None = no such profile."""
    want = (space or "").strip().lower()
    for p in profiles(run) or []:
        if str(p["name"]).lower() == want:
            return p
    return None


def tab_urls(run) -> list[str] | None:
    """http(s) URLs of every readable tab, for verify. None = Ardia cannot answer. Private tabs are not listed."""
    tabs = list_tabs(run)
    if tabs is None:
        return None
    return [t["url"] for t in tabs if t["url"].startswith("http")]


def ensure_up(run, sleep=time.sleep, wait_s: float = UP_WAIT_S) -> bool:
    """True when Ardia answers. Starts it (`open -a Ardia`) when it is down and waits for the socket.
    False = fall back to Arc. Only act-tools call this."""
    if not enabled():
        return False
    if is_up(run):
        return True
    try:
        run(["open", "-a", "Ardia"], 15)
    except Exception:
        return False
    waited = 0.0
    while waited < wait_s:
        sleep(1.0)
        waited += 1.0
        if is_up(run):
            return True
    return False


def _same_host(want: str, have: str) -> bool:
    """Loose host match, like hands_verify: www. ignored, path ignored. An empty read-back URL passes."""
    if not have:
        return True
    norm = lambda u: (urlparse(u).hostname or "").lower().removeprefix("www.")
    return bool(norm(want)) and norm(want) == norm(have)


def open_url(run, url: str, profile: str | None = None, sleep=time.sleep) -> dict:
    """Open url in a new background tab of the Ardia profile named `profile` (None = Ardia's choice).
    Reads the tab back by id before it answers. Raises ArdiaError when Ardia cannot do it."""
    argv = ["tabs", "open", "--json", "--activate"]  # else the tab opens in the background and the old front tab stays on screen
    if profile:
        p = profile_for_space(run, profile)
        if p is None:
            raise NoProfile(f"no Ardia profile named {profile!r}")
        argv += ["--profile", str(p["id"])]
    r = _exec(run, [*argv, url], 15)
    if r is None or r.returncode != 0:
        raise ArdiaError("ardia could not open the tab")
    try:
        ids = json.loads(r.stdout or "")["results"][0]["tabs"]
        tab_id = ids[0]
    except (ValueError, KeyError, IndexError, TypeError):
        raise OpenUnverified("ardia gave no tab id") from None
    wrong = ""
    for i in range(4):  # read back: the tab must exist, on the right host
        tabs = list_tabs(run) or []
        hit = next((t for t in tabs if t["id"] == tab_id), None)
        if hit and _same_host(url, hit["url"]):  # redirects and extra path parts are fine
            return {"id": tab_id, "profile": hit["profile"], "url": hit["url"] or url}
        if hit:
            wrong = hit["url"]
        if i < 3:
            sleep(0.4)
    if wrong:
        raise OpenUnverified(f"opened tab {tab_id} is on {wrong!r}, not the requested host", tab_id)
    raise OpenUnverified(f"opened tab {tab_id} is not in `ardia tabs`", tab_id)


def close_tab(run, tab_id: str) -> bool:
    r = _exec(run, ["tabs", "close", tab_id])
    return r is not None and r.returncode == 0


# ---- page JavaScript (video state and play or pause) ----
def eval_in_tab(run, tab_id: str, js: str) -> str | None:
    """Run js in the tab (picked by id, in Kai's own session). The result as text, None on any failure."""
    try:
        return _eval_in_tab(run, tab_id, js)
    finally:  # rule 8: no always-on process; closing leaves the user's tabs alone (0 tabs it opened)
        _exec(run, ["browse", "--session", SESSION, "close"], 10)


def click_in_tab(run, tab_id: str, selectors: tuple[str, ...]) -> bool:
    """Click the first selector that works, in the tab. Real input is a trusted gesture, so a video
    plays where page JavaScript play() gets NotAllowedError. True when a click went through."""
    try:
        s = ["browse", "--session", SESSION]
        pick = _exec(run, [*s, "tab", tab_id])
        if pick is None or pick.returncode != 0:
            return False
        for sel in selectors:
            r = _exec(run, [*s, "click", sel, "--no-text", "--no-changes"], 12)
            if r is not None and r.returncode == 0:
                return True
        return False
    finally:  # rule 8: no always-on process
        _exec(run, ["browse", "--session", SESSION, "close"], 10)


def _eval_in_tab(run, tab_id: str, js: str) -> str | None:
    s = ["browse", "--session", SESSION]
    pick = _exec(run, [*s, "tab", tab_id])
    if pick is None or pick.returncode != 0:
        return None
    r = _exec(run, [*s, "--json", "eval", js], 12)
    if r is None or r.returncode != 0:
        return None
    try:
        res = json.loads(r.stdout or "")
    except ValueError:
        return None
    if not isinstance(res, dict) or not res.get("success"):
        return None
    val = (res.get("data") or {}).get("result")
    return val if isinstance(val, str) else None if val is None else str(val)


def video_tabs(run, pages: tuple[str, ...], state_js: str) -> list[tuple[str, str, str]] | None:
    """("ardia", tab id, "paused" | "playing") for tabs on a video page. [] = none. None = Ardia cannot answer.
    Sleeping tabs are skipped: reading them would wake them."""
    tabs = list_tabs(run)
    if tabs is None:
        return None
    out = []
    for t in tabs:
        if t["asleep"] or not any(p in t["url"] for p in pages):
            continue
        state = eval_in_tab(run, t["id"], state_js)
        if state in ("paused", "playing"):
            out.append(("ardia", t["id"], state))
    return out


def video_page_open(run, pages: tuple[str, ...]) -> bool | None:
    tabs = list_tabs(run)
    if tabs is None:
        return None
    return any(p in t["url"] for t in tabs for p in pages)
