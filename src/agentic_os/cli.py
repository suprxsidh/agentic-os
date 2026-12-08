from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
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
    from . import meeting, room_router

    return bool(line) and line not in (meeting.FALLBACK_LINE, meeting.NO_ANSWER_LINE) \
        and not meeting.is_een_line(line) and not line.startswith(room_router.MODEL_FAIL)


_MEETING_VERBS = ("list", "say", "broadcast", "kai", "green", "deadline", "ack",
                  "ready", "stopbuild")


def _build_field(root, project: str) -> dict | None:
    from . import builds

    jobs = builds.open_jobs(root, project)
    if not jobs:
        return None
    return {"id": jobs[0].id, "status": jobs[0].status, "request": jobs[0].request}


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


def _call_cmd(args) -> int:
    """`agentic call test [--at ISO]`: print the call decision as JSON. Rings nothing, writes nothing."""
    from datetime import datetime

    from . import call

    try:
        at = datetime.fromisoformat(args.at) if args.at else None
        out = call.decide(brain_root(), at)
        out["quiet_hours"] = call.in_quiet_hours(at or datetime.now())
    except Exception as exc:  # never a traceback on stdout
        out = {"call": False, "reason": f"error: {type(exc).__name__}: {exc}", "items": []}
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

    from . import managers, meeting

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
        managers._known(root, parts[0])  # an unknown project is an error, before any model call
        chain = _LazyChain()
        said = " ".join(parts[1:])
        # one reader: the model router reads this line, with this project as the chat focus
        res = meeting.kai_route(root, said, chain, today, focus_hint=parts[0])
        text = " ".join(x for x in [*res.get("answers", {}).values(), res.get("note", "")] if x)
        return {"project": parts[0], "text": text, "build": _build_field(root, parts[0]),
                "error": _failure_text(chain, _real_answer(text)), "choices": res.get("choices") or []}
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
        res = meeting.kai_route(root, " ".join(parts), chain, today)
        res.setdefault("actions", [])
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


def _project_files_cmd(args) -> int:
    from . import project_files as pf

    try:
        rows = pf.check_projects(brain_root(), args.slug)
    except pf.ProjectFileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    counts = pf.summarize(rows)
    if args.json:
        print(json.dumps({"counts": counts, "projects": [
            {"slug": r.slug, "status": r.status, "folder": r.folder,
             "problems": [{"file": p.file, "reason": p.reason, "detail": p.detail}
                          for p in r.problems]} for r in rows]}, indent=2))
    else:
        for r in rows:
            why = ", ".join(sorted({str(p) for p in r.problems}))
            print(f"{r.status:10} {r.slug}" + (f"  {why}" if why else ""))
        print("total: " + ", ".join(f"{n} {k}" for k, n in counts.items()))
    return 0 if all(r.status == "valid" for r in rows) else 1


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

    from datetime import datetime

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

    p_pf = sub.add_parser("project-files", help="check Kai project files (kai.md, next.md)")
    p_pf.add_argument("action", choices=["check"])
    p_pf.add_argument("slug", nargs="?")
    p_pf.add_argument("--json", action="store_true")

    p_bands = sub.add_parser("bands", help="project bands vs git dates (read-only with --check)")
    p_bands.add_argument("--check", action="store_true", required=True)

    p_pr = sub.add_parser("project-refresh", help="refresh Kai project files from git, builds, tasks")
    p_pr.add_argument("slug", nargs="?")
    p_pr.add_argument("--dry-run", action="store_true")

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

    p_ba = sub.add_parser("build-ask", help="put a build job into 'needs approval' (sends the phone card)")
    p_ba.add_argument("job_id")
    p_ba.add_argument("--command", required=True, action="append",
                      help="repeat for several steps; they run in order, one Approve covers all")
    p_ba.add_argument("--why", default="")

    p_kai = sub.add_parser("kai", help="Kai speaks first: the evening card (JSON)")
    p_kai.add_argument("action", choices=["opening"])
    p_kai.add_argument("--force", action="store_true", help="show it even if already shown tonight")
    p_kai.add_argument("--json", action="store_true", help="accepted, output is always JSON")

    p_rel = sub.add_parser("release", help="Kai push reminder (read-only)")
    p_rel.add_argument("action", choices=["check"])

    p_led = sub.add_parser("ledger", help="Kai ledger: list, undo <id>, check")
    p_led.add_argument("action", choices=["list", "undo", "check"])
    p_led.add_argument("id", nargs="?")

    p_phone = sub.add_parser("phone", help="Kai phone link: pair, status, drain, revoke")
    p_phone.add_argument("action", choices=["pair", "status", "drain", "revoke"])

    p_ntfy = sub.add_parser("ntfy", help="phone alerts through ntfy.sh: setup, test")
    p_ntfy.add_argument("action", choices=["setup", "test"])

    p_call = sub.add_parser("call", help="Kai call rules: 'test' prints the decision (JSON), rings nothing")
    p_call.add_argument("action", choices=["test"])
    p_call.add_argument("--at", default=None, help="fake clock, ISO time like 2026-11-26T01:00:00")

    p_claude = sub.add_parser("claude", help="Live Claude sessions in WezTerm: list, tail, say")
    p_claude.add_argument("action", choices=["list", "tail", "say"])
    p_claude.add_argument("pane", nargs="?", type=int)
    p_claude.add_argument("text", nargs="*")

    sub.add_parser("doctor", help="check what Kai's tools need (binaries, permissions, settings) and agentd's code version")
    sub.add_parser("hands-warm", help="Mac mic opened: have one hands claude process ready")
    p_lo = sub.add_parser("listen-only", help="voice test mode: Kai only repeats what she heard, runs nothing; pull = copy the phone voice clips to the Mac")
    p_lo.add_argument("state", choices=["on", "off", "status", "pull"])
    p_hands = sub.add_parser("hands", help="Kai voice hands: turn spoken text into steps")
    p_hands.add_argument("text", nargs="*")
    p_hands.add_argument("--dry-run", action="store_true",
                         help="call the model and print the steps; run nothing, no banner")

    p_hands.add_argument("--id", dest="utterance_id", default=None,
                         help="id of the dictation or phone message; the same id inside 10 s runs once")

    p_hands.add_argument("--alts", default=None,
                         help="JSON list of other speech to text hearings of the same audio (or env HANDS_ALTS)")

    args = ap.parse_args(argv)
    if args.cmd == "doctor":
        from . import doctor

        return doctor.main()
    if args.cmd == "listen-only" and args.state == "pull":
        from . import voice_clips

        rc, msg = voice_clips.pull()
        print(msg)
        return rc
    if args.cmd == "listen-only":
        flag = Path(brain_root()) / "kai" / "listen_only"
        if args.state == "on":
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.touch()
        elif args.state == "off":
            flag.unlink(missing_ok=True)
        print("listen-only: " + ("on" if flag.exists() else "off"))
        return 0
    if args.cmd == "hands-warm":
        from . import hands

        return 0 if hands.prewarm() else 1
    if args.cmd == "hands":
        from . import hands

        text = " ".join(args.text)
        uid = args.utterance_id or os.environ.get("HANDS_UTTERANCE_ID") or None
        try:
            alts = json.loads(args.alts or os.environ.get("HANDS_ALTS") or "[]")
        except ValueError:
            alts = []
        if args.dry_run:
            return hands.run_dry(text, alts) if alts else hands.run_dry(text)
        hands.DETACH_VERIFY = True  # checks run in a child process after this one exits: no wait
        try:
            return hands.run(text, utterance_id=uid, **({"alts": alts} if alts else {}))
        finally:
            hands.DETACH_VERIFY = False
    if args.cmd == "phone":
        from . import phone_cli

        load_env()  # PHONE_RELAY_URL lives in .env; real env vars still win
        return phone_cli.run(args)
    if args.cmd == "call":
        return _call_cmd(args)
    if args.cmd == "ntfy":
        from . import ntfy

        return ntfy.run(args.action)
    if args.cmd == "claude":
        from . import claude_cli

        return claude_cli.run(args)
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
    if args.cmd == "bands":
        from . import managers

        rows = managers.band_disagreements(brain_root(), date.today())
        for project, have, want in rows:
            print(f"{project}: file says {have}, dates say {want}")
        print(f"{len(rows)} bands disagree with git")
        return 1 if rows else 0
    if args.cmd == "build-ask":
        from . import builds

        try:
            found = next((j for j in builds.list_jobs(brain_root()) if j.id == args.job_id), None)
            if found is None:
                raise ValueError(f"no job {args.job_id}")
            bad = builds.validate_steps(" && ".join(args.command), Path(found.worktree))[1]
            if bad:
                raise ValueError(f"refused: {bad}")
            job = builds.ask_approval(brain_root(), args.job_id, args.command, args.why)
        except ValueError as e:
            print(e)
            return 1
        print(f"{job.project}-{job.id}: needs approval ({job.pending_command})")
        return 0
    if args.cmd == "project-files":
        return _project_files_cmd(args)
    if args.cmd == "project-refresh":
        from . import project_refresh

        return project_refresh.run(args, brain_root(), _build_chain)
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
