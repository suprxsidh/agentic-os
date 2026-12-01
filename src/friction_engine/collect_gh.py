"""Code-review collector. Reads snapshots written by fetch_gh (no network here)."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import killswitch, paths
from .events import Event

_NUM = re.compile(r"^gh-(\d+)\.json$")


def _ts(s) -> float | None:
    if not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class GhCollector:
    name = "codehost"

    def __init__(self, tok, spool_dir=None, **opts):
        self.tok = tok
        self.spool = Path(spool_dir) if spool_dir else None
        self.last_error: str | None = None
        self._prev: dict | None = None
        self._seen_file: str | None = None

    def _newest(self):
        spool = self.spool or paths.spool_dir()
        snaps = []
        for p in spool.glob("gh-*.json"):
            m = _NUM.match(p.name)
            if m:
                snaps.append((int(m.group(1)), p))
        snaps.sort()
        return snaps

    def poll(self, now: float) -> list[Event]:
        self.last_error = None
        try:
            if killswitch.is_killed(paths.flags_dir()):
                return []
            snaps = self._newest()
            if not snaps:
                self.last_error = "no_snapshot"
                return []
            newest = snaps[-1][1]
            if newest.name == self._seen_file:
                return []
            try:
                cur = json.loads(newest.read_text())
                prs = {f"{p['repo']}#{p['number']}": p for p in cur["prs"]}
                me = cur.get("me") or ""
                fetched = float(cur.get("fetched", now))
            except (OSError, ValueError, KeyError, TypeError):
                self.last_error = "bad_snapshot"
                return []
            events = self._diff(prs, me, fetched)
            self._prev = prs
            self._seen_file = newest.name
            for _, old in snaps[:-1]:
                try:
                    old.unlink()
                except OSError:
                    pass
            return events
        except OSError:
            self.last_error = "no_file"
            return []

    def _ev(self, t, action, key, login, app):
        return Event(t=t, app=app, action=action, source=self.name,
                     object=self.tok.tok("item", key),
                     actor=self.tok.tok("person", login) if login else None)

    def _diff(self, prs, me, fetched):
        app = self.tok.tok("app", "code-host")
        first = self._prev is None
        prev = self._prev or {}
        out: list[Event] = []
        for key, p in prs.items():
            old = prev.get(key)
            quiet = True
            old_req = set(old["requested"]) if old else set()
            for login in p.get("requested", []):
                if login not in old_req:
                    out.append(self._ev(fetched, "SEND", key, login, app))
                    quiet = False
            if first or old is None:
                continue
            old_rev = {(r["login"], r["submitted_at"]) for r in old.get("reviews", [])}
            for r in p.get("reviews", []):
                t = _ts(r.get("submitted_at"))
                if (r["login"], r["submitted_at"]) in old_rev or r["login"] == me or t is None:
                    continue
                out.append(self._ev(t, "RECEIVE", key, r["login"], app))
                quiet = False
            old_c = {(c["login"], c["at"]) for c in old.get("comments", [])}
            for c in p.get("comments", []):
                t = _ts(c.get("at"))
                if (c["login"], c["at"]) in old_c or c["login"] == me or t is None:
                    continue
                out.append(self._ev(t, "RECEIVE", key, c["login"], app))
                quiet = False
            new_u, old_u = _ts(p.get("updated_at")), _ts(old.get("updated_at"))
            if quiet and new_u and old_u and new_u > old_u:
                out.append(self._ev(new_u, "EDIT", key, None, app))
        return out
