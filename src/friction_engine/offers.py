"""Offer policy: what to tell the user, and how often.

Notification text is built only from the primitive name and bucketed counts.
Raw strings are shown only in the local audit view, never here.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

LIVE_PRIMITIVES = ("open-loop", "poll-check")
REPEAT_BLOCK_S = 7 * 86400
DIGEST_HOUR = 19
DIGEST_MAX = 3

_TEXT = {
    "open-loop": "You have waited about {gap_hours} h on something you handled {touches} times.",
    "poll-check": "You have waited about {gap_hours} h on something you checked {touches} times.",
    "repeat-sequence": "You repeated the same steps about {runs} times.",
    "carry": "You carried the same item between places about {repeats} times.",
    "re-type": "You typed the same thing about {repeats} times.",
    "re-query": "You asked the same question about {repeats} times.",
    "relocate": "You moved the same kind of item about {repeats} times.",
    "rebuild": "You rebuilt the same thing about {repeats} times.",
    "converge": "You gathered the same inputs about {touches} times.",
}


def _num(counts: dict, *keys) -> int:
    for k in keys:
        if k in counts:
            try:
                return int(counts[k])
            except (TypeError, ValueError):
                pass
    return 0


def offer_text(primitive: str, counts: dict) -> str:
    """Generic text. Only the primitive name and bucketed numbers go in."""
    tmpl = _TEXT.get(primitive, "A repeated pattern was found.")
    body = tmpl.format(
        gap_hours=_num(counts, "gap_hours", "span_hours"),
        touches=_num(counts, "touches", "visits", "repeats"),
        runs=_num(counts, "runs", "repeats"),
        repeats=_num(counts, "repeats", "runs", "touches"))
    return body + " Open the audit view?"


def offer_id(key: str) -> str:
    """Short stable id of a finding key. Hash only, no raw text."""
    return hashlib.sha256(key.encode()).hexdigest()[:8]


def with_id(text: str, key: str) -> str:
    return f"{text} Offer {offer_id(key)}"


def digest_text(n: int) -> str:
    return f"{n} repeated pattern{'s' if n != 1 else ''} noticed today. Open the audit view?"


def osascript_notify(text: str) -> None:
    """Local macOS notification. No network. Text is generic by construction."""
    safe = "".join(c for c in text if c.isalnum() or c in " .,?-")
    script = f'display notification "{safe}" with title "Friction engine"'
    try:
        subprocess.run(["osascript", "-e", script], check=False,
                       capture_output=True, timeout=10)
    except Exception:
        pass


class Offers:
    def __init__(self, data_dir, notify_fn=None, now_fn=time.time):
        self.path = Path(data_dir) / "offers.jsonl"
        self.notify = notify_fn or osascript_notify
        self.now = now_fn
        self._last: dict[str, float] = {}
        self._muted: set[str] = set()
        self._live_days: set[str] = set()
        self._queue: dict[str, dict] = {}
        self._digest_day: str | None = None
        self._load()

    @staticmethod
    def _day(t: float) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(t))

    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text().splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            key, st, t = r.get("key"), r.get("state"), r.get("t", 0)
            if st == "muted":
                self._muted.add(key)
                self._queue.pop(key, None)
                continue
            if st == "digest_sent":
                self._digest_day = self._day(t)
                continue
            if key is not None:
                self._last[key] = max(self._last.get(key, 0), t)
            if st == "live":
                self._live_days.add(self._day(t))
            if st == "queued":
                self._queue[key] = r
            elif st in ("digested", "live"):
                self._queue.pop(key, None)

    def _write(self, rec: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a") as f:
            f.write(json.dumps(rec) + "\n")

    def _rec(self, f, state: str, t: float) -> dict:
        p = f.to_payload()
        return {"t": t, "key": f.key, "primitive": f.primitive,
                "score": f.score, "payload": p, "state": state}

    def mute(self, key: str) -> None:
        self._muted.add(key)
        self._queue.pop(key, None)
        self._write({"t": self.now(), "key": key, "primitive": key.split(":")[0],
                     "score": 0, "payload": {}, "state": "muted"})

    def list_live(self) -> list[dict]:
        """Offers shown or queued and not muted: id and generic text only."""
        seen: dict[str, dict] = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("state") in ("live", "queued", "digested") and r.get("key"):
                    seen[r["key"]] = r
        return [{"id": offer_id(k),
                 "text": offer_text(r["primitive"], r.get("payload", {}).get("counts", {}))}
                for k, r in seen.items() if k not in self._muted]

    def mute_id(self, oid: str) -> bool:
        """Mute the finding key behind an offer id. False if no such offer."""
        for k in self._keys():
            if offer_id(k) == oid:
                self.mute(k)
                return True
        return False

    def _keys(self) -> set[str]:
        keys: set[str] = set()
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                try:
                    k = json.loads(line).get("key")
                except ValueError:
                    continue
                if k:
                    keys.add(k)
        return keys

    def handle(self, findings) -> None:
        now = self.now()
        day = self._day(now)
        for f in sorted(findings, key=lambda x: -x.score):
            k = f.key
            if k in self._muted:
                continue
            if now - self._last.get(k, -1e18) < REPEAT_BLOCK_S:
                continue
            self._last[k] = now
            if f.primitive in LIVE_PRIMITIVES and day not in self._live_days:
                self._live_days.add(day)
                rec = self._rec(f, "live", now)
                self._write(rec)
                self._safe_notify(with_id(
                    offer_text(f.primitive, rec["payload"]["counts"]), k))
            else:
                rec = self._rec(f, "queued", now)
                self._queue[k] = rec
                self._write(rec)
        self.tick()

    def tick(self) -> None:
        """Send the evening digest once per day, from 19:00 local."""
        now = self.now()
        day = self._day(now)
        if time.localtime(now).tm_hour < DIGEST_HOUR or self._digest_day == day:
            return
        if not self._queue:
            return
        items = sorted(self._queue.values(), key=lambda r: -r["score"])[:DIGEST_MAX]
        for r in items:
            self._write({**r, "t": now, "state": "digested"})
            self._queue.pop(r["key"], None)
        self._write({"t": now, "key": "", "primitive": "", "score": 0,
                     "payload": {}, "state": "digest_sent"})
        self._digest_day = day
        self._safe_notify(digest_text(len(items)))

    def _safe_notify(self, text: str) -> None:
        try:
            self.notify(text)
        except Exception:
            pass
