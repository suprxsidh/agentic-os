"""Real tools for Kai voice hands. Every outside command goes through RUNNER (tests replace it).

Free-text args are resolved against allowlists (installed apps, Arc Spaces and items, project
folders) before any handler acts. No model string ever reaches a shell.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from . import hands_ardia, hands_prefs, mac_apps, meeting
from .applescript import applescript_string
from .config import brain_root
from .hands_store import ArgError, HandsError, get_alias, set_alias, set_pending

try:  # wezterm_launch moved from meeting to room_actions
    from . import room_actions as _launcher
    if not hasattr(_launcher, "wezterm_launch"):
        raise ImportError
except ImportError:
    _launcher = meeting


log = logging.getLogger(__name__)
MAX_TEXT = 200
MAX_PROMPT = 1000
SONORA_WAIT_S = 15
PROTECTED_APPS = {"finder", "system settings", "system preferences", "loginwindow", "dock",
                  "systemuiserver"}


def ensure_tool_path() -> None:
    """launchd starts agentd with PATH=/usr/bin:/bin:/usr/sbin:/sbin, so Homebrew tools (terminal-notifier, adb,
    shortcuts helpers) are not found. Add their folders once; every tool that follows inherits them."""
    have = os.environ.get("PATH", "").split(os.pathsep)
    extra = [d for d in ("/opt/homebrew/bin", "/usr/local/bin") if d not in have and os.path.isdir(d)]
    if extra:
        os.environ["PATH"] = os.pathsep.join(have + extra) if have != [""] else os.pathsep.join(extra)


ensure_tool_path()


def _default_run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


RUNNER = _default_run  # tests replace these three
SLEEP = time.sleep
CLOCK = time.monotonic


def _run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    try:
        return RUNNER(argv, timeout)
    except subprocess.TimeoutExpired:
        raise HandsError(f"{argv[0]} timed out") from None
    except OSError as exc:
        raise HandsError(f"could not run {argv[0]}: {exc.strerror or exc}") from None


def _first_line(r) -> str:
    text = (r.stderr or r.stdout or "").strip()
    return text.splitlines()[0] if text else f"exit code {r.returncode}"


def _osa(script: str) -> None:
    r = _run(["osascript", "-e", script])
    if r.returncode != 0:
        raise HandsError(f"AppleScript error: {_first_line(r)}")


# ---- free-text checks ----
def check_text(tool: str, key: str, value: str) -> None:
    limit = MAX_PROMPT if key == "prompt" else MAX_TEXT
    if len(value) > limit:
        raise ArgError(f"{tool}: arg {key!r} longer than {limit} characters")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ArgError(f"{tool}: arg {key!r} has control characters")


def _need(tool: str, key: str, value: str) -> str:
    value = value.strip()
    if not value:
        raise ArgError(f"{tool}: arg {key!r} is empty")
    return value


# ---- apps ----
def _apps() -> list[str]:
    return sorted(set(mac_apps._index_applications()))


def running_apps() -> set[str] | None:
    """Names of the running foreground apps, from one `lsappinfo list` call. None when it cannot tell."""
    try:
        r = _run(["lsappinfo", "list"], 5)
    except HandsError:
        return None
    if r.returncode != 0:
        return None
    names: set[str] = set()
    current = None
    for line in (r.stdout or "").splitlines():
        head = line.lstrip()
        if head[:1].isdigit() and ') "' in head:  # ` 2) "Arc" ASN:...` starts an app block
            # lsappinfo puts an invisible left-to-right mark before some names (WhatsApp)
            current = "".join(c for c in head.split('"', 2)[1] if unicodedata.category(c) != "Cf")
        elif current and 'type="Foreground"' in line:
            names.add(current)
    return names


def open_app(args: dict) -> str:
    name = _need("open_app", "name", args["name"])
    app = _exact_app(name)
    r = _run(["open", "-a", app], timeout=15)  # returns once the app is asked to start; no AppleScript wait
    if r.returncode != 0:
        raise HandsError(f"open {app} failed: {_first_line(r)}")
    return f"opened {app}."


def _exact_app(name: str) -> str:
    lowered = {a.lower(): a for a in _apps()}
    hit = lowered.get(name.strip().lower())
    if hit is None:
        raise ArgError(f"app not on the installed list: {name}")
    return hit


def close_app(args: dict) -> str:
    raw = _need("close_app", "name", args["name"])
    if raw.lower() in PROTECTED_APPS:
        raise HandsError(f"refuse to close {raw}: protected")
    app = _exact_app(raw)
    if app.lower() in PROTECTED_APPS:
        raise HandsError(f"refuse to close {app}: protected")
    _osa(f"tell application {applescript_string(app)} to quit")
    return f"asked {app} to quit"


# ---- Arc ----
def sidebar_path() -> Path:
    return Path(os.environ.get("HANDS_ARC_SIDEBAR")
                or "~/Library/Application Support/Arc/StorableSidebar.json").expanduser()


def arc_entries() -> list[dict]:
    """Top Apps and pinned tabs as [{space, title, url, kind}]. Ardia first (space = profile name);
    when Ardia does not answer, read Arc's sidebar file fresh."""
    got = hands_ardia.list_pinned_and_top_apps(_run)
    if got:
        return [{**e, "url": home_url(e["url"]) if e["kind"] == "top" else e["url"]} for e in got]
    try:
        data = json.loads(sidebar_path().read_text())
        box = next(c for c in data["sidebar"]["containers"]
                   if isinstance(c, dict) and "spaces" in c and "items" in c)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        raise HandsError("cannot read the Arc sidebar file") from None
    items = {i["id"]: i for i in box["items"] if isinstance(i, dict) and "id" in i}

    def tabs(cid, depth=0):
        item = items.get(cid)
        if not isinstance(item, dict) or depth > 6:
            return
        tab = (item.get("data") or {}).get("tab")
        if isinstance(tab, dict):
            url = tab.get("savedURL") or ""
            if urlparse(url).scheme in ("http", "https"):
                yield (tab.get("savedTitle") or item.get("title") or "", url)
            return
        for child in item.get("childrenIds") or []:
            yield from tabs(child, depth + 1)

    def key(profile):
        return json.dumps(profile, sort_keys=True)

    top: dict[str, list] = {}
    marker = None
    for x in box.get("topAppsContainerIDs") or []:
        if isinstance(x, dict):
            marker = key(x)
        elif marker is not None:
            top.setdefault(marker, []).extend(tabs(x))
    out = []
    for sp in box["spaces"]:
        if not isinstance(sp, dict) or not sp.get("title"):
            continue
        for title, url in top.get(key(sp.get("profile")), []):
            out.append({"space": sp["title"], "title": title, "url": home_url(url), "kind": "top"})
        section = None
        for x in sp.get("newContainerIDs") or []:
            if isinstance(x, dict):
                section = "pinned" if "pinned" in x else "unpinned" if "unpinned" in x else None
            elif section == "pinned":
                for title, url in tabs(x):
                    out.append({"space": sp["title"], "title": title, "url": url, "kind": "pinned"})
    return out


def arc_context() -> tuple[list[str], list[str]]:
    try:
        entries = arc_entries()
    except HandsError:
        return [], []
    spaces = list(dict.fromkeys(e["space"] for e in entries))
    return spaces, sorted({e["title"] for e in entries if e["kind"] == "top" and e["title"]})


# model item name -> site host. A small table of known sites, not routing of user text.
SITES = {"mail": "mail.google.com", "email": "mail.google.com", "gmail": "mail.google.com",
         "calendar": "calendar.google.com", "gemini": "gemini.google.com",
         "netflix": "netflix.com"}
_HOME_PATHS = {"mail.google.com": (re.compile(r"^/mail/u/(\d+)/"), "/mail/u/{}/"),
               "calendar.google.com": (re.compile(r"^/calendar/u/(\d+)/r"), "/calendar/u/{}/r")}


def home_url(url: str) -> str:
    """Arc saves a Top App's last visited page. Open its home page instead."""
    p = urlparse(url)
    host = p.hostname or ""
    base = f"{p.scheme}://{host}"
    if host in _HOME_PATHS:
        rx, fmt = _HOME_PATHS[host]
        m = rx.match(p.path)
        return base + fmt.format(m.group(1) if m else "0")
    return base + "/"


def _host_is(url: str, site: str) -> bool:
    host = urlparse(url).hostname or ""
    return host == site or host.endswith("." + site)


def _match_items(entries: list[dict], q: str) -> list[dict]:
    q = q.lower()
    site = SITES.get(q)
    if site:
        return [e for e in entries if _host_is(e["url"], site) or e["title"].lower() == q]
    exact = [e for e in entries if e["title"].lower() == q]
    if exact:
        return exact
    return [e for e in entries if q in e["title"].lower() or q in (urlparse(e["url"]).hostname or "")]


# Incognito windows have no Spaces. Space and tab steps must target a normal window,
# never "front window" (it is incognito right after a web search).
NORMAL_WINDOW = "(first window whose incognito is false)"
NEED_NORMAL_WINDOW = "if (count of (windows whose incognito is false)) = 0 then make new window"


def _ask(question: str, kind: str, waiting_tool: str | None = None, options: list[str] | None = None) -> HandsError:
    set_pending(question, waiting_tool=waiting_tool, options=options)
    return HandsError(f"{kind}: {question}")


def arc_open(args: dict) -> str:
    item = _need("arc_open", "item", args["item"])
    space = args["space"].strip()
    _ardia_ready()  # Ardia only: 3 tries, then fail with an alert (Arc only when HANDS_ARC_FALLBACK=1)
    entries = arc_entries()
    named = bool(space) and space.lower() not in ("any", "all")
    if named:
        titles = list(dict.fromkeys(e["space"] for e in entries))
        hit = [t for t in titles if t.lower() == space.lower()] or \
              [t for t in titles if space.lower() in t.lower()]
        if not hit:
            raise ArgError(f"not found: Arc Space {space!r} is not on the list")
        if len(hit) > 1:
            raise _ask(f"Which Space: {' or '.join(hit)}?", "ambiguous", "arc_open", hit)
        entries = [e for e in entries if e["space"] == hit[0]]
    found = list({(e["space"], e["url"]): e for e in _match_items(entries, item)}.values())
    if len(found) > 1 and not named:  # no Space named: the site's default Space settles it
        default = next((s for e in found if (s := hands_prefs.site(e["url"]).get("space"))), "")
        mine = [e for e in found if default and e["space"].lower() == default.lower()]
        if len(mine) == 1:
            found = mine
    if not found:
        raise ArgError(f"not found: no Arc item matches {item!r}")
    if len(found) > 1:
        spaces = list(dict.fromkeys(e["space"] for e in found))
        raise _ask(f"Which {item}: {' or '.join(spaces)}?", "ambiguous", "arc_open", spaces)
    e = found[0]
    url, profile = e["url"], ""
    target = hands_prefs.profile_url(url, args.get("profile") or "")  # any site with a profile_url
    if target:
        url, profile = target
    _tab_in_space(e["space"], url)
    on = f" on profile {profile}" if profile else ""
    return f"opened {e['title'] or e['url']} in {e['space']}{on}"


def _both_failed(ardia_msg: str, arc_exc: HandsError) -> HandsError:
    return HandsError(f"Ardia failed: {ardia_msg}; Arc fallback failed: {arc_exc}")


# ---- Ardia only: 3 tries, then fail and alert (Arc is dropped 2026-12-22) ----
TRIES = 3
RETRY_WAITS = (1, 2)  # seconds before try 2 and try 3
ALERT_TEXT = "Kai could not drive the browser (Ardia) after 3 tries."  # fixed: no URL, title or private data


def _default_notify(text: str) -> None:
    from . import hands  # late: hands imports this module
    hands.banner(text, sound=True)  # Kai's existing Mac banner (terminal-notifier)


NOTIFY = _default_notify  # tests replace this


def _alert_failure() -> None:
    """One alert per failed action. Never raises, never hangs for long."""
    try:
        NOTIFY(ALERT_TEXT)
    except Exception as exc:
        log.warning("browser failure alert not sent (%s)", type(exc).__name__)


def _tries(step):
    """Run step() up to TRIES times. Each try first calls ensure_up. Transient failures retry; NoProfile and
    ArgError go out at once. After the last failure: one alert, one HandsError that lists every reason."""
    reasons: list[str] = []
    for n in range(TRIES):
        if n:
            SLEEP(RETRY_WAITS[n - 1])
        if not hands_ardia.ensure_up(_run, SLEEP):
            reasons.append("Ardia is down and did not start")
            continue
        try:
            return step(n)
        except (ArgError, hands_ardia.NoProfile):
            raise
        except (hands_ardia.ArdiaError, HandsError) as exc:
            reasons.append(str(exc))
    _alert_failure()
    raise HandsError(f"Ardia failed after {TRIES} tries. " +
                     " ".join(f"Try {i}: {r}." for i, r in enumerate(reasons, 1)))


def _ardia_ready() -> None:
    if hands_ardia.arc_fallback():
        hands_ardia.ensure_up(_run, SLEEP)  # old rule: if Ardia stays down, Arc answers
    else:
        _tries(lambda n: None)


def _open_in_ardia(url: str, profile: str | None) -> dict:
    """Open url in Ardia with retries and no duplicate tab. Try 2 and 3 first look for a tab this action
    already opened (same id, or a new tab on the same host and profile): a verified one is the answer;
    an unverified one is closed by id."""
    snap = hands_ardia.list_tabs(_run)
    before = None if snap is None else {t["id"] for t in snap}  # None: cannot tell new tabs from old ones
    mine: list[str] = []

    def step(n: int) -> dict:
        if n:
            for t in hands_ardia.list_tabs(_run) or []:
                ours = t["id"] in mine or (before is not None and t["id"] not in before and t["url"] and (
                    not profile or t["profile"].lower() == profile.lower()))
                if not ours:
                    continue
                if hands_ardia._same_host(url, t["url"]) and t["url"]:
                    return {"id": t["id"], "profile": t["profile"], "url": t["url"]}
                if t["id"] in mine:
                    hands_ardia.close_tab(_run, t["id"])
                    mine.remove(t["id"])
        try:
            return hands_ardia.open_url(_run, url, profile=profile, sleep=SLEEP)
        except hands_ardia.OpenUnverified as exc:
            if exc.tab_id:
                mine.append(exc.tab_id)
            raise

    return _tries(step)


def _tab_in_space(space: str, url: str) -> None:
    if not hands_ardia.arc_fallback():
        try:
            _open_in_ardia(url, space)
        except hands_ardia.NoProfile as exc:
            raise HandsError(f"no Ardia profile for Space {space!r}: {exc}") from None
        return
    ardia_err = ""
    if hands_ardia.is_up(_run):  # Space = Ardia profile of the same name; read back inside open_url
        try:
            hands_ardia.open_url(_run, url, profile=space, sleep=SLEEP)
            return
        except hands_ardia.OpenUnverified as exc:  # a tab may exist: do not open a second one in Arc
            raise HandsError(f"Ardia: {exc}") from None
        except hands_ardia.ArdiaError as exc:
            ardia_err = f"no Ardia profile for Space {space!r}: {exc}" \
                if hands_ardia.profile_for_space(_run, space) is None else str(exc)
    try:
        _osa("\n".join([
            'tell application "Arc"', "activate",
            NEED_NORMAL_WINDOW,
            f"tell {NORMAL_WINDOW}",
            f"tell space {applescript_string(space)} to focus",
            f"make new tab with properties {{URL:{applescript_string(url)}}}",
            "end tell", "end tell"]))
    except HandsError as exc:
        if ardia_err:
            raise _both_failed(ardia_err, exc) from None
        raise


def _space_titles() -> list[str]:
    """Space names: Ardia profile names when Ardia answers (a profile with no pins still counts),
    else the Arc Spaces that have items. Raises HandsError when Arc cannot be read."""
    names = [p["name"] for p in hands_ardia.profiles(_run) or []]
    return names or list(dict.fromkeys(e["space"] for e in arc_entries()))


def _site_space(url: str) -> str | None:
    """The Arc Space a site's defaults name, if that Space exists. None = no defaults to apply."""
    want = (hands_prefs.site(url).get("space") or "").strip()
    if not want:
        return None
    try:
        titles = _space_titles()
    except HandsError:
        return None
    hit = [t for t in titles if t.lower() == want.lower()]
    return hit[0] if len(hit) == 1 else None


def _incognito_space() -> str | None:
    """The Arc Space whose profile incognito windows should use: env HANDS_INCOGNITO_SPACE, else
    prefs incognito_space, else IITM. Exact, case-insensitive match against the sidebar. None = no focus step."""
    env = os.environ.get("HANDS_INCOGNITO_SPACE")
    pref = hands_prefs.incognito_space()
    want = (env if env is not None else pref if pref is not None else "IITM").strip()
    if not want:
        return None
    try:
        titles = _space_titles()
    except HandsError as exc:
        log.warning("incognito Space %r not checked: %s; searching without it", want, exc)
        return None
    hit = [t for t in titles if t.lower() == want.lower()]
    if len(hit) != 1:
        log.warning("incognito Space %r is not an Arc Space; searching without it", want)
        return None
    return hit[0]


def _open_window(url: str, normal: bool) -> str:
    """Open url in the browser; returns the words for the result line. Ardia: a tab (Ardia cannot script
    private windows), the "incognito" ones go to the incognito Space's profile (ad blocker).
    Arc: a new window. Incognito windows come from the IITM Space's profile (ad blocker).
    Arc ignores `mode`; `incognito:true` works. Never read the new window."""
    if not hands_ardia.arc_fallback():
        space = None if normal else _incognito_space()
        try:
            _open_in_ardia(url, space)
        except hands_ardia.NoProfile as exc:
            raise HandsError(f"Ardia: {exc}") from None
        return "normal tab" if normal else f"{space or 'default'} profile tab, Ardia has no private window"
    if hands_ardia.ensure_up(_run, SLEEP):
        space = None if normal else _incognito_space()
        try:
            hands_ardia.open_url(_run, url, profile=space, sleep=SLEEP)
        except hands_ardia.OpenUnverified as exc:
            raise HandsError(f"Ardia: {exc}") from None
        except hands_ardia.ArdiaError as exc:
            try:
                return _open_window_arc(url, normal)
            except HandsError as arc_exc:
                raise _both_failed(str(exc), arc_exc) from None
        return "normal tab" if normal else f"{space or 'default'} profile tab, Ardia has no private window"
    return _open_window_arc(url, normal)


def _open_window_arc(url: str, normal: bool) -> str:
    lines = ['tell application "Arc"', "activate"]
    space = None if normal else _incognito_space()
    if space:  # an incognito window has no Spaces, so focus from a normal window
        lines += [NEED_NORMAL_WINDOW,
                  f"tell {NORMAL_WINDOW} to tell space {applescript_string(space)} to focus"]
    # The new window is not always the front one: find it by the id it did not have before.
    # Arc cannot keep a window in a variable, so look it up by index (tested 2026-11-20).
    lines += ["set oldIds to {}",
              "repeat with i from 1 to (count of windows)", "set end of oldIds to (get id of window i)",
              "end repeat",
              "make new window" if normal else "make new window with properties {incognito:true}",
              "set j to 0",
              "repeat with i from 1 to (count of windows)",
              "if (get id of window i) is not in oldIds then set j to i", "end repeat",
              'if j = 0 then error "new Arc window not found"',
              f"tell window j to make new tab with properties {{URL:{applescript_string(url)}}}",
              "end tell"]
    _osa("\n".join(lines))
    return "normal window" if normal else "incognito window"


def web_search(args: dict) -> str:
    """Incognito by default."""
    query = _need("web_search", "query", args["query"])
    normal = bool(args.get("normal"))
    where = _open_window("https://www.google.com/search?q=" + quote_plus(query), normal)
    return f"searched ({where}): {query}"


def open_url(args: dict) -> str:
    """Open a web address the model knows (a channel, a page). Same default as web_search:
    an IITM incognito window (ad blocker). normal:true opens a normal window (his logins)."""
    url = _need("open_url", "url", args["url"]).strip()
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ArgError(f"open_url: {url!r} is not an http or https address")
    # A site with saved defaults (a Space, a profile) is a logged-in site: open it there, on its
    # profile, whichever tool the model picked. The incognito default is for sites with no defaults.
    _ardia_ready()
    space = _site_space(url)
    if space:
        target = hands_prefs.profile_url(url, args.get("profile") or "")
        dest, profile = target if target else (url, "")
        _tab_in_space(space, dest)
        return f"opened {p.hostname} in {space}" + (f" on profile {profile}" if profile else "")
    normal = bool(args.get("normal"))
    where = _open_window(url, normal)
    return f"opened ({where}): {url}"


# ---- Sonora ----
def _sonora(*a: str) -> list[str]:
    return [os.environ.get("HANDS_SONORA_BIN") or "/Applications/Sonora.app/Contents/MacOS/sonora", *a]


def sonora_running(timeout: float = 10) -> bool:
    """True only if `sonora --json current` exits 0. A timeout or a run error means not running."""
    try:
        return _run(_sonora("--json", "current"), timeout).returncode == 0
    except HandsError:
        return False


def sonora_playing() -> bool | None:
    """True or False from `sonora --json current`; None when the state cannot be read."""
    try:
        r = _run(_sonora("--json", "current"), 5)
    except HandsError:
        return None
    if r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout or "")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    for k in ("state", "status", "player_state", "playbackState"):
        v = data.get(k)
        if isinstance(v, str):
            if v.lower() in ("playing", "play"):
                return True
            if v.lower() in ("paused", "pause", "stopped", "stop"):
                return False
    for k, truth in (("playing", True), ("is_playing", True), ("isPlaying", True), ("paused", False),
                     ("is_paused", False), ("isPaused", False)):
        if isinstance(data.get(k), bool):
            return data[k] if truth else not data[k]
    return None


def ensure_sonora() -> None:
    if sonora_running():
        return
    _run(["open", "-g", "-a", "Sonora"])
    start = CLOCK()
    while CLOCK() - start < SONORA_WAIT_S:
        SLEEP(1)
        left = SONORA_WAIT_S - (CLOCK() - start)
        if left > 0 and sonora_running(min(10, left)):  # a poll never runs past the 15 s budget
            return
    raise HandsError(f"Sonora did not start within {SONORA_WAIT_S} s")


SONORA_READY_S = 20  # total retry budget for "Sonora is open but not signed in yet"
_NOT_READY = ("no provider is signed in", "did not answer")


def _sonora_do(*a: str) -> str:
    """Run a sonora command. Right after launch Sonora answers before Spotify loads: retry
    those messages once per second, up to 20 s from the first attempt. Other errors fail at once."""
    start = CLOCK()
    while True:
        left = SONORA_READY_S - (CLOCK() - start)
        r = _run(_sonora(*a), max(1, min(20, left)))
        if r.returncode == 0:
            return (r.stdout or "").strip()
        text = f"{r.stderr or ''} {r.stdout or ''}".lower()
        if not any(m in text for m in _NOT_READY):
            raise HandsError(f"sonora {a[0]} failed: {_first_line(r)}")
        if CLOCK() - start + 1 >= SONORA_READY_S:
            raise HandsError("Sonora is open but not signed in yet. Try again in a few seconds.")
        SLEEP(1)


def _hits(raw: str) -> list[dict]:
    try:
        data = json.loads(raw)
    except ValueError:
        raise HandsError("sonora search gave bad JSON") from None
    if isinstance(data, dict):
        data = next((v for v in data.values() if isinstance(v, list)), [])
    return [h for h in data if isinstance(h, dict)] if isinstance(data, list) else []


def _safe_link(link) -> str:
    if not isinstance(link, str) or not link or link.startswith("-"):
        raise HandsError("bad link from Sonora")
    return link


def play(args: dict) -> str:
    query = _need("play", "query", args["query"])
    typ = args.get("type", "song")
    if query.startswith("-"):
        raise ArgError("play: query cannot start with '-'")
    ensure_sonora()
    if typ != "playlist":
        _sonora_do("play", "--search", query, "--type", typ)
        return f"playing {typ} {query}"
    link = get_alias(query)
    if link:
        _sonora_do("play", _safe_link(link))
        return f"playing playlist {query} (alias)"
    hits = _hits(_sonora_do("--json", "search", "-t", "playlist", "-n", "5", query))
    if not hits:
        raise ArgError(f"not found: no playlist matches {query!r}")
    me = os.environ.get("KAI_SPOTIFY_USER", "Suprxsidh").lower()
    want = _norm_title(query)
    exact = [h for h in hits if _norm_title(str(h.get("title", ""))) == want]
    pick = (next((h for h in exact if str(h.get("by", "")).lower() == me), None)
            or next((h for h in exact if str(h.get("by", "")).lower() == "spotify"), None)
            or (exact[0] if len(exact) == 1 else None))
    if pick is None:
        top = hits[0]
        q = f"Save {query} as {top.get('title', '')} by {top.get('by', '')}?"
        set_pending(q, waiting_tool="play")
        return f"asked: {q}"
    link = _safe_link(pick.get("link"))
    set_alias(query, link)
    _sonora_do("play", link)
    return f"playing {pick.get('title', '')} by {pick.get('by', '')} (saved as alias {query.lower()!r})"


def _norm_title(t: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", "", t.lower()).split())


def check_transport_args(args: dict) -> None:
    """Shape of transport's value. Used by the reply check and again before running."""
    from . import hands_mac

    action, value = args["action"], args.get("value")
    if action == "volume":
        if value is None:
            raise ArgError("transport: volume needs a value: 0 to 100, or up or down then 1 to "
                           f"{hands_mac.VOLUME_MAX_STEPS} steps")
        if isinstance(value, str) and not hands_mac.parse_relative(
                "transport", "volume", value, hands_mac.VOLUME_MAX_STEPS, args.get("steps")):
            raise ArgError("transport: volume value must be 0 to 100, or up or down then 1 to "
                           f"{hands_mac.VOLUME_MAX_STEPS} steps")
    elif isinstance(value, str):
        raise ArgError(f"transport: {action} value must be a whole number, not text")


def transport(args: dict) -> str:
    """next and prev take value = how many songs to move (1 to 10, default 1). prev goes that many songs
    back, never a restart (restart is its own action).
    volume takes value = 0 to 100, or "up" / "down" with steps = 1 to 10 (default 1). A missing value is an error."""
    check_transport_args(args)
    action, value = args["action"], args.get("value")
    if action in ("next", "prev") and value is not None:
        if not 1 <= value <= 10:
            raise ArgError("transport: next/prev count must be 1 to 10")
        if value > 1:
            return _transport_many(action, value)
    return _transport_once(args)


def _pick_transport_target(action: str) -> tuple:
    """Choose the player ONCE for a repeated next/prev: ("sonora",), ("browser", (win, tab)), ("key",)
    or ("none", message). Same order as _transport_once: a silent Sonora yields to a playing browser video."""
    from . import hands_media

    running = sonora_running()
    if not running or sonora_playing() is False:
        tabs = hands_media.browser_tabs(_run) or []
        playing = [t for t in tabs if t[2] == "playing"]
        if action == "next" and playing:
            return ("browser", (playing[0][0], playing[0][1]))
        if hands_media.audio_playing(_run) or hands_media.browser_video_open(_run):
            return ("key",)
    if running:
        return ("sonora",)
    return ("none", f"Sonora is not running; nothing to {action}")


_TRACK_KEYS = ("uri", "id", "link", "url", "title", "name", "artist", "by", "album")


def _sonora_track() -> str | None:
    """A text id of the current Sonora track from `sonora --json current`; None when it cannot be read."""
    try:
        r = _run(_sonora("--json", "current"), 5)
        data = json.loads(r.stdout or "") if r.returncode == 0 else None
    except (HandsError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    inner = [v for v in data.values() if isinstance(v, dict)]
    found = {k: v for d in [data, *inner] for k, v in d.items() if k in _TRACK_KEYS and isinstance(v, (str, int))}
    return json.dumps(found, sort_keys=True) if found else None


def _track_label(ident: str | None) -> str:
    try:
        d = json.loads(ident or "")
    except ValueError:
        return ""
    return str(d.get("title") or d.get("name") or "")


def _transport_many(action: str, n: int) -> str:
    """next/prev N times against ONE player, chosen before the first press, then read the result back."""
    from . import hands_media

    target = _pick_transport_target(action)
    if target[0] == "none":
        return target[1]
    name = {"sonora": "Sonora", "browser": "browser video", "key": "media key"}[target[0]]
    last = _sonora_track() if target[0] == "sonora" else None
    moved = 0
    for i in range(n):
        if target[0] == "sonora":
            _sonora_prev() if action == "prev" else _sonora_do(action)
        elif target[0] == "browser":
            hands_media._do_in_tab(_run, "next", *target[1])
        else:
            hands_media.press(_run, action)
        if i < n - 1:
            time.sleep(0.4)  # let the player settle between presses
        if target[0] == "sonora" and last is not None:
            now = _sonora_track()
            if now is not None and now != last:
                moved += 1
            last = now if now is not None else last
    head = f"{action} x{n} ({name})"
    if target[0] == "sonora" and last is not None:
        label = _track_label(last)
        now_txt = f", now: {label}" if label else ""
        if moved == n:
            return f"{head}: moved {n} of {n}{now_txt}"
        return f"{head}: moved {moved} of {n}{now_txt}, not confirmed"
    return _prev_note(action, f"{head}: pressed {n} times, track change not confirmed (the player does not show it)")


def _transport_once(args: dict) -> str:
    """Control Sonora. Never launches it: only `play` does. With Sonora closed, every action goes
    to the browser or media-key path first (hands_media), and a Mac volume number sets the Mac volume."""
    action, value = args["action"], args.get("value")
    if not sonora_running():
        if action == "volume" and value is not None:
            # Never open Sonora for a volume change (bug 2026-11-20: "volume 100" opened it over YouTube).
            if isinstance(value, int) and not 0 <= value <= 100:
                raise ArgError("transport: volume must be 0 to 100")
            from . import hands_mac

            return hands_mac.mac_control({"action": "volume", "value": str(value), "steps": args.get("steps")}) + \
                " (Mac volume; Sonora is closed)"
        from . import hands_media

        said = hands_media.handle(action, _run)
        return _prev_note(action, said) if said else f"Sonora is not running; nothing to {action}"
    if action in ("pause", "resume", "next", "prev"):
        # Act on what is playing now: Sonora is open but silent, and a browser video plays.
        from . import hands_media

        if sonora_playing() is False:
            tabs = hands_media.browser_tabs(_run)
            if tabs and any(t[2] == "playing" for t in tabs):
                said = hands_media.handle(action, _run)
                if said:
                    return _prev_note(action, said)
    if action == "pause":
        _sonora_do("pause")
        return "paused"
    if action == "resume":
        _sonora_do("play")
        return "resumed"
    if action == "restart":  # "play that again": back to the start of the current song
        _sonora_do("seek", "0")
        return "restarted"
    if action == "volume":
        if isinstance(value, str):  # relative: Sonora takes +N / -N, then read the level back
            from . import hands_mac

            direction, steps = hands_mac.parse_relative("transport", "volume", value, hands_mac.VOLUME_MAX_STEPS, args.get("steps"))
            delta = hands_mac.VOLUME_NOTCH * steps
            before = _sonora_do("volume")
            _sonora_do("volume", f"{'+' if direction == 'up' else '-'}{delta}")
            after = _sonora_do("volume")
            text = f"volume {direction} {steps}"
            if before.strip().isdigit() and after.strip().isdigit():
                b, a = int(before), int(after)
                text += f" ({b} to {a})"
                want = b + delta if direction == "up" else b - delta
                if a != want:
                    text += f", stopped at {a}: the limit is {'100' if a == 100 else '0'}"
            return text
        if not 0 <= value <= 100:
            raise ArgError("transport: volume must be 0 to 100")
        before = _sonora_do("volume")
        _sonora_do("volume", str(value))
        after = _sonora_do("volume")
        if before.strip().isdigit() and after.strip().isdigit():
            return f"volume {value} ({int(before)} to {int(after)})"
        return f"volume {value} (before value not readable)"
    if action == "prev":
        _sonora_prev()
        return "prev (previous song)"
    _sonora_do(action)
    return action


def _sonora_prev() -> None:
    """One real step back. A player's prev only restarts the song when it is more than a few seconds in,
    so go to the start first: then prev lands on the previous track."""
    _sonora_do("seek", "0")
    _sonora_do("prev")


def _prev_note(action: str, said: str) -> str:
    """The browser and the media key have no seek: say that prev may only restart the song."""
    return f"{said} (no seek here: previous may only restart this song)" if action == "prev" else said


# ---- projects ----
def _roots() -> list[Path]:
    raw = os.environ.get("HANDS_PROJECT_ROOTS")
    parts = raw.split(os.pathsep) if raw is not None else ["~/opencode-projects", "~/coding-projects"]
    return [Path(p).expanduser() for p in parts if p]


def project_entries() -> list[dict]:
    """Every folder Kai knows: {kind, path, name}, kind "project" or "container"."""
    from . import project_list
    from .managers import project_paths

    try:
        brain = project_paths(Path(brain_root()))
    except OSError:
        brain = {}
    return project_list.list_entries(_roots(), brain)


def project_folders() -> dict[str, str]:
    """project name -> existing folder. Containers (folders of projects) are left out."""
    from . import project_list

    return project_list.projects_only(project_entries())


def _norm(s: str) -> str:
    return s.strip().lower().replace("_", "-").replace(" ", "-")


def _project(tool: str, name: str) -> tuple[str, str]:
    folders = project_folders()
    hit = [k for k in folders if _norm(k) == _norm(name)]
    if len(hit) != 1:
        raise ArgError(f"project not on the list: {name}")
    return hit[0], folders[hit[0]]


def _wezterm_spawn(folder: str, prompt: str) -> bool:
    """New window in a running WezTerm (about 0.02 s). False when WezTerm is not running."""
    from . import builds

    argv = ["wezterm", "cli", "spawn", "--new-window", "--cwd", folder, "--", builds._claude_binary()]
    if prompt:
        argv.append(prompt)
    try:
        if _run(argv, timeout=5).returncode != 0:
            return False
    except HandsError:
        return False
    _run(["open", "-a", "WezTerm"], timeout=5)  # bring it to the front
    return True


def claude_in_wezterm(args: dict) -> str:
    name, prompt = args["project"].strip(), args.get("prompt", "").strip()
    if prompt.startswith("-"):
        raise ArgError("claude_in_wezterm: prompt cannot start with '-'")
    if prompt and not args.get("_confirmed"):  # a prompt is an instruction to an agent that can push or delete: one tap
        question = f"Start Claude in {name or 'home'} with: {prompt}?"
        set_pending(question, payload={"claude": {"project": name, "prompt": prompt}}, waiting_tool="claude_in_wezterm")
        raise HandsError(question)
    if name:
        name, folder = _project("claude_in_wezterm", name)
    else:
        name, folder = "home", str(Path.home())
    if not _wezterm_spawn(folder, prompt):  # WezTerm not running: start it the slow way
        ok, err = _launcher.wezterm_launch(folder, prompt)
        if not ok:
            raise HandsError(err or "wezterm failed")
    return f"claude in {name}" + (f" with: {prompt}" if prompt else "")


ROUTINE_ACTIONS = ("status", "dry", "run")


def _routine_status_text() -> str:
    """Same text as `agentic routines status`."""
    import contextlib
    import io

    from . import cli

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli._routines_status()
    return buf.getvalue().strip()


def _routine_live_run() -> str:
    """Same function as `agentic routines run --live`. It keeps the office check (no assume_office)."""
    import contextlib
    import io
    from types import SimpleNamespace

    from . import cli

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli._routines_run(SimpleNamespace(live=True, assume_office=False))
    return buf.getvalue().strip()


def routine(args: dict) -> str:
    """Kai's own routines (the office morning routine). Not a macOS Shortcut."""
    action = str(args.get("action", "")).strip().lower()
    if action not in ROUTINE_ACTIONS:
        raise ArgError(f"routine: action must be one of {', '.join(ROUTINE_ACTIONS)}")
    if action == "status":
        return _routine_status_text()
    if action == "dry":
        return ("Dry run, nothing launched. The office morning routine, only at the office on a workday: "
                "shows a countdown, then opens OpenVPN Connect and Antigravity IDE and starts /good-morning.\n"
                + _routine_status_text())
    if not args.get("_confirmed"):  # a live run opens real apps: one tap
        question = "Run the office morning routine now (opens OpenVPN Connect and Antigravity)?"
        set_pending(question, payload={"routine": {"action": "run"}}, waiting_tool="routine")
        raise HandsError(question)
    return _routine_live_run() or "routine ran"


IDE_APP ="Antigravity IDE"  # "Antigravity" alone is the 2.0 agent app; he wants the editor


def antigravity_open(args: dict) -> str:
    name, folder = _project("antigravity_open", _need("antigravity_open", "project", args["project"]))
    r = _run(["open", "-a", IDE_APP, folder])
    if r.returncode != 0:
        raise HandsError(f"open {IDE_APP} failed: {_first_line(r)}")
    return f"opened {name} in Antigravity"


def none(args: dict) -> str:
    return "nothing to do"


CALL_END_MARK = "call_end"


def end_call(args: dict) -> str:
    """The model judged that he wants the Kai call to stop. Does nothing itself: the call loop
    (call.py) reads this mark in the result and hangs up."""
    return CALL_END_MARK
