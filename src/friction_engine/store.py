"""Encrypted SQLite store.

Only the event time `t` is stored in plain (needed for range queries).
Everything else, and every token->raw mapping, is a SecretBox ciphertext.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import nacl.secret

from .events import Event


class Store:
    def __init__(self, path: Path, box_key: bytes):
        self.path = Path(path)
        self._box = nacl.secret.SecretBox(box_key)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        os.chmod(self.path, 0o600)
        self._db = sqlite3.connect(self.path)
        self._db.execute("CREATE TABLE IF NOT EXISTS events("
                         "id INTEGER PRIMARY KEY, t REAL, ct BLOB)")
        self._db.execute("CREATE TABLE IF NOT EXISTS tokens("
                         "tok TEXT PRIMARY KEY, ct BLOB)")
        self._db.execute("CREATE INDEX IF NOT EXISTS ev_t ON events(t)")
        self._db.commit()

    def _enc(self, obj) -> bytes:
        return bytes(self._box.encrypt(json.dumps(obj).encode()))

    def _dec(self, ct: bytes):
        return json.loads(self._box.decrypt(bytes(ct)))

    def append(self, event: Event) -> None:
        event.validate()
        self._db.execute("INSERT INTO events(t, ct) VALUES(?, ?)",
                         (event.t, self._enc(event.to_dict())))
        self._db.commit()

    def events(self, since: float = float("-inf"),
               until: float = float("inf")) -> list[Event]:
        rows = self._db.execute(
            "SELECT ct FROM events WHERE t >= ? AND t <= ? ORDER BY t, id",
            (since, until)).fetchall()
        return [Event.from_dict(self._dec(r[0])) for r in rows]

    def put_token(self, tok: str, kind: str, raw: str) -> None:
        self._db.execute("INSERT OR REPLACE INTO tokens(tok, ct) VALUES(?, ?)",
                         (tok, self._enc([kind, raw])))
        self._db.commit()

    def load_tokens(self) -> dict:
        out = {}
        for tok, ct in self._db.execute("SELECT tok, ct FROM tokens"):
            kind, raw = self._dec(ct)
            out[tok] = (kind, raw)
        return out

    def close(self) -> None:
        self._db.close()
