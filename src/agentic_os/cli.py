from __future__ import annotations

import argparse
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


def _build_chain():
    load_env()
    return ProviderChain(provider_chain_config())


def _routines_cmd(args) -> int:
    from . import office, routines

    current = office.current_fingerprints()
    known = routines.load_office_macs(brain_root())
    for iface, mac in sorted(current.items()):
        print(f"fingerprint {iface}: {mac}  ({'known office' if mac in known else 'not in office list'})")
    if not current:
        print("no gateway MAC found (offline?)")
    if args.action == "status":
        print(f"office list: {sorted(known) or 'empty, run learn-office'}")
        print(f"at office: {routines.at_office(current, known)}")
    elif not args.confirm:
        print("nothing saved. If the MAC(s) above are the office network, run:")
        print("  agentic routines learn-office --confirm")
    else:
        saved = routines.learn_office(brain_root(), current)
        print(f"saved. office list now: {sorted(saved)}")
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
    p_rt.add_argument("action", choices=["status", "learn-office"])
    p_rt.add_argument("--confirm", action="store_true", help="learn-office: really save")

    args = ap.parse_args(argv)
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
