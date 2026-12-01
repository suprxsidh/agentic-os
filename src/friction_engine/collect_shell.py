"""Shell collector. Reads hashed command lines from a spool file a zsh hook writes."""
from __future__ import annotations

import json
import re

from . import killswitch, paths
from .events import Event

MAX_BYTES = 1_000_000
_HEX = re.compile(r"^[0-9a-f]{64}$")


class ShellCollector:
    name = "shell"

    def __init__(self, tok, spool_dir=None):
        self.tok = tok
        self._spool = spool_dir
        self._offset = 0
        self.dropped = 0
        self.last_error: str | None = None

    def _file(self):
        base = self._spool if self._spool is not None else paths.spool_dir()
        from pathlib import Path
        return Path(base) / "shell.jsonl"

    @staticmethod
    def _valid(d) -> bool:
        if not isinstance(d, dict) or set(d) != {"t", "h", "c"}:
            return False
        t = d["t"]
        if isinstance(t, bool) or not isinstance(t, (int, float)):
            return False
        return all(isinstance(d[k], str) and _HEX.match(d[k]) for k in ("h", "c"))

    def poll(self, now: float) -> list[Event]:
        if killswitch.is_killed(paths.flags_dir()):
            return []
        f = self._file()
        try:
            size = f.stat().st_size
            if size < self._offset:
                self._offset = 0
            with open(f, "rb") as fh:
                fh.seek(self._offset)
                data = fh.read()
        except FileNotFoundError:
            self.last_error = "no_spool"
            return []
        except OSError:
            self.last_error = "no_permission"
            return []
        end = data.rfind(b"\n")
        if end < 0:
            self.last_error = None
            return []
        complete = data[:end + 1]
        self._offset += len(complete)
        out: list[Event] = []
        for line in complete.split(b"\n"):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except Exception:
                self.dropped += 1
                continue
            if not self._valid(d):
                self.dropped += 1
                continue
            out.append(Event(
                t=float(d["t"]), app=self.tok.tok("app", "terminal"),
                action="EDIT", source=self.name,
                value=self.tok.tok("cmd_hash", d["h"]),
                shape=self.tok.tok("cmd_shape", d["c"])))
        if self._offset > MAX_BYTES:
            try:
                with open(f, "r+b") as fh:
                    fh.truncate(0)
                self._offset = 0
            except OSError:
                self.last_error = "no_permission"
                return out
        self.last_error = None
        return out
