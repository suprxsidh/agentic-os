"""WhatsApp metadata collector. Reads who and when only. Never reads message text."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import killswitch, paths
from .events import Event

DEFAULT_DB = (Path.home() / "Library" / "Group Containers"
              / "group.net.whatsapp.WhatsApp.shared" / "ChatStorage.sqlite")

# The ONLY SQL this module runs. No message text, no other columns.
METADATA_SQL = (
    "select m.Z_PK, m.ZISFROMME, m.ZMESSAGEDATE, s.ZCONTACTJID "
    "from ZWAMESSAGE m join ZWACHATSESSION s on m.ZCHATSESSION = s.Z_PK "
    "where m.Z_PK > ? order by m.Z_PK limit 2000"
)
_PAGE = 2000
_CORE_DATA_EPOCH = 978307200  # 2001-01-01 UTC in unix seconds


class WhatsAppCollector:
    name = "msg"

    def __init__(self, tok, db_path=None, backfill_days: float = 0,
                 connection_wrapper=None):
        self.tok = tok
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB
        self.backfill_days = backfill_days
        self._wrap = connection_wrapper
        self._last_pk: int | None = None
        self.last_error: str | None = None

    def _open(self):
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        return self._wrap(conn) if self._wrap else conn

    def _rows(self, conn, after: int):
        while True:
            rows = conn.execute(METADATA_SQL, (after,)).fetchall()
            for r in rows:
                yield r
            if len(rows) < _PAGE:
                return
            after = rows[-1][0]

    def _event(self, row):
        pk, from_me, mdate, jid = row
        if not isinstance(jid, str) or mdate is None:
            return None
        t = float(mdate) + _CORE_DATA_EPOCH
        obj = self.tok.tok("thread", jid)
        actor = None if jid.endswith("@g.us") else self.tok.tok("person", jid)
        return Event(t=t, app=self.tok.tok("app", "WhatsApp"),
                     action="SEND" if from_me else "RECEIVE",
                     source=self.name, object=obj, actor=actor)

    def poll(self, now: float) -> list[Event]:
        if killswitch.is_killed(paths.flags_dir()):
            return []
        if not self.db_path.exists():
            self.last_error = "no_db"
            return []
        try:
            conn = self._open()
        except Exception:
            self.last_error = "no_permission"
            return []
        out: list[Event] = []
        try:
            first = self._last_pk is None
            after = self._last_pk or 0
            cutoff = now - self.backfill_days * 86400
            max_pk = after
            for row in self._rows(conn, after):
                max_pk = max(max_pk, row[0])
                if first:
                    if self.backfill_days <= 0:
                        continue
                    if row[2] is None or float(row[2]) + _CORE_DATA_EPOCH < cutoff:
                        continue
                ev = self._event(row)
                if ev is not None:
                    out.append(ev)
            self._last_pk = max_pk
            self.last_error = None
        except Exception:
            self.last_error = "read_failed"
            return []
        finally:
            try:
                conn.close()
            except Exception:
                pass
        return out
