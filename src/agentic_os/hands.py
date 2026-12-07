"""Kai voice hands: `agentic hands "<text>"`. One model call turns text into up to 5 tool steps.

Block 2: real tools live in hands_tools.py. No keyword routing: the model picks.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import string
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import hands_ardia, hands_brain, hands_create, hands_files, hands_mac, hands_spoken, hands_prefs, last_target, now_playing, hands_tools, hands_trace, hands_verify, hands_whatsapp
from . import private_io
from .config import brain_root, state_dir
from .hands_store import (PENDING_TTL_S, ArgError, HandsError, get_alias, load_aliases, set_alias,  # noqa: F401
                          attach_to_pending, peek_payload, peek_pending_meta, peek_sendable_question, set_pending, take_pending, take_pending_full, take_pending_payload)
from .providers import ChatMessage, ProviderError
from .task_model import CATEGORIES

MAX_STEPS = 5
FAST_MAX_STEPS = 2
_ENUM = {
    "type": ["song", "album", "artist", "playlist"],
    "action": ["pause", "resume", "restart", "next", "prev", "volume"],
    "answer": ["yes", "no"],
}
_TOOL_ENUM = {  # per tool: the generic _ENUM key would clash with transport's "action"
    ("mac_control", "action"): list(hands_mac.ACTIONS),
    ("add_task", "category"): list(CATEGORIES),
    ("reminder", "effort"): ["S", "M", "L"],
}
_FREE_TEXT = {("build_answer", "answer")}  # his own words, not the yes or no list of the generic answer key


REGISTRY: dict[str, tuple[dict, object]] = {
    "open_app": ({"name": (str, True)}, hands_tools.open_app),
    "close_app": ({"name": (str, True)}, hands_tools.close_app),
    "arc_open": ({"space": (str, True), "item": (str, True), "profile": (str, False)},
                 hands_tools.arc_open),
    "web_search": ({"query": (str, True), "normal": (bool, False)}, hands_tools.web_search),
    "open_url": ({"url": (str, True), "normal": (bool, False), "profile": (str, False)},
                 hands_tools.open_url),
    "play": ({"query": (str, True), "type": (str, False)}, hands_tools.play),
    "transport": ({"action": (str, True), "value": ((int, str), False), "steps": (int, False)},
                  hands_tools.transport),
    "claude_in_wezterm": ({"project": (str, True), "prompt": (str, False)},
                          hands_tools.claude_in_wezterm),
    "antigravity_open": ({"project": (str, True)}, hands_tools.antigravity_open),
    "routine": ({"action": (str, True)}, hands_tools.routine),
    "whatsapp_send": ({"contact": (str, True), "text": (str, True)}, hands_whatsapp.whatsapp_send),
    "plate": ({}, hands_brain.plate),
    "add_task": ({"text": (str, True), "category": (str, True), "due": (str, False)}, hands_brain.add_task),
    "note_to_kai": ({"text": (str, True)}, hands_brain.note_to_kai),
    "remember_name": ({"alias": (str, True), "contact": (str, True)}, hands_whatsapp.remember_name),
    "next_event": ({"days": (int, True)}, hands_brain.next_event),
    "add_event": ({"title": (str, True), "start": (str, True), "minutes": (int, True)},
                  hands_brain.add_event),
    "mac_control": ({"action": (str, True), "value": (str, False), "steps": (int, False)},
                    hands_mac.mac_control),
    "run_shortcut": ({"name": (str, True)}, hands_mac.run_shortcut),
    "timer": ({"minutes": (int, False), "seconds": (int, False), "label": (str, False)}, hands_mac.timer),
    "reminder": ({"text": (str, True), "when": (str, False), "deadline": (str, False), "effort": (str, False),
                  "first_step": (str, False)}, hands_mac.reminder),
    "find_file": ({"query": (str, True), "days": (int, False)}, hands_files.find_file),
    "project_status": ({"project": (str, True)}, hands_brain.project_status),
    "build_propose": ({"project": (str, True), "change": (str, False)}, hands_brain.build_propose),
    "build_status": ({"project": (str, False)}, hands_brain.build_status),
    "build_start": ({"project": (str, True)}, hands_brain.build_start),
    "build_approve": ({"project": (str, False), "answer": (str, True)}, hands_brain.build_approve),
    "build_stop": ({"project": (str, False)}, hands_brain.build_stop),
    "build_ready": ({"project": (str, False)}, hands_brain.build_ready),
    "build_merge": ({"project": (str, False)}, hands_brain.build_merge),
    "build_answer": ({"project": (str, False), "answer": (str, True)}, hands_brain.build_answer),
    "apk_build": ({"project": (str, True), "task": (str, True)}, hands_brain.apk_build),
    "project_create": ({"name": (str, True), "idea": (str, True)}, hands_create.project_create),
    "confirm": ({"answer": (str, True)}, hands_whatsapp.confirm),
    "end_call": ({}, hands_tools.end_call),
    "none": ({}, hands_tools.none),
}


# The apps each tool may start. A tuple of names, "*" (any app: the tool opens things in their own app),
# or a callable(args) -> tuple. Any other new app after a step is logged as unexpected_launch.
MAY_LAUNCH: dict[str, object] = {
    "open_app": lambda a: (str(a.get("name", "")),),
    "close_app": (),
    "arc_open": ("Ardia", "Arc"), "web_search": ("Ardia", "Arc"), "open_url": ("Ardia", "Arc"),
    "play": ("Sonora",),
    "transport": (),
    "claude_in_wezterm": ("WezTerm",),
    "antigravity_open": ("Antigravity IDE",),
    "routine": "*",
    "whatsapp_send": ("WhatsApp", "Contacts"), "remember_name": ("Contacts",), "confirm": ("WhatsApp", "Contacts"),
    "plate": ("Calendar",), "add_task": (), "note_to_kai": (),
    "next_event": ("Calendar",), "add_event": ("Calendar",),
    "mac_control": (), "run_shortcut": "*", "timer": (), "reminder": ("Reminders",),
    "find_file": "*",
    "project_status": (), "build_propose": (), "build_status": (), "build_start": (), "build_approve": (), "project_create": (),
    "build_stop": (), "build_ready": (), "build_merge": (), "build_answer": (), "apk_build": (),
    "end_call": (),
    "none": (),
}
RUNNING_APPS = hands_tools.running_apps  # tests replace this

# What each tool needs from outside. `agentic doctor` checks these, read-only. A need is one of:
#   ("binary", name_or_path)
#   ("permission", "automation" | "accessibility", target_app)   (accessibility: target_app is "")
#   ("app_setting", app, setting_key)   (setting_key is a check in doctor.SETTING_CHECKS)
_SONORA = hands_tools._sonora()[0]
_OSA = ("binary", "osascript")
_ARDIA = ("binary", hands_ardia.binary())  # the browser hand; Arc below is the fallback until 2026-12-22
_ARC = ("permission", "automation", "Arc")
_ARC_JS = ("app_setting", "Arc", "allow_js_apple_events")
NEEDS: dict[str, list[tuple]] = {
    "open_app": [("binary", "open")],
    "close_app": [_OSA],
    "arc_open": [_ARDIA, _OSA, _ARC],
    "web_search": [_ARDIA, ("binary", "open")],
    "open_url": [_ARDIA, ("binary", "open")],
    "play": [("binary", _SONORA)],
    "transport": [("binary", _SONORA), _ARDIA, _OSA, _ARC, _ARC_JS],
    "claude_in_wezterm": [("binary", "wezterm"), ("binary", "claude")],
    "antigravity_open": [("binary", "open")],
    "whatsapp_send": [_OSA, ("permission", "accessibility", ""), ("permission", "automation", "System Events"),
                      ("permission", "automation", "Contacts")],
    "confirm": [_OSA, ("permission", "accessibility", ""), ("permission", "automation", "System Events")],
    "remember_name": [_OSA, ("permission", "automation", "Contacts")],
    "mac_control": [_OSA],
    "run_shortcut": [("binary", "shortcuts")],
    "reminder": [_OSA, ("permission", "automation", "Reminders")],
    "find_file": [("binary", "mdfind")],
}


def _may_launch(tool: str, args: dict) -> set[str] | None:
    """Lowercase app names the step may start. None means any app."""
    spec = MAY_LAUNCH.get(tool, ())
    if spec == "*":
        return None
    names = spec(args) if callable(spec) else spec
    return {n.lower() for n in names}


def _running() -> set[str] | None:
    try:
        return RUNNING_APPS()
    except Exception:  # an unreadable app list never breaks a command
        return None


def _type_name(typ) -> str:
    return " or ".join(t.__name__ for t in (typ if isinstance(typ, tuple) else (typ,)))


def _check_args(tool: str, args) -> None:
    if not isinstance(args, dict):
        raise ArgError(f"{tool}: args must be an object")
    schema = REGISTRY[tool][0]
    for k in args:
        if k not in schema:
            raise ArgError(f"{tool}: unexpected arg {k!r}")
    for k, (typ, required) in schema.items():
        if k not in args:
            if required:
                raise ArgError(f"{tool}: missing arg {k!r}")
            continue
        v = args[k]
        if not isinstance(v, typ) or isinstance(v, bool):
            raise ArgError(f"{tool}: arg {k!r} must be {_type_name(typ)}")
        allowed = None if (tool, k) in _FREE_TEXT else (_TOOL_ENUM.get((tool, k)) or _ENUM.get(k))
        if allowed and v not in allowed:
            raise ArgError(f"{tool}: arg {k!r} must be one of {', '.join(allowed)}")
        if isinstance(v, str):
            hands_tools.check_text(tool, k, v)
    if tool == "transport":
        hands_tools.check_transport_args(args)


def parse_reply(raw: str) -> dict:
    """Validate a model reply. Returns {"steps": [...], "say": str, "ask": str}."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise HandsError("reply is not valid JSON") from None
    if not isinstance(data, dict):
        raise HandsError("reply must be a JSON object")
    steps = data.get("steps", [])
    if not isinstance(steps, list):
        raise HandsError("steps must be a list")
    if len(steps) > MAX_STEPS:
        raise HandsError(f"at most {MAX_STEPS} steps allowed, got {len(steps)}")
    for s in steps:
        if not isinstance(s, dict) or not isinstance(s.get("tool"), str):
            raise HandsError("each step needs a tool name")
        if s["tool"] not in REGISTRY:
            raise ArgError(f"unknown tool {s['tool']!r}", s)
        try:
            _check_args(s["tool"], s.get("args", {}))
        except ArgError as exc:
            exc.step = s
            raise
    ask, say = data.get("ask") or "", data.get("say") or ""
    unsure = _check_unsure(data.get("unsure"))
    if unsure:  # a name the model could not place: one question, no steps
        steps, ask = [], f"Did you mean {unsure['guess']}?"
    heard = data.get("actions_heard")
    if not ask and (not isinstance(heard, int) or isinstance(heard, bool) or heard < 0):
        raise HandsError("actions_heard must be a whole number, 0 or more")
    covers = [s.get("covers") for s in steps]
    filler = data.get("filler")
    ok = steps and all(isinstance(c, str) for c in covers) and isinstance(filler, list) and all(isinstance(w, str) for w in filler)
    return {"steps": [{"tool": s["tool"], "args": s.get("args", {})} for s in steps],
            "say": str(say), "ask": str(ask), "actions_heard": heard, "unsure": unsure,
            "covers": covers if ok else None, "filler": filler if ok else None}  # None: old-style reply, no check


def _check_unsure(raw) -> dict | None:
    """Validate the optional {"heard", "guess"} the model gives when it is not sure of a name."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise HandsError("unsure must be an object")
    out = {}
    for k in ("heard", "guess"):
        v = raw.get(k)
        if not isinstance(v, str) or not v.strip():
            raise HandsError(f"unsure.{k} must be a non-empty string")
        hands_tools.check_text("unsure", k, v)
        out[k] = v.strip()
    return out


# ---- banner ----
# Tier 2 (spec 2026-11-19-kai-phone-app): these need a signed tap on the phone. A phone command answers
# the pending question like Mac voice does. whatsapp_send is NOT held: from the phone it only prepares the
# message and returns a card; the send itself needs a signed `confirm` message with tap=true (see _run_tap).
# confirm with answer yes stays held: a spoken or typed yes from the phone is never enough.
PHONE_HELD_TOOLS = ("confirm", "claude_in_wezterm", "build_start", "build_approve", "build_merge", "apk_build")
CARD_PREFIX = "PHONE_CONFIRM: "  # printed just before PHONE_SAY: the card for the phone's Send and Cancel buttons


def from_phone() -> bool:
    return os.environ.get("HANDS_SOURCE") == "phone"


QUIET_LINE = "PHONE_QUIET: 1"
PRIVATE_LINE = "PHONE_PRIVATE: 1"  # this run touched a WhatsApp name or text: the phone log must hide the reply
PRIVATE_TOOLS = ("whatsapp_send", "confirm", "remember_name")
_PRIVATE = False  # set once a private tool ran in this process; hands runs one command per process


SPOKEN_PREFIX = "PHONE_SPOKEN: "


def phone_spoken(spoken: str) -> None:
    if from_phone():
        if _PRIVATE:  # first control line of the reply, so it sits above the card and PHONE_SAY
            print(PRIVATE_LINE, flush=True)
        print(SPOKEN_PREFIX + spoken, flush=True)


def phone_say(say: str, spoken: str | bool | None = None, quiet: bool = False) -> None:
    """Phone only. Prints the lines run_command parses: PHONE_SPOKEN (what the phone says aloud, empty =
    tone only), PHONE_QUIET when quiet, then PHONE_SAY as the last line (the screen text).
    spoken=None means `say` is already words: it is spoken when it has 12 words or fewer.
    spoken=False means the PHONE_SPOKEN line was printed already (the card path prints it before the card)."""
    if from_phone():
        if spoken is None:
            spoken = hands_spoken.for_words(say)
        if spoken is not False:
            phone_spoken(spoken)
        if quiet:
            print(QUIET_LINE, flush=True)
        print("PHONE_SAY: " + " ".join(str(say).split())[:300], flush=True)


def phone_card() -> bool:
    """Phone only: print the card for the saved WhatsApp message (exact recipient and text, one id)."""
    payload = peek_payload()
    if not from_phone() or not payload or not payload.get("id") \
            or not all(isinstance(payload.get(k), str) and payload[k] for k in ("name", "text")):
        return False
    print(CARD_PREFIX + json.dumps({"kind": "whatsapp", "to": payload["name"], "text": payload["text"],
                                    "id": payload["id"]}, ensure_ascii=False), flush=True)
    return True


def _phone_held(steps: list[dict]) -> list[str]:
    """Phone steps that need a tap. confirm with anything but yes only drops a message, so it may run."""
    out = []
    for s in steps:
        if s["tool"] not in PHONE_HELD_TOOLS:
            continue
        if s["tool"] == "confirm" and str((s.get("args") or {}).get("answer", "")).strip().lower() != "yes":
            continue
        out.append(s["tool"])
    return out


QUIET_TOOLS = {"transport", "open_app", "close_app", "arc_open", "open_url", "web_search"}
QUIET_MAC_ACTIONS = {"volume", "mute", "unmute", "brightness", "dark_mode"}


def is_quiet(ran: list[tuple], partial: bool = False, extra: str = "", asked: bool = False) -> bool:
    """True when every step is a simple action he can hear or see and all finished cleanly.
    Decided from tool names, args and tool results, never from his words."""
    steps = [r for r in ran if r[0] != "none"]
    if not steps or partial or extra or asked:
        return False
    for tool, args, out in steps:
        if tool == "mac_control":
            if (args or {}).get("action") not in QUIET_MAC_ACTIONS:
                return False
        elif tool not in QUIET_TOOLS:
            return False
        if step_status(tool, str(out)) != "done":
            return False
    return True


NO_CHECK_OK = ("none", "whatsapp_send", "confirm")  # no verifier here: whatsapp reads its own database


def _hide_wa(tool: str, out: str) -> str:
    return tool if tool in ("whatsapp_send", "confirm") else f"{tool} {out}"


def step_status(tool: str, result: str) -> str:
    """From the tool's own result text, never the model's: partial, unverified or done."""
    low = (result or "").lower()
    if any(m in low for m in ("press return yourself", "not confirmed", "did not send", "state unknown",
                              "still playing", "still paused")):
        return "partial"
    if tool not in VERIFY and tool not in NO_CHECK_OK:
        return "unverified"
    return "done"


def short_say(steps: list[dict]) -> str:
    """A short spoken form built in code from the steps, e.g. "volume 30, done". Never message text."""
    bits = []
    for s in steps:
        if s["tool"] == "none":
            continue
        if s["tool"] in ("whatsapp_send", "confirm"):
            bits.append("whatsapp")
            continue
        words = [s["tool"].replace("_", " ")]
        for v in (s.get("args") or {}).values():
            if isinstance(v, (int, float)) or (isinstance(v, str) and len(v) <= 24):
                words.append(str(v))
        bits.append(" ".join(words))
    return (", ".join(bits) + ", done") if bits else "Done."


def banner(text: str, title: str = "Kai", actions: list[str] | None = None, timeout: int = 5,
           sound: bool = False, on_start=None) -> str | None:
    """Post a notification. With actions, wait and return the clicked title, "@CLOSED" if dismissed, else None."""
    if from_phone():  # the reply goes back to the phone; no Mac banner while he is away
        return None
    stub = os.environ.get("KAI_STUB_BIN", "")  # tests: a stub terminal-notifier
    exe = shutil.which("terminal-notifier", path=stub) if stub else shutil.which("terminal-notifier")
    if not exe:  # a stub dir without a notifier never falls back to the real one
        return None
    argv = [exe, "-title", title, "-message", text]
    if sound:
        argv += ["-sound", "default"]
    if actions:
        try:  # an older question that nobody answered must not stay on screen next to the new one
            subprocess.run([exe, "-remove", "kai-confirm"], timeout=3, check=False, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
        argv += ["-action", ",".join(actions), "-timeout", str(timeout), "-group", "kai-confirm"]
    if actions:
        return _wait_for_click(argv, timeout, actions, on_start)
    try:
        subprocess.run(argv, timeout=5, check=False, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _wait_for_click(argv: list[str], timeout: int, actions: list[str], on_start) -> str | None:
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return None
    if on_start:
        on_start(proc.pid)
    try:
        out, _ = proc.communicate(timeout=timeout + 5)
    except subprocess.TimeoutExpired:
        proc.kill()
        return None
    finally:
        if proc.poll() is None:
            proc.kill()
    clicked = (out or "").strip()
    return clicked if clicked in actions or clicked == "@CLOSED" else None


# ---- model ----
def _real_model(tier: str, system: str, user: str) -> str:
    from .config import load_env
    from .providers.chain import ProviderChain
    from .providers.config import provider_chain_config

    load_env()
    os.environ.setdefault("CLAUDE_CLI_TIMEOUT_S", "20")  # a voice command must not wait a minute
    system, user = split_data(system, user)
    return ProviderChain(provider_chain_config()).complete(tier, system, [ChatMessage("user", user)])


def prewarm() -> bool:
    """Ask the warm broker to have one claude process ready for the next command (the mic just opened).
    Same model and system prompt as a real command, so the key matches. Never raises."""
    try:
        if os.environ.get("CLAUDE_CLI_WARM", "1") == "0" or _stub_reply("cheap") is not None:
            return False
        from .config import load_env
        from .providers.claude_warm import shared
        from .providers.config import provider_chain_config

        load_env()
        chain = provider_chain_config()
        if not chain or chain[0].name != "claude_cli":
            return False
        system, _ = split_data(build_system(build_context()), "")
        return shared().warm(chain[0].model_cheap, system)
    except Exception:
        return False


_prewarm_thread: threading.Thread | None = None


def prewarm_async() -> bool:
    """prewarm() in a background thread. At most one runs. Returns True when it started a new one."""
    global _prewarm_thread
    if _prewarm_thread is not None and _prewarm_thread.is_alive():
        return False
    _prewarm_thread = threading.Thread(target=prewarm, name="hands-prewarm", daemon=True)
    _prewarm_thread.start()
    return True


def split_data(system: str, user: str) -> tuple[str, str]:
    """Move the live Data block from the system prompt to the front of the user message.
    The system prompt then stays fixed, so the warm claude process can live across commands."""
    head, sep, data = system.rpartition("\nData: ")
    if not sep:
        return system, user
    return head, f"Data: {data}\n\n{user}"


def _stub_reply(tier: str) -> str | None:
    raw = os.environ.get("HANDS_STUB_REPLY")
    if not raw:
        return None
    if not raw.lstrip().startswith(("{", "[", '"')):  # a file path, not JSON
        try:
            raw = Path(raw).read_text()
        except OSError:
            pass
    try:
        data = json.loads(raw)
    except ValueError:
        return raw
    if isinstance(data, dict) and "steps" not in data and tier in data:  # per-tier replies
        data = data[tier]
    return data if isinstance(data, str) else json.dumps(data)


def model_call(tier: str, system: str, user: str) -> str:
    stubbed = _stub_reply(tier)
    return stubbed if stubbed is not None else _real_model(tier, system, user)


def recent_commands(limit: int = 4, max_age_s: int = 900) -> list[dict]:
    """The last few commands that ran, so "that", "again" and "the same" have something to point at.
    WhatsApp rows keep the tool name only: no names, no text. Env HANDS_RECENT (JSON list) overrides, for the eval."""
    override = os.environ.get("HANDS_RECENT")
    if override:
        try:
            return json.loads(override)[-limit:]
        except ValueError:
            return []
    path = Path(os.environ.get("HANDS_LOG") or Path(brain_root()) / "kai" / "hands_log.jsonl").expanduser()
    try:
        with path.open("rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 65536))
            lines = fh.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []
    now, out = time.time(), []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("kind") != "result" or row.get("rc") != 0 or now - float(row.get("ts", 0)) > max_age_s:
            continue
        did = []
        for s in row.get("steps") or []:
            tool = s.get("tool", "")
            args = "" if tool.startswith("whatsapp") else json.dumps(s.get("args", {}), ensure_ascii=False)[:80]
            did.append(f"{tool} {args}".strip())
        text = row.get("text", "")
        texted = any(d.startswith("whatsapp") for d in did)  # never let a message text reach the prompt
        if did and not text.startswith("[whatsapp"):
            out.append({"said": "[message]" if texted else text[:80], "did": did})
    return out[-limit:]


def build_context() -> dict:
    """Data for the prompt. These lists are also the allowlists the tools check."""
    spaces, top = hands_tools.arc_context()
    from datetime import datetime
    return {"now": datetime.now().strftime("%Y-%m-%d %A %H:%M"), "apps": hands_tools._apps(), "arc_spaces": spaces, "top_apps": top,
            "aliases": sorted(load_aliases()), "projects": sorted(hands_tools.project_folders()),
            **hands_prefs.context(), "recent": recent_commands(), "now_playing": now_playing.for_prompt(),
            "last_target": last_target.for_prompt()}


RULES = (
    "actions_heard is how many separate actions the user asked for; give one step per action. "
    'Example 1: "pause" is 1 action: actions_heard 1, one step. '
    'Example 2: "open sonora, play my english playlist, then play closer" is 3 actions: '
    "actions_heard 3, three steps. Filler or nonsense is 0 actions: actions_heard 0, step none. "
    "Each step also has covers: the exact words of the user's sentence that this step does. "
    "Top level filler lists the words you judged filler, politeness or a self-correction you dropped. "
    "Every word of the sentence must be in some covers or in filler. "
    "heard_alternatives, when present in Data, are other hearings of the same audio from speech to text: "
    "the text is only the top guess and is often wrong. Check them before you restore a name or ask: when an alternative is a clear command and the text is not, act on that alternative. "
    "Rules: the text comes from speech to text, so fix small slips. Speech to text often mangles names of "
    "people, channels, brands and sites into ordinary words (\"Linus tech tipps\", \"mark ass brownlee\"): "
    "restore the real name you know before you pick a tool, and use the real name in args. "
    "When you are sure of the real name, use it and ask nothing. When a name you need is not in Data and "
    "you are not sure what it really is, give no steps and reply "
    '{"steps":[],"say":"","unsure":{"heard":"<the words you heard>","guess":"<your best real name>"}}: '
    "code then asks the user to confirm your guess. Never fall back to a web search for a name you could not place. "
    "A request that was reworded after a failure is a new request: read it by itself. "
    "A Pending block is a question one tool asked. When his words answer it, continue that waiting_tool with the answer filled in: call that tool, never only remember_name. Code already holds the rest of the request: never ask for it again. "
    "When his words are a new, unrelated request instead (play music, open an app), do that request and ignore the Pending block. "
    "When options exist and the answer sounds like one of them (speech to text mangles names), use that option exactly. If it sounds like none, ask once more naming the options. "
    "Pick app names, browser Spaces (Ardia profiles), top apps, playlist aliases and projects from Data only. "
    "open_app opens an app. close_app quits an app. If asked to quit or close Finder, System Settings, "
    "the Dock or the login window, reply with the single step none. "
    "A named website or web service (mail, calendar, a streaming site) means the site in the browser (Ardia): use arc_open, "
    "not open_app, unless the user says app. "
    "arc_open opens a site in a browser Space (an Ardia profile): item is a Top App name like Gmail or Google Calendar; "
    "space is a Space name from Data, or an empty string when the user names none (then code uses the "
    "site's default Space from defaults in Data). Work means space EEN. "
    "Set arc_open profile only when the user names a profile listed for that site in defaults "
    "(the site name plus a profile name); otherwise leave profile out and code opens the site's default profile. "
    "A site listed in defaults that is not a Top App: use open_url with its address (profile works there too); "
    "code opens it logged in, in its default Space. "
    "web_search searches the web; set normal true only if the user says normal search. "
    "open_url opens a web address you know in the browser (Ardia). When the user asks to open, go to or show a known "
    "site, page or channel that is not a Top App in Data, use open_url with the full address, not "
    "web_search: for example Veritasium on YouTube is https://www.youtube.com/@veritasium. "
    "web_search and open_url open an incognito window by default (it has the ad blocker); set normal "
    "true only when the user says normal, not incognito, or logged in. If you are not sure of the exact "
    "address but you know the name, search inside the site (for YouTube https://www.youtube.com/results?search_query=...) "
    "with the corrected name. If you do not recognise the name as a real person, channel, brand, show or site, "
    "do not search for the words you heard: reply with unsure. Use web_search only when the user asks to search the web. "
    "play plays music in Sonora: type playlist when the user says playlist (query is the playlist name), "
    "else song, album or artist. transport controls music: pause stops it, resume starts it again, next and prev change song (value = how many songs to move, 1 to 10, so \"skip 2\" is next with value 2 and \"back 2 songs\" is prev with value 2; plain prev goes to the previous song, never a restart), restart replays the current song, volume sets Sonora's level: value 0 to 100, or for louder or quieter value up or down plus the steps field, 1 to 10, each step 10 points (value \"up\" with steps 2 is two notches; no steps means 1; a volume call with no value is an error) "
    "(spoken numbers become digits), but transport volume is only Sonora's own volume: use it only when the "
    "user says Sonora, Spotify or music volume. Bare \"volume 100\" or \"set volume to 35\" means the Mac: "
    "mac_control volume with value \"100\".claude_in_wezterm starts Claude Code in a project folder "
    "(prompt is what to tell it). antigravity_open opens a project in Antigravity. Antigravity means the app Antigravity IDE (the editor); use the plain Antigravity app only if the user says agent or manager. "
    "whatsapp_send prepares a message to a named person and never sends it. Its text is only the words meant "
    "for that person. Speech spells dictated punctuation: turn the words comma, full stop, question mark into "
    "the marks, and fix small mishearings. When the user also gives Kai an instruction or feedback in the same "
    "breath (about Kai, the microphone, transcription, how she should behave, often after \"also\" or \"Kai\"), "
    "that part is not part of the message: send the message part with whatsapp_send and save the rest with "
    "note_to_kai (two steps, actions_heard 2). If you cannot tell where the message ends, ask which words to send. "
    "note_to_kai saves a note, feedback or a wish for Kai herself; text is the user's words. "
    "end_call: only during a Kai phone call; use it when the user means they are finished and want the call to stop, in any words. "
    "remember_name teaches a nickname for a contact: \"remember that bro is Rahul Sharma\", \"Bunty is Amit Gupta\" "
    "(when it answers a \"Who is X?\" question, call whatsapp_send with the contact name instead). "
    "whatsapp_send contact is the name or nickname exactly as the user said it, even if it is not in Data: "
    "the tool finds the person and asks who it is when nobody matches, so never ask who a person is yourself. "
    "If the words to send are themselves about Kai or her behaviour, ask: message to the person, or a note to Kai? "
    "Speech often hears dictated commas as Kamma, coma or comma-like names: in a message these are commas; "
    "full stop and period are the mark. "
    "A request for a louder or quieter sound is mac_control volume with value up or down, never 0 or 100, and the steps field if more than one (value \"up\", steps 2; each step is 10 points; 1 to 10) (an absolute number only if the user "
    "says one). "
    "For small undoable actions guess and say the guess; ask only for outward or hard to undo ones. "
    "A claude_in_wezterm prompt that pushes, deploys, deletes, sends or pays is held by code until the user says yes. "
    "confirm with answer yes or no answers the open question: yes when the user approves it, no when he declines it, never none. "
    "plate shows today's tasks and events. add_task adds one task: category personal, work or freelance, "
    "due is an ISO date (YYYY-MM-DD) or left out. next_event shows the next events within days (1 to 7); it lists 3 and says how many more. "
    "add_event books a calendar event: start is an ISO date-time in the future, minutes is the length. "
    "mac_control actions: volume (value 0 to 100, or up or down with a steps field 1 to 10, each step 10 points), mute, unmute, dark_mode (value on, off, toggle), "
    "brightness (value up or down, steps field 1 to 8), sleep_display, wifi (on, off), screenshot. "
    "run_shortcut runs a named macOS Shortcut only. "
    "routine runs Kai's own routines, such as the office morning routine: use it for any request about a routine, "
    "morning routine or \"run my routine\", never run_shortcut. It is NOT a macOS Shortcut. "
    "action status lists the routine and its state, dry shows what would run and runs nothing, run really runs it (the user must say yes first). "
    "timer starts a countdown: minutes 1 to 600 and/or seconds 1 to 36000, added together (for \"30 seconds\" use seconds 30, never minutes). "
    "reminder: for an exact time, when is an ISO date-time in the future (use now from Data). "
    "For a fuzzy deadline (\"by the summer\", \"before the trip\") leave when out and give deadline, the last day he can act, as an ISO date; "
    "effort S, M or L for the job size (S under an hour, M a few hours, L days); first_step, one short plain line, only if he named one. "
    "Code works out the nudge dates and writes the reply. "
    "find_file finds and opens a file; days limits it to recent files. "
    "project_status answers a question about one project (how it is, what is next, is it stale): project is a name from Data projects; code reads its files and writes the reply. "
    "build_propose proposes a code change on a new branch of a personal project, only a plan he must approve later, nothing runs: "
    "change is what to build in his words, or left out when he means the next step on the project's list. "
    "build_status says how the current or last build is going; project is optional. "
    "build_start starts the plan that build_propose saved for a project, only when he says yes to that plan (for example \"yes, start it\"). With a plan waiting, that yes is build_start, not confirm: confirm is only for WhatsApp messages. "
    "build_approve answers a build's request to run one command (shown in build_status as needing approval): answer is yes or no, only when he says so about that command; project is optional. "
    "build_stop stops a running or waiting build; project is optional. "
    "build_ready marks a finished build ready for his review; project is optional. "
    "build_merge issues a Merge card on the phone for a finished build; it never merges by itself; project is optional. "
    "build_answer gives a build the answer to the question it asked (build_status shows it needs an answer): answer is his words, any text, not only yes or no; project is optional. "
    "apk_build asks for a Gradle build on the Mac, with a card on the phone: project is a name from Data projects, task is test or apk. "
    "project_create makes a brand new personal project from an idea: name is a short plain name, idea is his idea in one or two sentences in his words; "
    "code makes the folder, git repo and notes, nothing is built yet. Use it only when he asks for a new project, never for an existing one. "
    "For a chain, give the steps in order. Use tool none for nonsense, filler or anything unsafe. "
    "Filler or a half sentence with no request (uh, hmm, okay) is the single step none with actions_heard 0, never a question. "
    "A short phrase of one or two words that is not filler, not a name and fits no tool is probably a command that "
    "speech to text misheard. Pick the closest tool by sound (often a media control: pause, resume, next, prev) "
    "and say the guess in say. When no tool is close, or the phrase could be a real request you cannot map, keep "
    "the ask path (ask, or none) instead of guessing. "
    "A bare play, resume or continue with nothing named means transport resume: never ask what to play. "
    "recent in Data lists the last commands that ran. Use recent only when the user points back at an earlier command "
    "instead of naming a thing: then repeat or adapt the last command. If recent is empty or does "
    "not settle it, ask. Never copy an argument from recent into a request that names its own thing. "
    "now_playing in Data says what plays at this moment: sonora, browser (a video page) and other_audio. "
    "It is the word unknown when it was not read in the last 10 seconds: then guess from the words alone. "
    "last_target in Data is what the last command acted on (tool, args, result; a list when it had several steps). A follow-up that "
    "points back (it repeats or adjusts the last action, for example 'longer' after a 5 minute timer, or 'same "
    "again') acts on last_target: same tool, adapted. A follow-up that asks for a different choice, with several "
    "likely answers, is a question. If last_target is unknown, ask. Never use it when the user names a thing. "
    "Skipping or moving past what plays now (song or video), even said vaguely with no name, is "
    "transport next, never none (earlier one: prev). A short command that stops or silences the sound, with "
    "nothing else in it, is transport pause. "
    "whatsapp_send text has two modes. Dictation (\"send X good night\", \"message X saying ...\"): use the user's exact words. "
    "Reported speech (\"tell X that ...\", \"ask X how or if ...\", \"let X know ...\"): Kai speaks, so the text starts with \"() \" "
    "and is the message X should receive, addressed to X as you. Change only person, tense, grammar and voice. "
    "Never add greetings, emojis, names or content the user did not say. A reported message never names Kai. "
    "You in the instruction means Kai, so it becomes I: \"tell X you saw her note\" gives \"() I saw your note.\" "
    "I, me and my in the instruction mean the user, so they become he, him and his: \"tell X I missed the bus\" gives \"() He missed the bus.\" "
    "\"ask X when she lands\" gives \"() When do you land?\". \"ask X to send me the file\" gives \"() Can you send him the file?\". "
    "Dictated text never gets the () mark. "
    "If the user names only a thing or topic "
    "(the doc, the photo) and not the words to send, ask what to say. "
    "Ask a question only when two answers are both likely. "
)


def build_system(ctx: dict) -> str:
    tools = {n: {k: (_type_name(t), req) for k, (t, req) in sch.items()} for n, (sch, _) in REGISTRY.items()}
    return (
        "You are Kai's hands. Turn the user's spoken text into steps. Reply with JSON only: "
        '{"steps":[{"tool":"<name>","args":{},"covers":"<his words>"}],"say":"<short note>","actions_heard":<int>,"filler":["<word>"]}. '
        f"Use at most {MAX_STEPS} steps. Use tool none if you cannot act. "
        'To ask one short question first, reply {"steps":[],"say":"","ask":"<question>"}. '
        f"{RULES}\n"
        f"Allowed values: {json.dumps(_ENUM)}.\nTools (arg: [type, required]): {json.dumps(tools)}\n"
        f"Data: {json.dumps(ctx)}"
    )


def _escalation_reason(reply: dict) -> str | None:
    """Why the fast tier's answer is not good enough. None means keep it."""
    steps = [x for x in reply["steps"] if x["tool"] != "none"]
    if reply["ask"]:
        return None
    if reply["steps"] and not steps and reply["actions_heard"] == 0:
        return None  # filler or noise: the cheap answer "nothing to do" is right, no second call
    if not reply["steps"] or len(steps) < len(reply["steps"]):
        return "none"
    if len(reply["steps"]) > FAST_MAX_STEPS:
        return "too_many_steps"
    if reply["actions_heard"] != len(steps):
        return "count_mismatch"
    return None


_DRY = False  # set while dry_run works: test runs must not become "what he said" in the learning log


def _log(entry: dict) -> None:
    """One JSON line per command. Never raises. Holds text and counts, no keys."""
    import time as _time

    if _DRY and not os.environ.get("HANDS_LOG_DRY"):
        return

    path = Path(os.environ.get("HANDS_LOG") or Path(brain_root()) / "kai" / "hands_log.jsonl").expanduser()
    try:
        private_io.append_private(path, json.dumps({"ts": round(_time.time(), 1), **entry}) + "\n")
    except OSError:
        pass


_WA_REDACTED = "[whatsapp redacted]"


def _private(entry: dict, steps: list[dict], force: bool = False) -> dict:
    """Log row for a WhatsApp command: no spoken text. Name and text length only.
    force: a WhatsApp tool was tried but the reply failed parsing, so there are no steps to read."""
    wa = [x for x in steps if x["tool"] in _NO_ARG_LOG]
    n = {"alts_n": len(_ALTS)} if _ALTS else {}  # a count only, never the alternative text
    if force:
        return {**{k: v for k, v in entry.items() if k != "gap_words"}, "text": _WA_REDACTED, **n}
    if not wa:
        return entry
    entry = {**{k: v for k, v in entry.items() if k != "gap_words"}, "text": _WA_REDACTED, **n}
    sends = [x for x in wa if x["tool"] == "whatsapp_send" and {"contact", "text"} <= set(x.get("args") or {})]
    if sends:
        entry["name"], entry["text_len"] = hands_trace.name_id(sends[0]["args"]["contact"]), len(sends[0]["args"]["text"])
    return entry


_NO_ARG_LOG = ("whatsapp_send", "confirm", "remember_name")  # error text can hold a name or a message


def _arg_error_log(tool: str, err: str) -> str:
    """Error text for the log row. Never message content: WhatsApp tools log the tool name only."""
    return f"{tool}: [hidden]" if tool in _NO_ARG_LOG else err[:160]


def _clean_error(err: str) -> str:
    return " ".join(str(err).split()).strip()


def question_from_error(err: str) -> str:
    """One short question for him, built from the error text. A tool's own question is kept."""
    err = _clean_error(err)
    if err.endswith("?"):
        return err[:200]
    if ": " in err and err.split(": ", 1)[0].replace("_", "").isalnum():  # drop a "tool_name: " prefix
        err = err.split(": ", 1)[1]
    err = err.rstrip(".")[:140]
    if not err:
        return "I did not get that. Can you say it again?"
    return f"I could not use that: {err[0].lower() + err[1:]}. What did you mean?"


def _retry_user(user: str, step: dict | None, err: str, later: list[dict] | None = None) -> str:
    """The retry message: his sentence, the failed step, the exact error."""
    shown = json.dumps(step, default=str) if step is not None else "(not known)"
    tail = (f" Steps after it that did not run yet: {json.dumps(later, default=str)}." if later else "")
    return (f"{user}\n\n[A step had a bad argument. Failed step: {shown}. Error: {_clean_error(err)}.{tail} "
            "Fix the argument and reply with only this step and the steps after it, in the same JSON format. "
            "If you cannot know the right value, reply with an ask: one short question.]")


def _words(text: str) -> list[str]:
    return [w for w in (t.strip(string.punctuation) for t in str(text).lower().split()) if len(w) > 1]


def coverage_gap(text: str, reply: dict) -> list[str]:
    """Words of his sentence that no step covers and the model did not call filler. [] when the reply has no
    covers (old style), no real step, or no gap. The model fills the fields; code only compares them."""
    if not reply.get("covers") or reply.get("filler") is None or all(x["tool"] == "none" for x in reply["steps"]):
        return []
    seen = {w for c in [*reply["covers"], *reply["filler"]] for w in _words(c)}
    return list(dict.fromkeys(w for w in _words(text) if w not in seen))


_ALTS: list[str] = []  # other hearings of the current utterance (phone speech to text); set by run/dry_run


def clean_alts(alts, text: str = "") -> list[str]:
    """Strings only, trimmed, deduped in order, never the top text itself, at most 5. Bad input gives []."""
    if not isinstance(alts, (list, tuple)):
        return []
    top = str(text).strip().lower()
    out: list[str] = []
    for a in alts:
        a = a.strip()[:500] if isinstance(a, str) else ""
        if a and a.lower() != top and a.lower() not in {x.lower() for x in out}:
            out.append(a)
    return out[:5]


def pending_block(question: str, meta: dict | None) -> str:
    """The open question as structured data for the model. Never holds the saved message or any number."""
    meta = meta or {}
    block = {"question": question}
    if meta.get("waiting_tool"):
        block["waiting_tool"] = meta["waiting_tool"]
        block["saved_by_code"] = ("every other part of the request (such as a message) is already saved and code fills it. "
                                  "Never ask for it. Call waiting_tool with the answer in the arg it asked about, "
                                  "and an empty string in any other required text arg. Never write a placeholder word")
    if meta.get("options"):
        block["options"] = meta["options"]
    if meta.get("build_question"):
        block["build_question"] = ("a running build asked this question. If his words answer it, call build_answer with his words. "
                                   "If they are a different request, pick the tool for that request; the question stays open")
    return json.dumps(block)


def decide(text: str, pending: str | None, meta: dict | None = None) -> dict:
    ctx = build_context()
    if _ALTS and not pending:
        ctx["heard_alternatives"] = list(_ALTS)
    system = build_system(ctx)
    user = f"Pending: {pending_block(pending, meta)}\nUser answer: {text}" if pending else text
    if "heard_alternatives" in ctx:  # said again next to the sentence: the cheap tier otherwise trusts the text
        user += f"\n[Other hearings of the same audio, same order as heard_alternatives in Data: {json.dumps(ctx['heard_alternatives'])}]"
    fast = os.environ.get("HANDS_FAST", "cheap")
    smart = os.environ.get("HANDS_SMART", "smart")
    reason, cheap = "bad_json", None
    smart_steps: list[dict] = []
    gap_words: list[str] = []  # words of his sentence no step covers (cheap tier, then smart tier)
    retry_note: str | None = None  # the argument error text of the one retry, for the log row
    tried_wa = False  # a WhatsApp tool name appeared in a raw reply, even one that failed parsing

    def call(tier: str, usr: str) -> str:
        nonlocal tried_wa
        raw = model_call(tier, system, usr)
        if isinstance(raw, str) and any(f'"{t}"' in raw for t in _NO_ARG_LOG):
            tried_wa = True
            hands_trace.mark_private()
        return raw

    def attempt(tier: str):
        """Call a tier. On a bad argument, one retry on the same tier with the error text (once per request)."""
        nonlocal retry_note
        try:
            return parse_reply(call(tier, user))
        except ArgError as exc:
            if retry_note is not None:
                raise
            retry_note = _arg_error_log((exc.step or {}).get("tool", "?"), _clean_error(exc))
            hands_trace.note(arg_retry=retry_note)
            return parse_reply(call(tier, _retry_user(user, exc.step, str(exc))))

    def with_retry(entry: dict) -> dict:
        return {**entry, "arg_retry": retry_note} if retry_note is not None else entry

    try:
        cheap = attempt(fast)
        reason = _escalation_reason(cheap)
        if reason is None and not pending and not cheap["ask"]:
            gap = coverage_gap(text, cheap)
            if gap:  # a part of the sentence has no step: one escalation
                reason, gap_words = "coverage_gap", gap
        if reason is None:
            _log(_private(with_retry({"text": text, "escalated": False, "from_tier": fast, "to_tier": None,
                           "reason": None, "cheap_steps": len(cheap["steps"]),
                           "cheap_actions_heard": cheap["actions_heard"]}), cheap["steps"], tried_wa))
            return {**cheap, "tier": fast}
    except HandsError:
        pass
    entry = {"text": text, "escalated": True, "from_tier": fast, "to_tier": smart, "reason": reason,
             "cheap_steps": len(cheap["steps"]) if cheap else None,
             "cheap_actions_heard": cheap["actions_heard"] if cheap else None}
    smart_reply, smart_err = None, None
    try:
        smart_reply = attempt(smart)  # one escalation
        if not pending and not smart_reply["ask"]:
            still = coverage_gap(text, smart_reply)
            if still:  # still a gap: ask before anything runs, so nothing half-runs
                gap_words, smart_steps = still, smart_reply["steps"]
                q = "Did you ask for more than I heard? Say the rest." if tried_wa else \
                    f"Did you also want me to {' '.join(still)}?"
                smart_reply = {**smart_reply, "steps": [], "say": "", "unsure": None, "ask": q}
                entry = {**entry, "reason": "coverage_gap_ask"}
    except HandsError as exc:
        smart_err = exc
    finally:  # log even when the smart call fails; redact if either reply is WhatsApp
        if gap_words:
            entry = {**entry, "gap_words": gap_words, "gap_count": len(gap_words)}
        _log(_private(with_retry(entry), (cheap["steps"] if cheap else []) + (smart_reply["steps"] or smart_steps if smart_reply else []), tried_wa))
    if smart_reply is None:  # never end on "could not decide": one short question built from the error
        return {"steps": [], "say": "", "ask": question_from_error(str(smart_err) if isinstance(smart_err, ArgError) else ""),
                "actions_heard": 0,
                "unsure": None, "tier": smart, "arg_failed": True}
    return {**smart_reply, "tier": smart}


def dry_run(text: str, alts: list[str] | None = None) -> dict:
    """Build context, call the model, validate. Execute nothing, post no banner, keep pending."""
    import time as _time

    global _DRY, _ALTS
    start = _time.monotonic()
    _DRY = True
    _ALTS = clean_alts(alts, text)
    try:
        reply = decide((text or "").strip(), None)
    finally:
        _DRY = False
        _ALTS = []
    return {"text": text, "tier": reply["tier"], "elapsed_s": round(_time.monotonic() - start, 2),
            "steps": reply["steps"], "say": reply["say"], "ask": reply["ask"], "unsure": reply.get("unsure")}


def run_dry(text: str, alts: list[str] | None = None) -> int:
    text = (text or "").strip()
    if not text:
        print("No speech heard.")
        return 1
    try:
        print(json.dumps(dry_run(text, alts), indent=1))
    except HandsError:
        print(f"Kai could not decide: {text}")
        return 1
    except ProviderError:
        print(_model_failed_line())
        return 1
    return 0


# ---- one utterance runs once (step 5) ----
DEDUPE_WINDOW_S = 10  # the same utterance id inside this many seconds is refused
LOCK_WAIT_S = 30  # a different utterance waits this long for the lock
DEDUPE_CLOCK = time.time  # tests replace this


def _utterance_id(text: str, utterance_id: str | None) -> str | None:
    """The caller's real id, else None: with no id, nothing is deduped ("next" twice must run twice)."""
    return str(utterance_id) if utterance_id else None


def _take_lock():
    """Open the lock file and flock it. A dead process frees its flock, so no stale lock can block.
    Returns the open file, or None when 30 s pass without getting it."""
    import fcntl

    f = open(state_dir() / "hands.lock", "a+")
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.monotonic() >= deadline:
                f.close()
                return None
            time.sleep(0.05)


def _seen_file() -> Path:
    return state_dir() / "hands_seen.json"


def _seen_load() -> dict:
    try:
        data = json.loads(_seen_file().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _seen_store(seen: dict, uid: str) -> None:
    now = DEDUPE_CLOCK()
    seen[uid] = now
    seen = {k: v for k, v in seen.items() if isinstance(v, (int, float)) and now - v < 60}
    try:
        _seen_file().write_text(json.dumps(seen))
    except OSError:
        pass


def listen_only_on() -> bool:
    """Test mode: hear and log speech, run nothing. Read fresh on every call. LISTEN_ONLY=0 forces off, =1 on."""
    env = os.environ.get("LISTEN_ONLY")
    if env is not None and env.strip() != "":
        return env.strip().lower() not in ("0", "false", "no", "off")
    try:
        return (Path(brain_root()) / "kai" / "listen_only").exists()
    except Exception:
        return False


def _listen_only(text: str, utterance_id: str | None, alts: list[str] | None) -> int:
    """Record what was heard and answer with it. No model, tool, memory, learning log or confirmation. Never raises."""
    try:
        from datetime import datetime

        row = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "utterance_id": utterance_id,
               "heard": text, "alts": list(alts or []), "chars": len(text)}
        private_io.append_private(Path(brain_root()) / "kai" / "listen_only_log.jsonl",
                                  json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
    line = f"Heard: {text}" if text else "Heard: nothing"
    line += _listen_only_next()
    print(line)
    phone_say(line)
    return 0


def _listen_only_next() -> str:
    """Optional test script: ~/brain/kai/listen_only_script.txt, lines 'normal|phrase' or 'quiet|phrase'.
    After the Nth logged row, name phrase N+1 so he can walk and test hands free. "" when no script. Never raises."""
    try:
        kai = Path(brain_root()) / "kai"
        script = [ln.split("|", 1) for ln in (kai / "listen_only_script.txt").read_text().splitlines() if "|" in ln]
        done = sum(1 for _ in (kai / "listen_only_log.jsonl").open())
        if not script or done > len(script):
            return ""
        if done == len(script):
            return " That was the last one. Thank you."
        voice, phrase = script[done]
        return f" Next, number {done + 1} of {len(script)}, {voice} voice: {phrase}"
    except Exception:
        return ""


def run(text: str, utterance_id: str | None = None, alts: list[str] | None = None) -> int:
    global _ALTS
    text = (text or "").strip()
    if listen_only_on() and not (from_phone() and os.environ.get("HANDS_TAP")):
        return _listen_only(text, utterance_id, alts)
    _ALTS = clean_alts(alts, text)
    if os.environ.get("HANDS_SOURCE") != "phone" and now_playing.latest() is None:
        now_playing.refresh_async()  # a thread, never joined: it serves the NEXT command (phone: the mic ping reads)
    try:
        return _run_once(text, utterance_id)
    finally:
        _ALTS = []


def _run_once(text: str, utterance_id: str | None) -> int:
    uid = _utterance_id(text, utterance_id)
    lock = _take_lock()
    if lock is None:
        print("Kai is busy with another command. Try again.")
        return 1
    try:
        seen = _seen_load() if uid else {}
        last = seen.get(uid) if uid else None
        if text and isinstance(last, (int, float)) and 0 <= DEDUPE_CLOCK() - last < DEDUPE_WINDOW_S:
            hands_trace.start(text)
            hands_trace.note(outcome="duplicate", duplicate=True)
            hands_trace.finish(0)
            print("Same command just ran. Ignored.")
            return 0
        if uid:
            _seen_store(seen, uid)
        hands_trace.start(text)
        rc = 1
        try:
            rc = _run(text)
        finally:
            hands_trace.finish(rc)
        if uid:
            _seen_store(_seen_load(), uid)  # a long run counts from its end
        return rc
    finally:
        lock.close()


# ---- check the effect (step 1) ----
VERIFY: dict[str, object] = dict(hands_verify.VERIFY)  # tool name -> verify(args, result) -> None | reason
VERIFY_CAP_S = 3.0  # a verify slower than this is abandoned, never waited on
_VERIFY_THREADS: list[threading.Thread] = []


def _verify_one(tool: str, args: dict, result: str) -> None:
    box: dict = {}

    def work() -> None:
        try:
            box["out"] = VERIFY[tool](args, result)
        except BaseException as exc:  # a broken checker is logged, never a failed effect
            box["err"] = f"{type(exc).__name__}: {exc}"[:300]

    inner = threading.Thread(target=work, daemon=True)
    inner.start()
    inner.join(VERIFY_CAP_S)
    if inner.is_alive():
        _log({"kind": "verify", "tool": tool, "verify_timeout": True})
    elif "err" in box:
        _log({"kind": "verify", "tool": tool, "verify_error": box["err"]})
    elif box.get("out"):
        reason = str(box["out"])
        _log({"kind": "verify", "tool": tool, "verify_failed": reason})
        banner(f"{tool}: {reason}")  # no-op on the phone: it has no later-notice path (log only)


DETACH_VERIFY = False  # cli.py sets True: checks run in a child process that outlives the command
DETACH_CAP_S = 9.0  # a new Arc tab can take about 4 s to show its address (measured 2026-11-20)


def _detach_verify(todo: list[tuple[str, dict, str]]) -> None:
    """Fork a child that runs the checks after this command exits, so the reply (and the phone,
    which waits for exit) never waits on them. The child drops stdout so pipe readers see EOF."""
    global VERIFY_CAP_S
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        pid = os.fork()
    except OSError:
        return
    if pid:
        return
    try:
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        VERIFY_CAP_S = DETACH_CAP_S
        hands_verify.TAB_WAIT_S = DETACH_CAP_S - 3
        for tool, args, result in todo:
            _verify_one(tool, args, result)
    finally:
        os._exit(0)


def _start_verify(ran: list[tuple[str, dict, str]]) -> None:
    if DETACH_VERIFY:
        todo = [r for r in ran if r[0] != "none" and r[0] in VERIFY]
        if todo:
            _detach_verify(todo)
        return
    _VERIFY_THREADS[:] = [t for t in _VERIFY_THREADS if t.is_alive()]
    for tool, args, result in ran:
        if tool != "none" and tool in VERIFY:
            t = threading.Thread(target=_verify_one, args=(tool, args, result), daemon=True)
            _VERIFY_THREADS.append(t)
            t.start()


def join_verify(timeout: float = 5.0) -> None:
    """Test hook: wait for the verify threads run() started. run() itself never waits."""
    end = time.monotonic() + timeout
    for t in list(_VERIFY_THREADS):
        t.join(max(0.0, end - time.monotonic()))


def _build_waits_for_answer(target: dict) -> bool:
    """True only while that job still has an open question. A dismissed or deleted one frees his next words."""
    from . import builds
    job = next((j for j in builds.list_jobs(brain_root(), str(target.get("project", "")))
                if j.id == str(target.get("job_id", ""))), None)
    return job is not None and job.status == builds.NEEDS_ANSWER


NOT_UNDERSTOOD = "I can't do that, or I did not understand."


def _saved_rest(payload) -> list[dict]:
    """The steps saved with a question (see _keep_rest): only well-formed ones for a known tool."""
    rest = payload.get("rest") if isinstance(payload, dict) else None
    return [{"tool": s["tool"], "args": s["args"]} for s in rest or []
            if isinstance(s, dict) and s.get("tool") in REGISTRY and s["tool"] != "none"
            and isinstance(s.get("args"), dict)]


def _keep_rest(steps: list[dict]) -> str:
    """A step asked him a question: save the steps after it with the question, so his answer runs them.
    They live and die with the question (same 120 s). Returns a note for the reply line, tool names only."""
    steps = [s for s in steps if s["tool"] != "none"]
    if not steps:
        return ""
    names = ", ".join(s["tool"] for s in steps)
    if attach_to_pending("rest", steps):
        hands_trace.note(steps_kept=len(steps))
        return f" (After your answer I will also run: {names}.)"
    hands_trace.note(steps_lost=len(steps))
    return f" (I could not keep these later steps: {names}. Say them again.)"


def _run(text: str) -> int:
    import time as _time

    global _PRIVATE
    _PRIVATE = False
    if not text:
        hands_trace.note(outcome="no_speech")
        return _fail("No speech heard.")
    try:
        if from_phone() and os.environ.get("HANDS_TAP"):
            _PRIVATE = True
            return _run_tap(os.environ["HANDS_TAP"])
        saved_payload = peek_payload()  # take_pending_full keeps it; restore needs it
        saved_meta = peek_pending_meta()
        taken = take_pending_full()
        unsure_yes = bool(taken and isinstance(peek_payload(), dict) and "unsure" in peek_payload())
        hands_trace.note(answered_pending=bool(taken), **({"source": "phone"} if from_phone() else {}))
        build_target = None  # the build question this run may answer (G4): the model decides, never code
        if taken and isinstance(saved_payload, dict) and isinstance(saved_payload.get("build_answer"), dict):
            if _build_waits_for_answer(saved_payload["build_answer"]):
                build_target = saved_payload["build_answer"]
            else:
                taken, unsure_yes = None, False  # the build is gone or no longer asking: this is a new command
        decide_meta = {**saved_meta, "build_question": True} if build_target else saved_meta
        try:
            t_model = _time.monotonic()
            reply = (decide(text, taken[0], decide_meta) if taken and decide_meta
                     else decide(text, taken[0] if taken else None))
            hands_trace.note(tier=reply.get("tier"), model_ms=int((_time.monotonic() - t_model) * 1000),
                             actions_heard=reply.get("actions_heard"))
        except (HandsError, ProviderError):
            if taken:  # the model call failed: keep the question, with its payload, for a retry
                set_pending(taken[0], now=taken[1], payload=saved_payload, **saved_meta)
            raise
        if reply.get("arg_failed") and taken:  # a garbled or bad-arg reply never replaces his pending question
            return _ask_again(taken, saved_payload, saved_meta)
        held = _phone_held(reply["steps"]) if from_phone() else []
        if held:  # checked in code before any step runs; names only, never message text
            hands_trace.note(outcome="phone_held")
            if taken:  # the question and its payload stay: the tap on the card still answers it
                set_pending(taken[0], now=taken[1], payload=saved_payload, **saved_meta)
            if "confirm" in held and saved_payload and saved_payload.get("id") and phone_card():
                print("Tap Send on the card. Nothing sent.")
                phone_say("Tap Send on the card.")
            else:
                print(f"Needs a tap on the phone: {', '.join(sorted(set(held)))}. Nothing done.")
                phone_say("That needs a tap on the phone. Nothing done.")
            return 0
        if build_target:  # another tool may run: the question stays armed with its old deadline
            set_pending(taken[0], now=taken[1], payload=saved_payload, **saved_meta)
        partial = False
        extra = ""  # code-built note naming an app a step opened without being asked
        rest = _saved_rest(saved_payload) if taken else []  # steps that waited behind the question he just answered
        dropped_rest: list[str] = []
        if rest and not reply["ask"]:
            if all(x["tool"] == "none" for x in reply["steps"]):  # his answer was not an answer: say what is not run
                dropped_rest = [x["tool"] for x in rest]
            else:
                reply = {**reply, "steps": list(reply["steps"]) + rest}
        if reply["ask"]:
            if reply.get("unsure"):  # a yes re-runs this request with the guess (see run_guess); Mac only
                if not from_phone():
                    set_pending(reply["ask"], payload={"unsure": {**reply["unsure"], "text": text},
                                                       **({"rest": rest} if rest else {})})
            else:
                # a model question never drops the saved payload, waiting tool or options
                set_pending(reply["ask"], payload=saved_payload, **saved_meta)
            line = reply["ask"]
            hands_trace.note(outcome="ask")
        else:
            done = []
            ran = []
            before = _running()
            unexpected: list[str] = []
            queue, pos, retried = list(reply["steps"]), 0, False
            while pos < len(queue):
                s = queue[pos]
                pos += 1
                t_step = _time.monotonic()
                try:
                    out = REGISTRY[s["tool"]][1](s["args"])
                except Exception as exc:  # a handler broke: name it
                    why = str(exc).splitlines()[0] if str(exc) else repr(exc)
                    if why.endswith("?"):  # a tool asking, not failing
                        hands_trace.step(s["tool"], s["args"], None, True,
                                         int((_time.monotonic() - t_step) * 1000))
                        hands_trace.note(outcome="ask")
                        kept = _keep_rest(queue[pos:])  # the later steps wait with the question
                        if not from_phone() and peek_sendable_question() == why:  # a held request: one tap answers it
                            print("Held for your tap." if s["tool"] == "claude_in_wezterm" else "Asked.")
                            return _ask_with_buttons(why, "Start" if s["tool"] == "claude_in_wezterm" else "Send")
                        print(why + kept)
                        banner(why)
                        return 0
                    if isinstance(exc, ArgError):  # bad argument: one retry, then one question; ran steps never rerun
                        hands_trace.step(s["tool"], s["args"], None, False,
                                         int((_time.monotonic() - t_step) * 1000), why, status="failed")
                        ran_before = [(_hide_wa(t, o)) for t, _, o in ran if t != "none"]
                        fixed = None
                        if not retried:
                            retried = True
                            hands_trace.note(arg_retry=_arg_error_log(s["tool"], why))
                            fixed = _retry_step(text, taken[0] if taken else None, saved_meta, reply.get("tier"), s, why, queue[pos:])
                        if fixed is None or fixed["ask"]:
                            return _ask_arg_error(fixed["ask"] if fixed else question_from_error(why), ran_before)
                        queue, pos = fixed["steps"], 0
                        continue
                    hands_trace.step(s["tool"], s["args"], None, False,
                                     int((_time.monotonic() - t_step) * 1000), why, status="failed")
                    hands_trace.note(outcome="step_failed", error_class=type(exc).__name__)
                    ran_before = [(_hide_wa(t, o)) for t, _, o in ran if t != "none"]
                    note = f". Already ran: {'; '.join(ran_before)}" if ran_before else ""
                    return _fail(f"{s['tool']} failed: {why}{note}")
                status = step_status(s["tool"], str(out))
                if status == "partial":
                    partial = True
                hands_trace.step(s["tool"], s["args"], str(out), True, int((_time.monotonic() - t_step) * 1000),
                                 status=status)
                after = _running()
                if before is not None and after is not None:  # a new app this step did not ask for: tell, never quit
                    allowed = _may_launch(s["tool"], s["args"])
                    unexpected += sorted(a for a in after - before
                                         if allowed is not None and a.lower() not in allowed)
                if after is not None:
                    before = after
                if build_target and s["tool"] == "build_answer" and not _build_waits_for_answer(build_target):
                    take_pending_payload()  # the build took the answer: the question is spent
                done.append(f"{s['tool']} {out}")
                ran.append((s["tool"], s["args"], str(out)))
                last_target.record_command(ran)
            if retried:  # the spoken line and checks follow what actually ran
                reply = {**reply, "steps": [{"tool": t, "args": a} for t, a, _ in ran]}
            if all(s["tool"] == "none" for s in reply["steps"]):
                line = NOT_UNDERSTOOD
                if dropped_rest:
                    line += f" Not run: {', '.join(dropped_rest)}."
            else:
                line = f"Heard: {text}. Did: {'; '.join(done)}"
            if unexpected:
                hands_trace.note(unexpected_launch=unexpected)
                extra = f". Also opened {', '.join(unexpected)} (not asked)"
                line += extra
    except HandsError as exc:  # backstop: never "could not decide", always one short question
        if taken:
            return _ask_again(taken, saved_payload, saved_meta)
        return _ask_arg_error(question_from_error(str(exc) if isinstance(exc, ArgError) else ""), [])
    except ProviderError:
        hands_trace.note(outcome="model_failed")
        return _fail(_model_failed_line())
    wa = any(x["tool"] in ("whatsapp_send", "confirm") for x in reply["steps"]) and not unsure_yes
    # A "yes" to a did-you-mean question adds a bare `confirm` step; that alone says nothing about WhatsApp,
    # so it is not private. A WhatsApp send or remember_name in the same run still is.
    if any(x["tool"] in PRIVATE_TOOLS and not (unsure_yes and x["tool"] == "confirm") for x in reply["steps"]):
        _PRIVATE = True  # also remember_name: its reply holds a nickname and a contact name
    if _PRIVATE and not wa and not reply["ask"]:
        print("Heard: [hidden]. Did: contact name [hidden]" + extra)
    else:
        print(("Heard: [hidden]. Did: whatsapp [hidden]" + extra) if wa and not reply["ask"] else line)  # stdout lands in a log file
    if not reply["ask"]:
        hands_trace.note(outcome=("partial" if partial else "done") if any(x["tool"] != "none" for x in reply["steps"])
                         else "not_understood")
        no_check = list(dict.fromkeys(t for t, _, _ in ran if t != "none" and t not in VERIFY)) if not reply["ask"] else []
        if no_check:
            hands_trace.note(unverified=no_check)
    question = peek_sendable_question()
    card = (from_phone() and not reply["ask"] and bool(question)
            and any(x["tool"] == "whatsapp_send" for x in reply["steps"]) and question in line)
    if reply["ask"]:
        phone_say(reply["ask"], hands_spoken.for_question(reply["ask"]))
    elif card and (phone_spoken("Message ready, tap Send on the card") or phone_card()):
        phone_say(question, False)  # prepared, not sent: the phone shows the card, the tap sends
    elif wa:
        phone_say(("whatsapp, typed but not confirmed" if partial else "whatsapp, done") + extra,
                  hands_spoken.for_steps(ran, partial, extra) or "Done")
    elif all(x["tool"] == "none" for x in reply["steps"]):  # nothing ran: never say "Done."
        phone_say(line, NOT_UNDERSTOOD)
    else:
        spoken = short_say(reply["steps"])
        if partial:
            spoken = spoken.removesuffix(", done") + ", not confirmed"
        quiet = from_phone() and is_quiet(ran, partial, extra)  # tone only: simple action, finished cleanly
        # screen text built from what ran, never the model's say; spoken phrase built from each tool's result
        phone_say(spoken + extra, "" if quiet else hands_spoken.for_steps(ran, partial, extra), quiet)
    if not from_phone() and question and any(x["tool"] == "whatsapp_send" for x in reply["steps"]) \
            and question in line:
        return _ask_with_buttons(question)
    banner(line)
    if not reply["ask"]:
        _start_verify(ran)
    return 0


def _retry_step(text: str, pending: str | None, meta: dict | None, tier: str | None, step: dict, why: str, later: list[dict]) -> dict | None:
    """A tool refused a step's arguments. Re-ask the model once, on the tier that made the plan.
    Returns the new reply (only this step and later ones), or None when the retry fails."""
    user = f"Pending: {pending_block(pending, meta)}\nUser answer: {text}" if pending else text
    try:
        return parse_reply(model_call(tier or os.environ.get("HANDS_FAST", "cheap"), build_system(build_context()),
                                      _retry_user(user, step, why, later)))
    except (HandsError, ProviderError):
        return None


def _run_tap(tap: str) -> int:
    """A signed confirm message with tap=true arrived. HANDS_TAP is "<card id>:<yes|no>".

    Sends only when the id matches the saved message. Never prints a name or the text."""
    import time as _time

    card_id, _, answer = tap.partition(":")
    answer = "yes" if answer == "yes" else "no"
    t0 = _time.monotonic()
    try:
        ok, result = hands_whatsapp.confirm_tap(card_id, answer)
    except Exception as exc:  # a send handler broke: say so, never claim a send
        ok, result = False, "Send failed. Check WhatsApp."
        hands_trace.note(error_class=type(exc).__name__)
    ms = int((_time.monotonic() - t0) * 1000)
    spoken = None  # None: the line itself is spoken when short
    if not ok:
        line, status, rc = result, "failed", 1  # stale card: short reason, pending untouched
    elif answer == "no":
        line, status, rc = "Cancelled. Nothing sent.", "done", 0
    elif result.startswith("Sent to"):  # only a verified send says sent
        line, status, rc, spoken = "Sent.", "done", 0, "Message sent"
    elif result.startswith(("Okay", "Already")):
        line, status, rc = "Nothing sent.", "done", 0
    else:
        line, status, rc = "Not confirmed. Check WhatsApp.", "partial", 1
        spoken = hands_spoken.UNCONFIRMED_SEND if "not confirmed" in result.lower() else hands_spoken.TYPED_NOT_SENT
    hands_trace.step("confirm", {"answer": answer}, result, rc == 0, ms, status=status)
    hands_trace.note(outcome="tap_" + status, source="phone")
    print(line)
    phone_say(line, spoken)
    return rc


def _ask_again(taken: tuple[str, float], payload: dict | None, meta: dict | None = None) -> int:
    """The model reply was unusable. Put his pending question back (with its payload) and say it again."""
    question = taken[0]
    set_pending(question, now=taken[1], payload=payload, **(meta or {}))
    hands_trace.note(outcome="ask")
    print(question)
    phone_say(question, hands_spoken.for_question(question))
    banner(question)
    return 0


def _ask_arg_error(question: str, ran_before: list[str]) -> int:
    """End on one short question through the ask path (the phone can answer it). Keeps the "Already ran:" line."""
    set_pending(question)
    hands_trace.note(outcome="ask")
    note = f" Already ran: {'; '.join(ran_before)}" if ran_before else ""
    print(question + note)
    phone_say(question, hands_spoken.for_question(question))
    banner(question + note)
    return 0


def run_guess(unsure: dict) -> str:
    """He said yes to "Did you mean <guess>?": run the saved request once more with the guess.
    It asks nothing more and never runs confirm again, so it cannot loop."""
    text, heard, guess = str(unsure.get("text", "")), unsure["heard"], unsure["guess"]
    note = f'(He confirmed: the name "{heard}" means "{guess}". Use "{guess}".)'
    reply = decide(f"{text}\n{note}", None)
    if reply["ask"]:
        set_pending(reply["ask"], payload={"unsure": {**reply["unsure"], "text": text}} if reply.get("unsure") else None)
        return f"asked: {reply['ask']}"
    out = []
    for s in reply["steps"]:
        if s["tool"] == "confirm":
            raise HandsError("confirm cannot run inside a re-run")
        out.append(f"{s['tool']} {REGISTRY[s['tool']][1](s['args'])}")
    return "; ".join(out) or "nothing to do"


def _waiter_file() -> Path:
    return Path(os.environ.get("HANDS_WAITER_FILE") or Path(brain_root()) / "kai" / "hands_waiter.pid").expanduser()


def _is_our_waiter(pid: int) -> bool:
    """A saved process ID can be reused by an unrelated process. Stop only a Kai waiter or its notifier."""
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return any(word in out for word in ("agentic", "terminal-notifier", "agentic_os"))


def _become_the_only_waiter() -> None:
    """Only the newest confirmation waits for a click. An older one is stopped, so notifications never pile up."""
    import signal

    path = _waiter_file()
    try:
        for pid in [int(x) for x in path.read_text().split()]:  # the older waiter and its notifier
            if pid != os.getpid() and _is_our_waiter(pid):
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
    except (OSError, ValueError):
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(os.getpid()))
    except OSError:
        pass


def _note_notifier_pid(pid: int) -> None:
    try:
        with _waiter_file().open("a") as f:
            f.write(f"\n{pid}")
    except OSError:
        pass


def _ask_with_buttons(question: str, label: str = "Send") -> int:
    """One Send button on the notification; closing it cancels. A click needs no model call.

    No click before the timeout: the question stays, so a spoken yes still works."""
    _become_the_only_waiter()
    choice = banner(question, title="Kai · WhatsApp" if label == "Send" else "Kai · Claude", actions=[label],
                    timeout=PENDING_TTL_S, sound=True, on_start=_note_notifier_pid)
    hands_trace.note(button=choice or "timeout")
    if choice:
        result = hands_whatsapp.confirm_button(question, choice)
        print("Done." if not result.startswith(("Okay", "Already", "Typed")) else "Not done.")  # no names in the log
        banner(result, title="Kai · WhatsApp")
    return 0


def _offline() -> bool:
    import socket

    try:
        socket.create_connection(("1.1.1.1", 443), timeout=2).close()
        return False
    except OSError:
        return True


def _model_failed_line() -> str:
    return "No internet, try again." if _offline() else "Model failed, try again."


def _fail(line: str) -> int:
    print(line)
    phone_say(line)
    banner(line)
    return 1
