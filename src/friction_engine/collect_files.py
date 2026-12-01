"""File collector. Tracks inode -> path in watched roots; emits CREATE/MOVE.

The first poll only builds the map and emits nothing. Needs Full Disk Access
(or per-folder access) for ~/Downloads, ~/Desktop, ~/Documents.
Event app is the fixed token for the label "files" (Event requires a token).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import killswitch, paths
from .events import Event

MAX_FILES = 20000
_DIGITS = re.compile(r"\d+")


def dir_shape(parent: str) -> str:
    return _DIGITS.sub("{N}", parent)


class FileCollector:
    name = "files"

    def __init__(self, tok, roots=None, depth: int = 2, exclude=None,
                 max_files: int = MAX_FILES, **opts):
        self.tok = tok
        home = Path.home()
        self.roots = [Path(r) for r in (roots if roots is not None else
                      [home / "Downloads", home / "Desktop", home / "Documents"])]
        self.depth = depth
        self.exclude = [str(Path(e)) for e in (exclude if exclude is not None
                        else [home / "brain"])]
        self.max_files = max_files
        self._map = None          # (dev, ino) -> (path, birth)
        self._stopped = False
        self.last_error = None

    def _excluded(self, p: str) -> bool:
        return any(p == e or p.startswith(e + os.sep) for e in self.exclude)

    def _scan(self):
        found = {}
        for root in self.roots:
            stack = [(str(root), 1)]
            while stack:
                d, lvl = stack.pop()
                try:
                    it = os.scandir(d)
                except OSError:
                    continue
                with it:
                    for e in it:
                        name = e.name
                        if name.startswith(".") or name == ".git":
                            continue
                        p = e.path
                        if self._excluded(p):
                            continue
                        try:
                            if e.is_symlink():
                                continue
                            if e.is_dir(follow_symlinks=False):
                                if lvl < self.depth:
                                    stack.append((p, lvl + 1))
                                continue
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        birth = getattr(st, "st_birthtime", None)
                        found[(st.st_dev, st.st_ino)] = (p, birth)
                        if len(found) > self.max_files:
                            return None
        return found

    def poll(self, now: float) -> list[Event]:
        try:
            if killswitch.is_killed(paths.flags_dir()) or self._stopped:
                return []
            found = self._scan()
            if found is None:
                self._stopped = True
                self.last_error = "too_many_files"
                return []
            old, self._map = self._map, found
            self.last_error = None
            if old is None:
                return []
            app = self.tok.tok("app", "files")
            out = []
            for key, (path, birth) in found.items():
                prev = old.get(key)
                if prev is not None and prev[1] != birth:
                    prev = None  # inode reused by a new file
                shape = self.tok.tok("dir_shape", dir_shape(os.path.dirname(path)))
                if prev is None:
                    out.append(Event(t=now, app=app, action="CREATE",
                                     source=self.name,
                                     object=self.tok.tok("path", path),
                                     shape=shape))
                elif prev[0] != path:
                    src = self.tok.tok("dir_shape", dir_shape(os.path.dirname(prev[0])))
                    out.append(Event(t=now, app=app, action="MOVE",
                                     source=self.name,
                                     object=self.tok.tok("path", path),
                                     shape=src, value=shape))
            return out
        except Exception:
            self.last_error = "files_error"
            return []
