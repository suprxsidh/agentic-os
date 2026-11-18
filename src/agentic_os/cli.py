from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import date

from .brain import BrainStore
from .capture import submit_capture
from .chat import handle_chat_message
from .config import brain_root, load_env, state_dir
from .gitops import maybe_commit
from .plate import build_plate, render_plate
from .providers.chain import ProviderChain
from .providers.config import provider_chain_config


def _commit(message: str, force: bool = False) -> bool:
    return maybe_commit(brain_root(), state_dir() / "last_commit", message, force=force)


def _fetch_calendar_events(today):
    from .calendar_source import fetch_todays_events

    return fetch_todays_events(today)


def _events_for_chat(today):
    try:
        from .calendar_source import CalendarAccessDenied

        try:
            return _fetch_calendar_events(today)
        except CalendarAccessDenied:
            return []
    except ImportError:
        return []


class _CountingChain:
    """Test and live-scenario wrapper (env KAI_CALL_LOG): logs every model call to a file and
    stops at env KAI_CALL_CAP. With env KAI_STUB_MODEL=1 no model is called: replies come from
    the JSON list in env KAI_STUB_REPLIES ([{"match": regex, "reply": text}]), else ""."""

    def __init__(self, inner, log: str, cap: int, stub: bool):
        self.inner, self.log, self.cap, self.stub = inner, log, cap, stub
        self.failures: list = []

    def _lines(self) -> int:
        try:
            with open(self.log, encoding="utf-8") as fh:
                return sum(1 for _ in fh)
        except OSError:
            return 0

    def complete(self, tier, system, messages):
        if self.cap and self._lines() >= self.cap:
            raise RuntimeError(f"call cap {self.cap} reached")
        user = "\n".join(getattr(m, "content", "") for m in messages)
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"tier": tier, "system": system[:80], "user": user[:200]}) + "\n")
        if not self.stub:
            out = self.inner.complete(tier, system, messages)
            self.failures = list(getattr(self.inner, "failures", []) or [])
            return out
        import re

        try:
            rules = json.loads(os.environ.get("KAI_STUB_REPLIES", "[]"))
        except ValueError:
            rules = []
        for r in rules:
            if re.search(str(r.get("match", "")), user, re.I | re.S) and \
                    re.search(str(r.get("system", "")), system, re.I | re.S):
                return str(r.get("reply", ""))
        return ""


def _build_chain():
    load_env()
    log = os.environ.get("KAI_CALL_LOG")
    stub = os.environ.get("KAI_STUB_MODEL") == "1"
    if log:
        inner = None if stub else ProviderChain(provider_chain_config())
        return _CountingChain(inner, log, int(os.environ.get("KAI_CALL_CAP") or 0), stub)
    return ProviderChain(provider_chain_config())


def _routines_cmd(args) -> int:
    from . import office, places, routines

    if args.action in ("on", "off"):
        flag = routines.kai_dir() / "routines-off"
        if args.action == "off":
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.touch()
        else:
            flag.unlink(missing_ok=True)
        print(f"routines {'ON' if routines.routines_enabled() else 'OFF'}")
        return 0
    if args.action in ("live", "dry"):
        routines.set_mode(brain_root(), args.action)
        print(f"routines mode: {args.action.upper()} (stored in {brain_root()}/kai/routines-mode; "
              "agentd reads it every tick, no restart needed)")
        return 0
    if args.action == "run":
        return _routines_run(args)
    if args.action == "status":
        return _routines_status()
    place = "home" if args.action == "learn-home" else "office"
    current = office.current_fingerprints()
    known = places.load_place_macs(brain_root(), place)
    for iface, mac in sorted(current.items()):
        print(f"fingerprint {iface}: {mac}  ({'known ' + place if mac in known else 'not in ' + place + ' list'})")
    if not current:
        print("no gateway MAC found (offline?)")
    if args.action == "status":
        print(f"office list: {sorted(known) or 'empty, run learn-office'}")
        print(f"at office: {routines.at_office(current, known)}")
    elif not args.confirm:
        print(f"nothing saved. If the MAC(s) above are the {place} network, run:")
        print(f"  agentic routines learn-{place} --confirm")
    else:
        saved = places.learn_place(brain_root(), place, current)
        print(f"saved. {place} list now: {sorted(saved)}")
    return 0


def _activity_cmd(args) -> int:
    from . import activity, audio, office, places, volume_rule

    root = brain_root()
    place = places.current_place(office.current_fingerprints(), root)
    state = audio.read_audio(root)
    rule = volume_rule.load_rule(root, date.today())
    print(f"place: {place}")
    if state is None:
        print("audio: unreadable")
    else:
        print(f"audio: {state.device}, volume {state.volume}, muted {state.muted}, headphones {state.headphones}")
    print(f"mode: {rule['mode']}")
    print(f"observe_until: {rule['observe_until']}")
    for key in ("fires", "would_fires", "overrides"):
        print(f"{key}: {rule[key]}")
    print(f"events today: {activity.count_events(root, date.today())}")
    return 0


class _LazyChain:
    """Builds the provider chain on first use, so EEN-only calls never build one."""

    def __init__(self):
        self._chain = None

    def complete(self, tier, system, messages):
        if self._chain is None:
            self._chain = _build_chain()
        return self._chain.complete(tier, system, messages)

    @property
    def failures(self) -> list[tuple[str, str]]:
        """(provider, reason) for the last call; empty if no chain was ever built."""
        return list(getattr(self._chain, "failures", []) or [])


_PROVIDER_LABELS = {"claude_cli": "Claude login", "gemini": "Gemini",
                    "openai_compat": "NVIDIA", "anthropic": "Anthropic"}


def _failure_text(chain, answered: bool) -> str:
    """Short reason line when the chain failed and nothing real answered, else ''."""
    failures = getattr(chain, "failures", None) or []
    if answered or not failures:
        return ""
    return "; ".join(f"{_PROVIDER_LABELS.get(n, n)}: {r}" for n, r in failures)


def _real_answer(line: str) -> bool:
    from . import meeting

    return bool(line) and line not in (meeting.FALLBACK_LINE, meeting.NO_ANSWER_LINE) \
        and not meeting.is_een_line(line)


_MEETING_VERBS = ("list", "say", "broadcast", "kai", "green", "deadline", "ack",
                  "ready", "stopbuild")


def _build_field(root, project: str) -> dict | None:
    from . import builds

    jobs = builds.open_jobs(root, project)
    if not jobs:
        return None
    return {"id": jobs[0].id, "status": jobs[0].status, "request": jobs[0].request}


def _ledger_turn(root, project: str, text: str, chain, today, source: str, default_project,
                 focus: str | None = None):
    """Record what he stated in every relevant file. None: not a statement, route as usual.
    A ledger failure never blocks the chat."""
    try:
        from . import managers, record

        if project and managers.is_een(root, project):
            return None
        from . import meeting

        if meeting.is_inbox_turn(root, text):
            return None  # "a1b2 A", "A", "later": the inbox owns this line, no model call
        from . import evening

        if evening.is_evening_turn(root, text, today):
            return None  # "what's tonight", "Revive": the evening card owns it, no model call
        return record.handle_turn(root, text, chain, today, source, default_project, focus)
    except Exception:
        return None


def _log_ledger_turn(root, text: str, led: dict) -> None:
    """The ledger answers some turns by itself. Log them, so "it" still has a project next turn."""
    try:
        from datetime import datetime

        from . import meeting

        meeting._write_turn({"t": datetime.now().isoformat(timespec="seconds"),
                             "project": led.get("project"), "user": text, "reply": led.get("note"),
                             "error": None, "ms": 0, "provider": None, "model": None,
                             "context_chars": 0, "matched_project": None})
    except Exception:
        pass


def _inbox_cmd(args) -> int:
    """JSON only on stdout, exit 0 even for an unknown id or choice (ok=false)."""
    from . import meeting

    root = brain_root()
    try:
        if args.action == "list":
            out = meeting.inbox_cards(root)
        elif args.action == "answer":
            if len(args.rest) < 2:
                out = {"ok": False, "status": "bad_option", "message": "Usage: agentic inbox answer <id> <choice> --via room"}
            else:
                out = meeting.inbox_answer(root, args.rest[0], " ".join(args.rest[1:]), args.via)
        else:
            out = (meeting.inbox_later(root, args.rest[0]) if args.rest else
                   {"ok": False, "status": "unknown_id", "message": "Usage: agentic inbox later <id>"})
    except Exception as exc:  # never a traceback on stdout
        out = [] if args.action == "list" else {"ok": False, "status": "error",
                                                "message": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(out, ensure_ascii=False))
    return 0


def _kai_cmd(args) -> int:
    """`agentic kai opening [--force] --json`: the evening card as JSON. Never a traceback."""
    from . import evening

    try:
        out = evening.opening(brain_root(), evening.now(), force=args.force)
    except Exception as exc:
        out = {"show": False, "text": "", "picks": [], "stale": "", "choices": [], "inbox": [],
               "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(out, ensure_ascii=False))
    return 0


def _ledger_cmd(args) -> int:
    from . import record

    root, today = brain_root(), date.today()
    if args.action == "list":
        rows = record.read_ledger(root)[-20:]
        print("\n".join(record.format_entry(r) for r in rows) or "ledger is empty")
    elif args.action == "undo":
        print(record.undo(root, today, args.id))
    else:
        lines = record.check(root, today)
        print("\n".join(lines) or "no drift found")
    return 0


def _meeting_verb(args) -> dict:
    """Run one meeting-room verb. Raises ValueError with a plain message."""
    from datetime import date as _date

    from datetime import datetime

    from . import kai_actions, managers, meeting

    root, today = brain_root(), date.today()
    parts = ([args.project] if args.project is not None else []) + list(args.word)
    if args.action == "list":
        seated = set(meeting.seat(root, today, [], []))
        rows = managers.list_managers(root, today)
        # asking first: oldest ask, undated last, then name. The rest keep name order.
        rows.sort(key=lambda m: (0, m.ask_since is None, m.ask_since or date.min, m.project)
                  if m.ask else (1, False, date.min, m.project))
        return {"managers": [
            {"project": m.project, "band": m.band,
             "character": m.character or managers.default_character(m.project),
             "personality": m.personality, "ask": m.ask,
             "chip": meeting.chip_text(root, m),
             "ask_since": m.ask_since.isoformat() if m.ask_since else "", "green_light": m.green_light,
             "deadlines": list(m.deadlines), "seated": m.project in seated,
             "build": _build_field(root, m.project)}
            for m in rows]}
    if args.action == "ack":
        return {"acked": managers.ack_all(root, today)}
    if args.action == "say":
        if len(parts) < 2:
            raise ValueError("usage: agentic managers say -- <project> <text...>")
        chain = _LazyChain()
        said = " ".join(parts[1:])
        led = _ledger_turn(root, parts[0], said, chain, today, f"manager:{parts[0]}", parts[0])
        if led is not None and not led.get("continue"):
            return {"project": parts[0], "text": led["note"], "build": _build_field(root, parts[0]),
                    "error": _failure_text(chain, True)}
        acted = kai_actions.action_layer(root, said, chain, today, parts[0]) \
            if (kai_actions.looks_like_request(said) or kai_actions.is_push_turn(root, said)
                or meeting._pending_load(root)) else None
        if acted is not None:  # an action request: Kai's code answers, the manager never sees it
            meeting._write_turn({"t": datetime.now().isoformat(timespec="seconds"),
                                 "project": parts[0], "user": said, "reply": acted.get("note"),
                                 "error": None, "ms": 0, "provider": None, "model": None,
                                 "context_chars": 0, "matched_project": None})
            return {"project": parts[0], "text": acted["note"], "build": _build_field(root, parts[0]),
                    "error": "", "choices": acted.get("choices") or []}
        first = not meeting.recent_turns(root)
        text = meeting.say(root, parts[0], said, chain, today)
        if led is not None:
            text = f"{text} {led['note']}".strip()
        if first and (hint := meeting.inbox_hint(root)):
            text = f"{text} {hint}".strip()
        return {"project": parts[0], "text": text, "build": _build_field(root, parts[0]),
                "error": _failure_text(chain, _real_answer(text))}
    if args.action in ("ready", "stopbuild"):
        from . import builds

        if len(parts) != 1:
            raise ValueError(f"usage: agentic managers {args.action} -- <project>")
        fn = builds.mark_ready if args.action == "ready" else builds.stop_job
        return {"message": fn(root, parts[0])}
    if args.action == "broadcast":
        if not parts:
            raise ValueError("usage: agentic managers broadcast <text>")
        chain = _LazyChain()
        answers = meeting.broadcast(root, " ".join(parts), chain, today)
        return {"answers": answers,
                "error": _failure_text(chain, any(_real_answer(a) for a in answers.values()))}
    if args.action == "kai":
        if not parts:
            raise ValueError("usage: agentic managers kai <text>")
        chain = _LazyChain()
        said = " ".join(parts)
        led = _ledger_turn(root, "", said, chain, today, "room", None, meeting.last_project(root))
        if led is not None and not led.get("continue"):
            _log_ledger_turn(root, said, led)
            return {"picked": [], "answers": {}, "ranked": [], "actions": [], "note": led["note"],
                    "error": _failure_text(chain, True)}
        res = meeting.kai_route(root, said, chain, today,
                                focus_hint=(led or {}).get("project") or "")
        res.setdefault("actions", [])
        if led is not None:  # the ledger spoke first (applied), or asks "Save that?" after the answer
            res["note"] = (f"{led['note']} {res.get('note', '')}" if led.get("applied")
                           else f"{res.get('note', '')} {led['note']}").strip()
        if res["actions"]:
            try:
                from . import record

                line = record.after_actions(root, said, res["actions"], today, "room")
                if line:
                    res["note"] = f"{res.get('note', '')} {line}".strip()
            except Exception:
                pass
        answered = any(_real_answer(a) for a in res.get("answers", {}).values()) \
            or bool(res.get("actions"))
        res["error"] = _failure_text(chain, answered)
        return res
    if args.action == "green":
        if len(parts) != 2:
            raise ValueError("usage: agentic managers green -- <project> yes|stop")
        return {"message": managers.green(root, parts[0], parts[1], today)}
    # deadline
    if len(parts) < 3:
        raise ValueError("usage: agentic managers deadline -- <project> <YYYY-MM-DD> <text...>")
    managers._known(root, parts[0])
    try:
        due = _date.fromisoformat(parts[1])
    except ValueError:
        raise ValueError(f"bad date {parts[1]!r}, use YYYY-MM-DD") from None
    managers.add_deadline(root, parts[0], due, " ".join(parts[2:]))
    return {"message": f"{parts[0]}: deadline {due.isoformat()} added."}


def _managers_cmd(args) -> int:
    from . import managers

    if args.action in _MEETING_VERBS:
        import contextlib

        code, out = 0, {}
        try:
            with contextlib.redirect_stdout(sys.stderr):  # stdout is one JSON object only
                out = _meeting_verb(args)
        except ValueError as exc:
            code, out = 1, {"error": str(exc)}
        except Exception as exc:  # never a traceback on stdout
            code, out = 1, {"error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(out, ensure_ascii=False))
        return code
    today = date.today()
    word = args.word[0] if args.word else None
    if args.action == "status":
        print(managers.status_text(brain_root(), today))
    elif args.action == "seed":
        rows = managers.seed(brain_root(), today)
        for project, band, touched in rows:
            print(f"{project}: {band} (last touch {touched.isoformat()})")
        print(f"seeded {len(rows)} managers")
    else:
        if not args.project or not word:
            print("usage: agentic managers reply -- <project> <active|stale|blocked|done|closed|home>")
            return 2
        try:
            print(managers.reply(brain_root(), args.project, word, today))
        except ValueError as exc:
            print(f"error: {exc}")
            return 2
    return 0


def _routines_status() -> int:
    from . import office, routines

    known = routines.load_office_macs(brain_root())
    env_over = os.environ.get("KAI_ROUTINES_DRYRUN")
    mode = "DRY" if routines.dry_run_default() else "LIVE"
    print(f"mode: {mode}" + (f" (env KAI_ROUTINES_DRYRUN={env_over} override)" if env_over is not None else ""))
    print(f"enabled: {'yes' if routines.routines_enabled() else 'no'}")
    print(f"office list: {sorted(known) or 'empty, run learn-office'}")
    current = office.current_fingerprints()
    for iface, mac in sorted(current.items()):
        print(f"fingerprint {iface}: {mac}  ({'known office' if mac in known else 'not in office list'})")
    print(f"at office: {routines.at_office(current, known)}")
    print(f"last run: {routines.load_state(state_dir()).get('last_run', 'never')}")
    return 0


def _routines_run(args) -> int:
    """Standalone run of the office morning routine with its own countdown panel."""
    from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
    from PyObjCTools import AppHelper

    from . import routines
    from .ui.countdown import show_countdown

    dry = not args.live
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    result: list[str] = []

    def show(seconds, on_result):
        def done(cancelled):
            on_result(cancelled)
            AppHelper.stopEventLoop()

        mode = "DRY RUN, launches nothing" if dry else "live"
        show_countdown(f"Kai: office morning ({mode})",
                       "Opens OpenVPN Connect and Antigravity IDE and starts /good-morning. Press Cancel to stop it.",
                       seconds, done)

    p_hands = sub.add_parser("hands", help="Kai voice hands: turn spoken text into steps")
    p_hands.add_argument("text", nargs="*")
    p_hands.add_argument("--dry-run", action="store_true",
                         help="call the model and print the steps; run nothing, no banner")

    from datetime import datetime
    if args.cmd == "hands":
        from . import hands

        text = " ".join(args.text)
        return hands.run_dry(text) if args.dry_run else hands.run(text)

    env = routines.build_env(
        brain_root(), state_dir(), show, dry_run=dry,
    )
    env.assume_office = args.assume_office
    outcome = routines.run_morning(datetime.now(), env)
    if outcome == "countdown-showing":
        AppHelper.runEventLoop()
        # finish() ran inside the loop; read outcome from state/journal
        outcome = "finished, see the journal line below"
    print(f"outcome: {outcome}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agentic", description="brain-backed task capture")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="capture a task in natural language")
    p_add.add_argument("text", nargs="+")

    p_list = sub.add_parser("list", help="list open tasks")
    p_list.add_argument("category", nargs="?", default=None)
    p_list.add_argument("--all", action="store_true", help="include completed tasks")

    p_done = sub.add_parser("done", help="complete a task by category and index")
    p_done.add_argument("category")
    p_done.add_argument("index", type=int)

    sub.add_parser("sync", help="commit pending brain task changes now")

    sub.add_parser("plate", help="show what's on your plate today")

    p_chat = sub.add_parser("chat", help="chat with your assistant")
    p_chat.add_argument("message", nargs="+")

    sub.add_parser("canary", help="check configured provider health")

    p_rt = sub.add_parser("routines", help="Kai routines (office morning)")
    p_rt.add_argument("action", choices=["status", "learn-office", "learn-home", "run", "on", "off", "live", "dry"])
    p_rt.add_argument("--live", action="store_true", help="run: really launch (default is dry-run)")
    p_rt.add_argument("--assume-office", action="store_true", help="run: skip the office check (testing)")
    p_rt.add_argument("--confirm", action="store_true", help="learn-office: really save")

    p_act = sub.add_parser("activity", help="Kai activity recorder and volume rule")
    p_act.add_argument("action", choices=["status"])

    p_mgr = sub.add_parser("managers", help="Kai project managers (notify only)")
    p_mgr.add_argument("action", choices=["status", "seed", "reply", *_MEETING_VERBS])
    p_mgr.add_argument("project", nargs="?")
    p_mgr.add_argument("word", nargs="*")
    p_mgr.add_argument("--json", action="store_true", help="list: accepted, output is always JSON")

    p_inb = sub.add_parser("inbox", help="Kai inbox: list, answer, later (JSON)")
    p_inb.add_argument("action", choices=["list", "answer", "later"])
    p_inb.add_argument("rest", nargs="*")
    p_inb.add_argument("--json", action="store_true", help="list: accepted, output is always JSON")
    p_inb.add_argument("--via", default="room", choices=["room", "phone"])

    p_kai = sub.add_parser("kai", help="Kai speaks first: the evening card (JSON)")
    p_kai.add_argument("action", choices=["opening"])
    p_kai.add_argument("--force", action="store_true", help="show it even if already shown tonight")
    p_kai.add_argument("--json", action="store_true", help="accepted, output is always JSON")

    p_rel = sub.add_parser("release", help="Kai push reminder (read-only)")
    p_rel.add_argument("action", choices=["check"])

    p_led = sub.add_parser("ledger", help="Kai ledger: list, undo <id>, check")
    p_led.add_argument("action", choices=["list", "undo", "check"])
    p_led.add_argument("id", nargs="?")

    args = ap.parse_args(argv)
    if args.cmd == "release":
        from . import release

        print(release.format_candidates(release.candidates(brain_root())))
        return 0
    if args.cmd == "kai":
        return _kai_cmd(args)
    if args.cmd == "ledger":
        return _ledger_cmd(args)
    if args.cmd == "inbox":
        return _inbox_cmd(args)
    if args.cmd == "managers":
        if args.action == "reply" and args.word and args.word[0] not in (
                "active", "stale", "blocked", "done", "closed", "home"):
            ap.error(f"unknown reply word {args.word[0]!r}")
        return _managers_cmd(args)
    if args.cmd == "activity":
        return _activity_cmd(args)
    if args.cmd == "routines":
        return _routines_cmd(args)
    store = BrainStore(brain_root())

    if args.cmd == "add":
        print(submit_capture(" ".join(args.text)))
    elif args.cmd == "list":
        rows = store.list(args.category, include_done=args.all)
        if not rows:
            print("no open tasks")
        for cat, idx, t in rows:
            mark = "x" if t.done else " "
            due = f"  !{t.due.isoformat()}" if t.due else ""
            extra = "".join(f" @{c}" for c in t.clients) + "".join(f" #{g}" for g in t.tags)
            print(f"[{mark}] {cat}:{idx}  {t.text}{due}{extra}")
    elif args.cmd == "done":
        task = store.complete(args.category, args.index)
        print(f"done: {task.text}")
        _commit(f"agentd: complete task ({args.category})")
    elif args.cmd == "sync":
        print("committed" if _commit("agentd: sync tasks", force=True) else "nothing to commit")
    elif args.cmd == "plate":
        try:
            from .calendar_source import CalendarAccessDenied

            events = _fetch_calendar_events(date.today())
        except ImportError:
            print("calendar unavailable — install the ui extra: uv sync --extra ui")
            events = []
        except CalendarAccessDenied:
            print(
                "calendar access not granted — grant it in "
                "System Settings → Privacy & Security → Calendars"
            )
            events = []
        plate = build_plate(store, brain_root(), events, date.today())
        print(render_plate(plate, date.today()))
    elif args.cmd == "chat":
        events = _events_for_chat(date.today())
        try:
            from .calendar_source import fetch_events_range

            upcoming = fetch_events_range(date.today(), days=8)
        except Exception:
            upcoming = None
        try:
            chain = _build_chain()
        except Exception as exc:  # any provider/config failure surfaces cleanly, not a crash
            print(f"error: {exc}")
            return 1
        result = handle_chat_message(
            store, brain_root(), chain, events, " ".join(args.message), date.today(),
            upcoming=upcoming,
        )
        print(result.reply)
        for action in result.actions_taken:
            print(f"  -> {action}")
    elif args.cmd == "canary":
        from .canary import run_canary
        from .providers.chain import _ADAPTERS
        from .providers.config import provider_chain_config

        load_env()
        configs = provider_chain_config()
        if not configs:
            print("no providers configured — set at least one API key in .env")
            return 1
        adapters = {c.name: _ADAPTERS[c.name](c) for c in configs}
        results = run_canary(adapters, nonce=uuid.uuid4().hex[:12])
        for r in results:
            status = "PASS" if r.passed else f"FAIL ({r.detail})"
            print(f"{r.provider:14s} {r.check:11s} {status}")
        return 0 if all(r.passed for r in results) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
