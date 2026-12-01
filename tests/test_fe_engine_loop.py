import os
from friction_engine import engine, killswitch
from friction_engine.events import Event


class FakeStore:
    def __init__(self):
        self.ev = []
        self.since = []

    def append(self, e):
        self.ev.append(e)

    def events(self, since=float("-inf"), until=float("inf")):
        self.since.append(since)
        return list(self.ev)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Col:
    def __init__(self, fail=False, kill_at=None, flags=None):
        self.fail, self.n, self.kill_at, self.flags = fail, 0, kill_at, flags

    def poll(self, now):
        self.n += 1
        if self.fail:
            raise RuntimeError("boom")
        if self.kill_at == self.n:
            killswitch.kill(self.flags, "t")
        return [Event(t=now, app="tok_" + "a" * 12, action="FOCUS", source="focus")]


def test_kill_stops_within_one_tick(tmp_path):
    c = Clock()
    col = Col(kill_at=2, flags=tmp_path)
    r = engine.run([col], {}, store=FakeStore(), flags_dir=tmp_path,
                   now_fn=c.now, sleep_fn=c.sleep, max_ticks=50)
    assert r == "killed" and col.n == 2


def test_preset_kill_polls_nothing(tmp_path):
    killswitch.kill(tmp_path, "x")
    col = Col()
    c = Clock()
    assert engine.run([col], {}, store=FakeStore(), flags_dir=tmp_path,
                      now_fn=c.now, sleep_fn=c.sleep, max_ticks=5) == "killed"
    assert col.n == 0


def test_failing_collector_does_not_stop_others(tmp_path):
    c, st, good = Clock(), FakeStore(), Col()
    engine.run([Col(fail=True), good], {}, store=st, flags_dir=tmp_path,
               now_fn=c.now, sleep_fn=c.sleep, max_ticks=3)
    assert good.n == 3 and len(st.ev) == 3


def test_detectors_run_on_schedule_and_feed_offers(tmp_path):
    c, st = Clock(), FakeStore()
    calls = []

    def det(events, now):
        calls.append((len(events), now))
        return ["F"]

    def bad(events, now):
        raise ValueError

    class Off:
        got = []

        def handle(self, f):
            self.got.append(f)

    o = Off()
    engine.run([Col()], {"bad": bad, "ok": det}, store=st, flags_dir=tmp_path,
               now_fn=c.now, sleep_fn=c.sleep, poll_s=5, detect_every_s=20,
               window_days=14, max_ticks=10, offers=o)
    assert 2 <= len(calls) <= 3
    assert o.got and o.got[0] == ["F"]
    assert all(s >= 1000 + 20 - 14 * 86400 for s in st.since)


def test_rss_log_numbers_only(tmp_path):
    c, st = Clock(), FakeStore()
    log = tmp_path / "engine.log"
    engine.run([Col()], {}, store=st, flags_dir=tmp_path, now_fn=c.now,
               sleep_fn=c.sleep, poll_s=1000, max_ticks=5, log_path=log,
               rss_every_s=1500)
    lines = log.read_text().split()
    assert lines and all("rss_mb=" in x or x.isdigit() for x in lines)


def test_build_default_with_fakes(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path))

    class T:
        def tok(self, k, r):
            return "tok_" + "0" * 12
    cols, dets = engine.build_default(T(), spool_dir=tmp_path)
    assert {c.name for c in cols} == {"focus", "browser", "clip", "files",
                                      "codehost", "msg", "shell"}
