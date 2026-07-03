from __future__ import annotations

import argparse
import sys
from datetime import date

from .brain import BrainStore
from .config import brain_root, state_dir
from .gitops import maybe_commit
from .parser import parse_capture


def _commit(message: str, force: bool = False) -> bool:
    return maybe_commit(brain_root(), state_dir() / "last_commit", message, force=force)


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

    args = ap.parse_args(argv)
    store = BrainStore(brain_root())

    if args.cmd == "add":
        task, category = parse_capture(" ".join(args.text), today=date.today())
        store.add(task, category)
        due = f" (due {task.due.isoformat()})" if task.due else ""
        print(f"added to {category}: {task.text}{due}")
        _commit(f"agentd: add task ({category})")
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
