import sqlite3
import time

import pytest

from friction_engine import collect_whatsapp as cw
from friction_engine import killswitch, paths
from friction_engine.collect_whatsapp import METADATA_SQL, WhatsAppCollector
from friction_engine.tokens import TOKEN_RE, Tokenizer

EPOCH = 978307200


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))
    return tmp_path


def make_db(path, rows):
    c = sqlite3.connect(path)
    c.execute("create table ZWACHATSESSION (Z_PK integer primary key, ZCONTACTJID text)")
    c.execute("create table ZWAMESSAGE (Z_PK integer primary key, ZISFROMME integer,"
              " ZMESSAGEDATE real, ZCHATSESSION integer, ZTEXT text)")
    c.execute("insert into ZWACHATSESSION values (1,'919800000001@s.whatsapp.net')")
    c.execute("insert into ZWACHATSESSION values (2,'123-456@g.us')")
    for pk, me, d, sess in rows:
        c.execute("insert into ZWAMESSAGE values (?,?,?,?,?)",
                  (pk, me, d, sess, "SECRET-MESSAGE"))
    c.commit()
    c.close()


def add(path, pk, me, d, sess):
    c = sqlite3.connect(path)
    c.execute("insert into ZWAMESSAGE values (?,?,?,?,?)", (pk, me, d, sess, "SECRET-MESSAGE"))
    c.commit()
    c.close()


class Tracer:
    def __init__(self, conn, log):
        self._c, self._log = conn, log

    def execute(self, sql, *a):
        self._log.append(sql)
        return self._c.execute(sql, *a)

    def close(self):
        self._c.close()


def test_sql_guard():
    s = METADATA_SQL
    assert "ZTEXT" not in s and "*" not in s
    for col in ("Z_PK", "ZISFROMME", "ZMESSAGEDATE", "ZCONTACTJID"):
        assert col in s
    allowed = {"m.Z_PK", "m.ZISFROMME", "m.ZMESSAGEDATE", "s.ZCONTACTJID",
               "m.ZCHATSESSION", "s.Z_PK"}
    import re
    used = set(re.findall(r"\b[ms]\.Z[A-Za-z_]+", s))
    assert used <= allowed
    assert s.strip().lower().startswith("select m.z_pk")


def test_only_metadata_sql_executed(home):
    db = home / "c.sqlite"
    make_db(db, [(1, 0, 100, 1), (2, 1, 200, 1)])
    log = []
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=db,
                            connection_wrapper=lambda c: Tracer(c, log))
    col.poll(time.time())
    add(db, 3, 0, 300, 1)
    col.poll(time.time())
    assert log and all(q == METADATA_SQL for q in log)


def test_new_only_and_secret_never_leaks(home):
    db = home / "c.sqlite"
    make_db(db, [(1, 0, 100, 1), (2, 1, 200, 1)])
    tk = Tokenizer(b"k")
    col = WhatsAppCollector(tk, db_path=db)
    assert col.poll(time.time()) == []  # history ignored
    add(db, 3, 1, 1000, 1)
    add(db, 4, 0, 2000, 2)
    evs = col.poll(time.time())
    assert [e.action for e in evs] == ["SEND", "RECEIVE"]
    assert evs[0].t == 1000 + EPOCH
    assert evs[0].source == "msg"
    for e in evs:
        e.validate()
        for v in e.to_dict().values():
            assert "SECRET-MESSAGE" not in str(v)
    assert all("SECRET-MESSAGE" not in r for r in tk.raw_strings())
    assert tk.lookup(evs[0].app) == "WhatsApp"
    assert evs[0].actor and TOKEN_RE.match(evs[0].actor)
    assert evs[0].object == tk.tok("thread", "919800000001@s.whatsapp.net")
    # group: no actor
    assert evs[1].actor is None and evs[1].object
    assert col.poll(time.time()) == []


def test_backfill(home):
    db = home / "c.sqlite"
    now = 10 * 86400 + EPOCH
    make_db(db, [(1, 0, 1 * 86400, 1), (2, 0, 9.5 * 86400, 1)])
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=db, backfill_days=2)
    evs = col.poll(now)
    assert len(evs) == 1


def test_paging(home):
    db = home / "c.sqlite"
    make_db(db, [])
    c = sqlite3.connect(db)
    c.executemany("insert into ZWAMESSAGE values (?,?,?,?,?)",
                  [(i, 0, i, 1, "x") for i in range(1, 4501)])
    c.commit(); c.close()
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=db)
    col.poll(time.time())
    assert col._last_pk == 4500


def test_read_only(home):
    db = home / "c.sqlite"
    make_db(db, [(1, 0, 1, 1)])
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=db)
    conn = col._open()
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("insert into ZWAMESSAGE values (9,0,1,1,'x')")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("create table x (a)")
    conn.close()


def test_missing_db(home):
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=home / "nope.sqlite")
    assert col.poll(1.0) == []
    assert col.last_error == "no_db"


def test_no_permission_and_bad_schema(home):
    bad = home / "bad.sqlite"
    bad.write_bytes(b"not a database at all" * 50)
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=bad)
    assert col.poll(1.0) == []
    assert col.last_error in ("read_failed", "no_permission")
    assert "bad.sqlite" not in col.last_error
    d = home / "locked.sqlite"
    make_db(d, [(1, 0, 1, 1)])
    d.chmod(0)
    try:
        col2 = WhatsAppCollector(Tokenizer(b"k"), db_path=d)
        assert col2.poll(1.0) == []
        assert col2.last_error in ("no_permission", "read_failed")
    finally:
        d.chmod(0o600)


def test_kill_switch(home):
    db = home / "c.sqlite"
    make_db(db, [(1, 0, 1, 1)])
    col = WhatsAppCollector(Tokenizer(b"k"), db_path=db)
    col.poll(1.0)
    add(db, 2, 0, 5, 1)
    killswitch.kill(paths.flags_dir(), "t")
    assert col.poll(1.0) == []
    killswitch.clear(paths.flags_dir())
    assert len(col.poll(1.0)) == 1
