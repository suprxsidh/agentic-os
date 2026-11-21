#!/usr/bin/env python3
"""Claude Code hook emitter: one JSON line per Notification or Stop event.

Reads the hook JSON on stdin. Appends to ~/.config/agentic-os/claude_events.jsonl
(mode 0600). Never fails the hook: any error exits 0 silently.
"""
import json
import os
import sys
import time
from pathlib import Path

MAX_TEXT = 200


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        data = {}
    try:
        event = str(data.get("hook_event_name", ""))
        if event not in ("Notification", "Stop"):
            return 0
        text = data.get("message") or data.get("last_assistant_message") or ""
        row = {
            "ts": int(time.time()),
            "session_id": data.get("session_id", ""),
            "pane_id": os.environ.get("WEZTERM_PANE", ""),
            "cwd": data.get("cwd", ""),
            "event": event,
            "text": " ".join(str(text).split())[:MAX_TEXT],
        }
        base = os.environ.get("AGENTIC_STATE", str(Path.home() / ".config" / "agentic-os"))
        path = Path(base).expanduser() / "claude_events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
            from agentic_os.logrotate import rotate_if_big
            rotate_if_big(path)
        except Exception:
            pass
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, (json.dumps(row, ensure_ascii=False) + "\n").encode())
        finally:
            os.close(fd)
        os.chmod(path, 0o600)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
