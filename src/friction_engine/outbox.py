"""Outbox: payloads wait here for hand approval before anything may leave."""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from pathlib import Path

from .allowlist import PayloadRejected, validate_payload
from .leakscan import Leak, assert_clean

log = logging.getLogger(__name__)
STATES = ("pending", "approved", "blocked")
AUTO_MIN_APPROVED = 20


class Outbox:
    def __init__(self, dir, raw_strings_fn, is_killed_fn):
        self.dir = Path(dir)
        self.raw_strings_fn = raw_strings_fn
        self.is_killed_fn = is_killed_fn
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.dir, 0o700)
        for s in STATES:
            p = self.dir / s
            p.mkdir(exist_ok=True, mode=0o700)
            os.chmod(p, 0o700)

    def _audit(self, id_, state, reason):
        line = json.dumps({"t": time.time(), "id": id_, "state": state, "reason": reason})
        p = self.dir / "audit.jsonl"
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(line + "\n")
        os.chmod(p, 0o600)

    def _write(self, state, id_, rec):
        p = self.dir / state / f"{id_}.json"
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(rec, f, sort_keys=True)
        os.chmod(p, 0o600)

    def _move(self, id_, src, dst, reason):
        sp = self.dir / src / f"{id_}.json"
        if not sp.exists():
            raise KeyError(f"no {src} item {id_}")
        rec = json.loads(sp.read_text())
        rec["reason"] = reason
        self._write(dst, id_, rec)
        sp.unlink()
        self._audit(id_, dst, reason)

    def stats(self) -> dict:
        return {s: len(list((self.dir / s).glob("*.json"))) for s in STATES}

    def auto_ok(self) -> bool:
        st = self.stats()
        return st["approved"] >= AUTO_MIN_APPROVED and st["blocked"] == 0

    def propose(self, payload):
        if self.is_killed_fn():
            log.warning("outbox: propose refused, kill switch is on")
            return None
        id_ = uuid.uuid4().hex
        reason = None
        try:
            text = json.dumps(payload, sort_keys=True)
            validate_payload(payload)
            assert_clean(text, self.raw_strings_fn())
        except PayloadRejected as e:
            reason = f"schema: {e.reason}"
        except Leak as e:
            reason = "leak: " + "; ".join(e.findings)
        except (TypeError, ValueError):
            reason = "schema: payload not serializable"
        rec = {"id": id_, "created": time.time(), "reason": reason}
        if reason is not None:
            # never store a rejected payload: it may hold the leaked value
            rec["payload"] = {}
            self._write("blocked", id_, rec)
            self._audit(id_, "blocked", reason)
            return id_
        rec["payload"] = payload
        state = "approved" if self.auto_ok() else "pending"
        self._write(state, id_, rec)
        self._audit(id_, state, "auto" if state == "approved" else None)
        return id_

    def approve(self, id_):
        self._move(id_, "pending", "approved", "hand approved")

    def block(self, id_, reason):
        self._move(id_, "pending", "blocked", reason)
