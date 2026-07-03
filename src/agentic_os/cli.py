from __future__ import annotations

import argparse
import sys
from datetime import date

from .brain import BrainStore
from .capture import submit_capture
from .config import brain_root, state_dir
from .gitops import maybe_commit
from .plate import build_plate, render_plate


def _commit(message: str, force: bool = False) -> bool:
    return maybe_commit(brain_root(), state_dir() / "last_commit", message, force=force)


def _fetch_calendar_events(today):
    from .calendar_source import fetch_todays_events

    return fetch_todays_events(today)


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

    args = ap.parse_args(argv)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
