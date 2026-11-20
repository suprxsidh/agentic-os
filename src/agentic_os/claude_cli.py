"""`agentic claude list|tail <pane>|say <pane> <text-or-key>`."""
from __future__ import annotations

import sys

from . import claude_sessions as cs


def run(args) -> int:
    try:
        if args.action == "list":
            rows = cs.list_sessions()
            if not rows:
                print("No Claude sessions in WezTerm.")
            for r in rows:
                print(f"{r['pane_id']}\t{'WORK' if r['is_work'] else 'personal'}\t{r['cwd']}\t{r['title']}")
            return 0
        if args.pane is None:
            print("claude: this action needs a pane id", file=sys.stderr)
            return 2
        if args.action == "tail":
            print(cs.tail(args.pane))
            return 0
        if args.action == "say":
            if not args.text:
                print("claude: say needs text or a key (1, 2, 3, Enter, Esc)", file=sys.stderr)
                return 2
            print(cs.say(args.pane, " ".join(args.text)))
            return 0
    except cs.SessionError as e:
        print(f"claude: refused or failed: {e}", file=sys.stderr)
        return 1
    return 2
