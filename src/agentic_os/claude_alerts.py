"""Phone alerts when Claude waits for the user (phone block 4, step 4).

agentd calls AlertWatcher.poll() on its phone tick. It reads new lines of
claude_events.jsonl (byte offset kept in memory, starts at end of file) and
sends one signed `alert` message per Notification. The message carries no
conversation text: the phone shows it on the lock screen.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import phone_link as pl

ALERT_TTL_S = 3600
MIN_GAP_S = 120
ALERT_TEXT = "Claude needs you"
_IDLE_MARK = "waiting for your input"
_MAX_READ = 256 * 1024


def _events_path() -> Path:
    from . import claude_transcripts as ct
    return ct.EVENTS_PATH


def folder_tail(cwd: str) -> str:
    parts = [p for p in (cwd or "").split("/") if p]
    return parts[-1][:60] if parts else ""


def _is_work(cwd: str) -> bool:
    try:
        from . import claude_sessions as cs
        return cs.is_work_cwd(cwd)
    except Exception:
        return False


def build_alert(row: dict) -> dict | None:
    """Alert message for one event row, or None when it must not alert."""
    if row.get("event") != "Notification":
        return None
    if _IDLE_MARK in str(row.get("text", "")).lower():
        return None
    sid = str(row.get("session_id") or "")
    if not sid:
        return None
    try:
        pane = int(row.get("pane_id"))
    except (TypeError, ValueError):
        pane = -1
    cwd = str(row.get("cwd") or "")
    return {"type": "alert", "session_id": sid, "pane": pane, "folder": folder_tail(cwd),
            "is_work": _is_work(cwd), "text": ALERT_TEXT}


class AlertWatcher:
    def __init__(self, path: Path | None = None, clock=time.time):
        self._path = path
        self._clock = clock
        self._offset: int | None = None
        self._last: dict[str, float] = {}

    def path(self) -> Path:
        return self._path or _events_path()

    def _new_lines(self) -> list[str]:
        p = self.path()
        try:
            size = p.stat().st_size
        except OSError:
            self._offset = 0 if self._offset is not None else None
            return []
        if self._offset is None:      # first look: old events never fire
            self._offset = size
            return []
        if size < self._offset:       # file rotated or truncated
            self._offset = 0
        if size == self._offset:
            return []
        with open(p, "rb") as f:
            f.seek(self._offset)
            data = f.read(min(size - self._offset, _MAX_READ))
        end = data.rfind(b"\n")
        if end < 0:                   # partial line: wait for the rest
            if len(data) >= _MAX_READ:
                self._offset += len(data)
            return []
        self._offset += end + 1
        return data[:end].decode("utf-8", "replace").splitlines()

    def _push_finished(self, lines: list[str]) -> None:
        """One phone push ("Your job finished", no content) per Stop event, the same moment the Mac banner fires.
        Goes through ntfy, which reaches the phone in the background. ntfy keeps its own limits
        (6 an hour, 30 s apart) and the phone stays silent in quiet hours. Never raises."""
        try:
            from . import ntfy
            for line in lines:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("event") == "Stop" and row.get("session_id"):
                    ntfy.alert(ntfy.DONE_TEXT, force=True)
        except Exception:
            pass

    def poll(self) -> int:
        """Send alerts for new events. Returns how many were sent. Never raises."""
        try:
            lines = self._new_lines()
            if not lines:
                return 0
            self._push_finished(lines)
            pair = pl.load_pair()
            if not pair or pair.get("state") != "paired":
                return 0
            sent = 0
            for line in lines:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                msg = build_alert(row) if isinstance(row, dict) else None
                if not msg:
                    continue
                now = self._clock()
                if now - self._last.get(msg["session_id"], -1e9) < MIN_GAP_S:
                    continue
                self._last[msg["session_id"]] = now
                try:
                    seq = pl.send(msg, ttl=ALERT_TTL_S)
                    pl.log_event("claude_alert", seq=seq, session_id=msg["session_id"],
                                 pane=msg["pane"], folder=msg["folder"], is_work=msg["is_work"])
                    sent += 1
                except Exception as e:
                    pl.log_event("claude_alert_failed", session_id=msg["session_id"],
                                 error=type(e).__name__)
            return sent
        except Exception:
            return 0


_WATCHER = AlertWatcher()


def poll() -> int:
    return _WATCHER.poll()
