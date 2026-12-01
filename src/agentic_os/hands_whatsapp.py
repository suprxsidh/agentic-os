"""Kai WhatsApp send. whatsapp_send only prepares a message; confirm sends the saved one.

The model never gives the number or the final text on send: code reads both from the pending
payload. Contacts are read only when whatsapp_send runs. Must not import hands.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

from . import private_io
from .config import brain_root
from . import hands_trace
from .hands_store import (ArgError, HandsError, get_alias, peek_payload, peek_sendable_question, set_alias, set_pending,
                          take_pending_payload)

WAIT_S = 5
LOAD_PAUSE_S = 1.8  # the text appears a moment after the chat opens; Return too early leaves a draft
MOBILE_LABELS = {"mobile", "iphone"}

_CONTACTS_SCRIPT = '''
tell application "Contacts"
  set out to ""
  repeat with p in people
    set nk to ""
    try
      set nk to nickname of p
    end try
    set ph to ""
    repeat with n in phones of p
      set ph to ph & (label of n) & "=" & (value of n) & ";"
    end repeat
    set out to out & (name of p) & tab & nk & tab & ph & linefeed
  end repeat
  return out
end tell
'''


def _default_run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


def _read_contacts() -> list[dict]:
    """Read-only: names, nickname and phones from Contacts. Used outside tests only."""
    try:
        r = subprocess.run(["osascript", "-e", _CONTACTS_SCRIPT], capture_output=True, text=True,
                           timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise HandsError(f"could not read Contacts: {exc}") from None
    if r.returncode != 0:
        raise HandsError(f"could not read Contacts: {(r.stderr or '').strip()[:80]}")
    rows = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 3 or not parts[0].strip():
            continue
        phones = []
        for item in parts[2].split(";"):
            label, _, value = item.partition("=")
            label = re.sub(r"[^a-z]", "", label.lower())  # "_$!<Mobile>!$_" becomes "mobile"
            if value.strip():
                phones.append({"label": label, "value": value.strip()})
        rows.append({"name": parts[0].strip(), "nickname": parts[1].strip(), "phones": phones})
    return rows


WA_CONTACTS_DB = Path.home() / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ContactsV2.sqlite"


def _read_whatsapp_contacts() -> list[dict]:
    """Read-only copy of WhatsApp's own address book: your phone's saved names, WhatsApp users only."""
    import sqlite3
    from collections import OrderedDict

    uri = f"file:{WA_CONTACTS_DB}?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            rows = con.execute(
                "select ZFULLNAME, ZGIVENNAME, ZPHONENUMBER from ZWAADDRESSBOOKCONTACT "
                "where ZPHONENUMBER is not null and ZPHONENUMBER != '' and ZFULLNAME is not null").fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        hands_trace.note(contacts_error=f"{type(exc).__name__}: {str(exc)[:80]}")
        return []
    people: "OrderedDict[str, dict]" = OrderedDict()
    for full, _given, number in rows:
        who = people.setdefault(full.strip(), {"name": full.strip(), "nickname": "", "phones": []})
        who["phones"].append({"label": "mobile", "value": str(number).strip()})
    return list(people.values())


def _contacts_running() -> bool:
    return subprocess.run(["pgrep", "-x", "Contacts"], capture_output=True).returncode == 0


def _read_all_contacts() -> list[dict]:
    """WhatsApp's own list: fast, and only people who can receive the message.

    The Mac Contacts app is off by default: it is slow (about 15 s) and it opens a window.
    HANDS_CONTACTS_FALLBACK=1 turns it on; Kai then quits it again if she opened it."""
    people = _read_whatsapp_contacts()
    if people:
        hands_trace.note(contacts_source="whatsapp")
        return people
    if os.environ.get("HANDS_CONTACTS_FALLBACK") != "1":
        raise HandsError("Can't read WhatsApp's contacts. Give DictationAgent Full Disk Access, then try again.")
    was_running = _contacts_running()
    try:
        hands_trace.note(contacts_source="mac_contacts")
        return _read_contacts()
    finally:
        if not was_running:
            subprocess.run(["osascript", "-e", 'tell application "Contacts" to quit'], capture_output=True)


RUNNER = _default_run  # tests replace these four
CONTACTS_READER = _read_all_contacts
SLEEP = time.sleep
CLOCK = time.monotonic


def _run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    try:
        return RUNNER(argv, timeout)
    except subprocess.TimeoutExpired:
        raise HandsError(f"{argv[0]} timed out") from None
    except OSError as exc:
        raise HandsError(f"could not run {argv[0]}: {exc.strerror or exc}") from None


# ---- resolving a name ----
def _ask(question: str, text: str, alias: str, options: list[str] | None = None, contact: str | None = None,
         held: dict | None = None) -> HandsError:
    payload = {"text": text, "alias": alias}
    if held:  # an earlier draft still waiting for his yes: it rides along, so this question never drops it
        payload["held"] = held
    if contact:  # "What should I say?": the contact stays here, the answer is the text
        payload["contact"] = contact
    set_pending(question, payload=payload, waiting_tool="whatsapp_send", options=options)
    return HandsError(question)


_PLACEHOLDERS = {"", "saved", "saved text", "saved message", "the saved text", "the saved message", "placeholder", "tbd", "none"}


def _is_placeholder(text) -> bool:
    """Empty, blank or a stand-in word (the model wrote "saved" for text that code holds)."""
    return not isinstance(text, str) or text.strip().strip("<>[]()\"'`.*_-").strip().lower() in _PLACEHOLDERS


def _or_list(names: list[str]) -> str:
    return (", ".join(names[:-1]) + " or " + names[-1]) if len(names) > 2 else " or ".join(names)


def _by_name(contacts: list[dict], name: str) -> dict | None:
    return next((c for c in contacts if c["name"].strip().lower() == name.strip().lower()), None)


def _squash(text: str) -> str:
    """Letters and digits only, lower case, repeated characters collapsed: "Mukkuuuuu" and "Mukku" both give "muku"."""
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[^a-z0-9]", "", text.lower()))


def closest_names(contacts: list[dict], spoken: str, limit: int = 3) -> list[str]:
    """Names that look like what was said, for the "Who is X?" question."""
    import difflib

    key = _squash(spoken)
    scored = []
    for c in contacts:
        first = _squash(c["name"].split()[0]) if c["name"].split() else ""
        best = max(difflib.SequenceMatcher(None, key, _squash(c["name"])).ratio(),
                   difflib.SequenceMatcher(None, key, first).ratio())
        if best >= 0.6:
            scored.append((best, c["name"]))
    by_name = {c['name']: c for c in contacts}
    ranked = sorted(scored, key=lambda t: (-_sent(by_name[t[1]]), -t[0]))
    return [n for _, n in ranked[:limit]]


def _read_frequency() -> dict[str, int]:
    """Messages you sent each one-to-one chat in the last 60 days, keyed by squashed name. {} if unreadable."""
    import sqlite3

    try:
        con = sqlite3.connect(f"file:{WA_CHAT_DB}?mode=ro", uri=True, timeout=2)
        try:
            rows = con.execute(
                "select s.ZPARTNERNAME, sum(m.ZISFROMME) from ZWAMESSAGE m join ZWACHATSESSION s "
                "on m.ZCHATSESSION = s.Z_PK where s.ZCONTACTJID like '%@s.whatsapp.net' "
                "and m.ZMESSAGEDATE > ? group by s.Z_PK",
                (time.time() - _CORE_DATA_EPOCH - 60 * 86400,)).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return {}
    return {_squash(n or ""): int(c or 0) for n, c in rows if n}


FREQ_READER = _read_frequency  # tests replace this


_freq_cache: tuple = (None, 0.0, {})


def _freq() -> dict:
    """One read of the message list per command, not one per candidate (a read takes about 170 ms)."""
    global _freq_cache
    reader, stamp, data = _freq_cache
    if reader is not FREQ_READER or time.monotonic() - stamp > 20:
        _freq_cache = (FREQ_READER, time.monotonic(), FREQ_READER())
    return _freq_cache[2]


def _sent(contact: dict) -> int:
    return _freq().get(_squash(contact["name"]), 0)


def _by_frequency(found: list[dict]) -> list[dict]:
    return sorted(found, key=lambda c: -_sent(c))


def _candidates(contacts: list[dict], spoken: str) -> list[dict] | None:
    """Matches for a spoken name in spec order. None means no match at all."""
    key = spoken.strip().lower()
    alias = get_alias(key)
    if alias:
        names = alias if isinstance(alias, list) else [alias]
        found = [c for c in (_by_name(contacts, n) for n in names) if c]
        if found:
            return found
    for strong, test in ((True, lambda c: c["name"].strip().lower() == key),
                         (True, lambda c: (c.get("nickname") or "").strip().lower() == key),
                         (False, lambda c: c["name"].strip().lower().split()[:1] == [key])):
        found = [c for c in contacts if test(c)]
        if found:
            return found if strong else _with_loose(found, contacts, key)
    squashed = _squash(key)  # stretched or spelled differently: Mukku is Mukkuuuuu
    if len(squashed) >= 3:
        found = [c for c in contacts if _squash(c["name"]) == squashed or _squash(c.get("nickname") or "") == squashed
                 or (c["name"].split() and _squash(c["name"].split()[0]) == squashed)]
        if found:
            return _with_loose(found, contacts, key)
    loose = _with_loose([], contacts, key)
    return loose or None


def _with_loose(found: list[dict], contacts: list[dict], key: str) -> list[dict]:
    """Add contacts whose name merely contains what was said: "rishi" also finds Hrishikesh."""
    squashed = _squash(key)
    if len(squashed) < 4:
        return found
    more = [c for c in contacts if c not in found and squashed in _squash(c["name"])]
    return found + more


def _number(contact: dict, text: str, alias: str) -> str:
    phones = contact.get("phones") or []
    name = contact["name"]
    if not phones:
        raise _ask(f"No number for {name}. Say the number once.", text, alias)
    mobiles = [p for p in phones if p["label"].lower() in MOBILE_LABELS]
    if len(mobiles) > 1:
        both = " or ".join(p["value"] for p in mobiles)
        raise _ask(f"{name} has two mobiles: {both}. Which one?", text, alias)
    return (mobiles or phones)[0]["value"]


def remember_name(args: dict) -> str:
    """Teach Kai a nickname: "remember that bro is Hrishikesh". Saved as an alias, used from then on."""
    alias, who = (args.get("alias") or "").strip(), (args.get("contact") or "").strip()
    if not alias or not who:
        raise ArgError("remember_name: needs a nickname and a contact")
    found = _candidates(CONTACTS_READER(), who)
    if not found:
        raise ArgError(f"No contact called {who}. Say the name as it is saved in WhatsApp.")
    if len(found) > 1:
        raise HandsError(_or_list([c["name"] for c in found]) + "?")
    set_alias(alias.lower(), found[0]["name"])
    return f"Saved: {alias} is {found[0]['name']}"


_BORING_FRONT = {"", "WhatsApp", "NotificationCenter", "Notification Center", "UserNotificationCenter",
                 "terminal-notifier"}


def _front_file() -> Path:
    return brain_root() / "kai" / "hands_prev_app.txt"


def _remember_front_app() -> None:
    """The app he is using when he speaks. The click on the notification changes the front app later."""
    try:
        r = _default_run(["osascript", "-e", 'tell application "System Events" to get name of first application '
                          'process whose frontmost is true'], 5)
        name = r.stdout.strip() if r.returncode == 0 else ""
        if name and name not in _BORING_FRONT:
            _front_file().parent.mkdir(parents=True, exist_ok=True)
            _front_file().write_text(f"{time.time()}\n{name}\n")
    except Exception:
        pass


def _saved_front_app() -> str:
    try:
        stamp, name = _front_file().read_text().splitlines()[:2]
        return name if time.time() - float(stamp) < 600 else ""
    except Exception:
        return ""


def whatsapp_send(args: dict) -> str:
    """Prepare a message. Saves {number, text, name}. Never sends."""
    spoken, text = args["contact"].strip(), args.get("text", "")
    saved = take_pending_payload()
    ready = bool(saved) and all(k in saved for k in ("number", "text", "name"))
    held = saved if ready else (saved.get("held") if saved and isinstance(saved.get("held"), dict) else None)
    try:
        return _prepare(spoken, text, saved, held)
    except HandsError:
        if held and not peek_payload():  # the new draft failed without a question of its own: keep the old one
            _put_draft(held)
        raise


def _draft_question(d: dict) -> str:
    return f"Send to {d['name']}: {d['text']}?"


def _put_draft(d: dict) -> None:
    set_pending(_draft_question(d), payload=d, waiting_tool="confirm")


MAX_DRAFTS = 5


def _queue_draft(held: dict, new: dict) -> str:
    """A second draft while one waits for his yes: it joins the queue behind the first. Nothing is overwritten."""
    queue = list(held.get("queue") or [])
    if held["number"] == new["number"] and held["text"] == new["text"]:  # the same draft again: new card, no copy
        _put_draft({**held, "id": new["id"]})
        return _draft_question(held)
    if any(d["number"] == new["number"] and d["text"] == new["text"] for d in queue):
        _put_draft(held)
        return _draft_question(held) + " That draft is already waiting."
    if len(queue) + 2 > MAX_DRAFTS:
        _put_draft(held)
        raise HandsError(f"{MAX_DRAFTS} drafts are waiting already. Say yes or no to the first one: "
                         f"{_draft_question(held)}")
    _put_draft({**held, "queue": queue + [new]})
    return (_draft_question(held) + f" Then {len(queue) + 1} more waiting: "
            + "; ".join(_draft_question(d) for d in [*queue, new]))


def _next_draft(payload: dict) -> str:
    """After a draft is sent or dropped: the next queued draft becomes the open question. "" when none."""
    queue = list(payload.get("queue") or [])
    if not queue:
        return ""
    nxt = {**queue[0], "id": secrets.token_hex(4)}
    if queue[1:]:
        nxt["queue"] = queue[1:]
    _put_draft(nxt)
    return _draft_question(nxt)


def _prepare(spoken: str, text: str, saved: dict | None, held: dict | None) -> str:
    follow_up = bool(saved and saved.get("alias") and "number" not in saved and "text" in saved)
    if follow_up:
        if not _is_placeholder(saved["text"]):
            text = saved["text"]  # the saved text wins over what the model repeats
        original = saved["alias"]
        if saved.get("contact"):  # answering "What should I say to X?": X is kept, the answer is the text
            spoken = saved["contact"]
    if _is_placeholder(text):  # never prepare an empty or stand-in message
        raise _ask(f"What should I say to {spoken}?", "", original if follow_up else spoken, contact=spoken, held=held)
    contacts = CONTACTS_READER()
    found = _candidates(contacts, spoken)
    if not found:
        near = closest_names(contacts, spoken)
        hint = f" Closest: {', '.join(near)}. Say the name." if near else ""
        raise _ask(f"Who is {spoken}?{hint}", text, spoken if not follow_up else original, options=near, held=held)
    if len(found) > 1:
        found = _by_frequency(found)  # the people he writes to most come first
        top, second = _sent(found[0]), _sent(found[1])
        if not (top >= 100 and top >= 3 * max(second, 1)):  # one clear favourite is picked; the notice names them
            raise _ask(_or_list([c["name"] for c in found]) + "?", text, spoken if not follow_up else original,
                       options=[c["name"] for c in found], held=held)
        found = found[:1]
    contact = found[0]
    alias = original if follow_up else spoken
    number = _number(contact, text, alias)
    if follow_up and _candidates(contacts, original) is None:  # it was "Who is X?": learn X
        set_alias(original, contact["name"])
    _remember_front_app()
    question = f"Send to {contact['name']}: {text}?"
    draft = {"number": number, "text": text, "name": contact["name"], "id": secrets.token_hex(4)}  # the phone card carries this id; a tap must match it
    if held:  # another draft already waits: queue this one behind it
        return _queue_draft(held, draft)
    set_pending(question, payload=draft,
                waiting_tool="confirm")  # live 2026-11-22: "whatsapp_send" here re-prepared on every reply, even "play"
    return question


# ---- sending ----
def _log(name: str, text: str) -> None:
    """One row per send attempt: name and length only. Never raises."""
    path = Path(os.environ.get("HANDS_LOG") or Path(brain_root()) / "kai" / "hands_log.jsonl").expanduser()
    try:
        private_io.append_private(path, json.dumps({"ts": round(time.time(), 1), "name": hands_trace.name_id(name), "text_len": len(text)}) + "\n")
    except OSError:
        pass


def _whatsapp_in_front() -> bool:
    script = ('tell application "System Events" to get name of first application process '
              'whose frontmost is true')
    r = _run(["osascript", "-e", script])
    return r.returncode == 0 and r.stdout.strip() == "WhatsApp"


def _wait_for_whatsapp() -> None:
    start = CLOCK()
    while not _whatsapp_in_front():
        if CLOCK() - start >= WAIT_S:
            raise HandsError("WhatsApp did not come to the front in 5 seconds. Is it open and signed in?")
        SLEEP(0.25)


WA_CHAT_DB = Path.home() / "Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite"
_CORE_DATA_EPOCH = 978307200  # seconds from 1970 to 2001
VERIFY_S = 3.0
MAX_PRESSES = 3


def _sent_in_db(text: str, since_epoch: float) -> bool | None:
    """True if WhatsApp's own message list holds this exact outgoing text since `since_epoch`.
    None when the list can not be read. Read-only; nothing is logged or printed."""
    import sqlite3

    try:
        con = sqlite3.connect(f"file:{WA_CHAT_DB}?mode=ro", uri=True, timeout=1)
        try:
            rows = con.execute(
                "select ZTEXT from ZWAMESSAGE where ZISFROMME = 1 and ZMESSAGEDATE > ? "
                "order by ZMESSAGEDATE desc limit 40", (since_epoch - _CORE_DATA_EPOCH,)).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return None
    return any((r[0] or "").strip() == text.strip() for r in rows)


SENT_CHECK = _sent_in_db  # tests replace this
USE_AX_SEND = False  # the Send button was not found by accessibility on 2026-11-18; Return plus the DB check works

_AX_SEND = '''
tell application "System Events"
  tell process "WhatsApp"
    try
      set b to first button of window 1 whose description is "Send"
    on error
      set b to first UI element of entire contents of window 1 whose role is "AXButton" and description is "Send"
    end try
    perform action "AXPress" of b
  end tell
end tell
'''


def _press_send(first: bool) -> tuple[bool, str]:
    """Press Send. (ok, method). The button first; Return when the button can not be found."""
    if USE_AX_SEND and first:
        r = _run(["osascript", "-e", _AX_SEND], timeout=8)
        if r.returncode == 0:
            return True, "ax"
        hands_trace.note(ax_error=(r.stderr or "").strip()[:100])
    r = _run(["osascript", "-e", 'tell application "System Events" to key code 36'])
    return r.returncode == 0, "return"


def _verified(text: str, since: float) -> bool | None:
    """Poll up to VERIFY_S for the sent message. None means the check is not available."""
    start = CLOCK()
    while True:
        seen = SENT_CHECK(text, since)
        if seen is None or seen:
            return seen
        if CLOCK() - start >= VERIFY_S:
            return False
        SLEEP(0.5)


def _frontmost_name() -> str:
    r = _run(["osascript", "-e", 'tell application "System Events" to get name of first application process '
              'whose frontmost is true'])
    return r.stdout.strip() if r.returncode == 0 else ""


def _was_running() -> bool:
    return _run(["pgrep", "-x", "WhatsApp"]).returncode == 0


def _give_screen_back(previous: str, was_running: bool) -> None:
    """The send needs WhatsApp in front for a moment. Afterwards put back what he was doing."""
    if not was_running:
        _run(["osascript", "-e", 'tell application "System Events" to set visible of process "WhatsApp" to false'])
    if previous and previous != "WhatsApp":
        _run(["osascript", "-e", f'tell application "{previous.replace(chr(34), "")}" to activate'])


def _send(payload: dict) -> str:
    previous, was_running = _frontmost_name(), _was_running()
    if previous in _BORING_FRONT:  # a click on the notification made Notification Center the front app
        previous = _saved_front_app() or previous
    try:
        return _send_in_front(payload)
    finally:
        _give_screen_back(previous, was_running)


def _send_in_front(payload: dict) -> str:
    name, text = payload["name"], payload["text"]
    if not isinstance(text, str) or not text.strip():  # defence in depth: never press Return on an empty box
        raise HandsError("Nothing to send: the message is empty")
    digits = re.sub(r"\D", "", payload["number"])
    _log(name, text)
    since = time.time() - 2
    r = _run(["open", f"whatsapp://send?phone={digits}&text={quote(text, safe='')}"])
    if r.returncode != 0:
        raise HandsError("could not open WhatsApp link")
    _wait_for_whatsapp()
    SLEEP(LOAD_PAUSE_S)
    for _ in range(MAX_PRESSES):  # the draft can fill in after the first Return: press again, never blindly
        pressed, method = _press_send(first=_ == 0)
        if not pressed:
            return f"Typed to {name}. Typed, press Return yourself"
        seen = _verified(text, since)
        hands_trace.note(send_method=method, send_presses=_ + 1, send_verified={True: "yes", False: "no", None: "unavailable"}[seen])
        if seen:
            return f"Sent to {name}"
        if seen is None:  # the message list can not be read: Return was pressed, nothing shows it went out
            return f"Pressed Return for {name}, not confirmed"
        SLEEP(1.5)
        if not _whatsapp_in_front():
            break
    return f"Typed to {name} but it did not send. Typed, press Return yourself"


def confirm(args: dict) -> str:
    """Send the saved message on "yes". Anything else drops it. Nothing else is read from args."""
    payload = take_pending_payload()
    said_yes = str(args.get("answer", "")).strip().lower() == "yes"
    if payload and isinstance(payload.get("unsure"), dict):  # "Did you mean <guess>?" (misheard name)
        if not said_yes:
            return "Okay, dropped."
        from . import hands

        return hands.run_guess(payload["unsure"])
    if said_yes and payload and isinstance(payload.get("claude"), dict):  # a held outward Claude request
        from . import hands_tools

        return hands_tools.claude_in_wezterm({**payload["claude"], "_confirmed": True})
    if said_yes and payload and isinstance(payload.get("routine"), dict):  # a held routine run
        from . import hands_tools

        return hands_tools.routine({"action": "run", "_confirmed": True})
    if not said_yes or not payload or not all(k in payload for k in ("number", "text", "name")):
        nxt = _next_draft(payload) if payload else ""
        return "Okay, nothing sent." + (f" Next draft: {nxt}" if nxt else "")
    result = _send(payload)
    nxt = _next_draft(payload)
    return result + (f" Next draft: {nxt}" if nxt else "")


def confirm_tap(card_id: str, answer: str) -> tuple[bool, str]:
    """A signed tap from the phone card. (False, reason) when the card is not the saved message: nothing
    is sent and the saved message stays. Otherwise (True, confirm's own result text)."""
    payload = peek_payload()
    if not card_id or not payload or not isinstance(payload.get("id"), str) or payload["id"] != card_id \
            or not all(k in payload for k in ("number", "text", "name")):
        return False, "That card is old. Nothing sent."
    return True, confirm({"answer": "yes" if answer == "yes" else "no"})


def confirm_button(question: str, choice: str) -> str:
    """A notification button was clicked. Acts only if the saved message is still the one shown."""
    if peek_sendable_question() != question:
        return "Already answered, nothing sent."
    return confirm({"answer": "yes" if choice in ("Send", "Start") else "no"})
