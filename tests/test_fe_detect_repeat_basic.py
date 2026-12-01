import re
import time
import tracemalloc
from pathlib import Path

from friction_engine import allowlist
from friction_engine.detect_repeat import (detect_carry, detect_re_query,
                                           detect_re_type, detect_relocate)
from friction_engine.events import Event

NOW = 1_800_000_000.0
DAY = 86400.0


def tok(n):
    return "tok_%012x" % n


def ev(t, action, app=1, **kw):
    for k in ("object", "shape", "value", "actor"):
        if k in kw:
            kw[k] = tok(kw[k])
    return Event(t=t, app=tok(app), action=action, source="x", **kw)


def ok(fs):
    for f in fs:
        allowlist.validate_payload(f.to_payload())


# carry
def carry_stream(n, day_start, a=1, b=2, gap=5.0):
    out = []
    for i in range(n):
        t = day_start + i * 300
        out += [ev(t, "COPY", a, value=i), ev(t + gap, "FOCUS", b, object=9)]
    return out


def test_carry_fires():
    fs = detect_carry(carry_stream(12, NOW - 3600), NOW)
    assert len(fs) == 1
    f = fs[0]
    assert f.tokens == (tok(1), tok(2)) and f.counts["runs"] == 12 and f.counts["days"] == 1
    assert f.score == 12 * 5.0
    ok(fs)


def test_carry_neg_noise():
    evs = [ev(NOW - i * 50, "FOCUS", 1 + i % 3, object=i) for i in range(200)]
    assert detect_carry(evs, NOW) == []


def test_carry_neg_under_threshold_and_slow():
    assert detect_carry(carry_stream(9, NOW - 3600), NOW) == []
    assert detect_carry(carry_stream(12, NOW - 3600, gap=200.0), NOW) == []
    # same app, or spread over days (5 per day)
    assert detect_carry(carry_stream(12, NOW - 3600, b=1), NOW) == []
    spread = carry_stream(5, NOW - 3600) + carry_stream(5, NOW - 3600 - 2 * DAY)
    assert detect_carry(spread, NOW) == []


# re-type
def test_re_type_fires():
    evs = [ev(NOW - i * DAY, "EDIT", 1, object=10 + i, value=5) for i in range(3)]
    fs = detect_re_type(evs, NOW)
    assert len(fs) == 1 and fs[0].counts == {"repeats": 3} and fs[0].score == 30
    ok(fs)


def test_re_type_neg_noise():
    evs = [ev(NOW - i * 100, "EDIT", 1, object=i, value=i) for i in range(50)]
    assert detect_re_type(evs, NOW) == []


def test_re_type_neg_near_miss():
    two = [ev(NOW - i * DAY, "EDIT", 1, object=10 + i, value=5) for i in range(2)]
    same_obj = [ev(NOW - i * DAY, "EDIT", 1, object=10, value=5) for i in range(4)]
    old = [ev(NOW - (20 + i) * DAY, "EDIT", 1, object=10 + i, value=5) for i in range(4)]
    assert detect_re_type(two, NOW) == []
    assert detect_re_type(same_obj, NOW) == []
    assert detect_re_type(old, NOW) == []


# re-query
def test_re_query_fires_query_and_command():
    q = [ev(NOW - i * DAY, "QUERY", 1, value=7, dwell=120.0) for i in range(3)]
    c = [ev(NOW - i * DAY, "EDIT", 3, value=8, shape=4) for i in range(4)]
    fs = detect_re_query(q + c, NOW)
    assert len(fs) == 2
    top = fs[0]
    assert top.score >= fs[1].score
    byv = {f.tokens[0]: f for f in fs}
    assert byv[tok(7)].counts == {"repeats": 3, "minutes": 6}
    assert byv[tok(7)].score == 18
    assert byv[tok(8)].score == 4  # floor of 1 minute
    ok(fs)


def test_re_query_neg_noise():
    evs = [ev(NOW - i * 100, "QUERY", 1, value=i, dwell=10.0) for i in range(60)]
    assert detect_re_query(evs, NOW) == []


def test_re_query_neg_near_miss():
    two = [ev(NOW - i * DAY, "QUERY", 1, value=7) for i in range(2)]
    old = [ev(NOW - (15 + i) * DAY, "QUERY", 1, value=7) for i in range(5)]
    edit_with_obj = [ev(NOW - i * DAY, "EDIT", 1, object=2, value=8, shape=4) for i in range(5)]
    assert detect_re_query(two + old + edit_with_obj, NOW) == []


# relocate
def reloc(n, s=1, d=2, lat=120.0, base=NOW - 3 * DAY):
    out = []
    for i in range(n):
        t = base + i * DAY / 2
        out += [ev(t, "CREATE", 1, object=100 + i, shape=s),
                ev(t + lat, "MOVE", 1, object=100 + i, shape=s, value=d)]
    return out


def test_relocate_fires():
    fs = detect_relocate(reloc(3), NOW)
    assert len(fs) == 1
    f = fs[0]
    assert f.tokens == (tok(1), tok(2)) and f.counts["repeats"] == 3
    assert abs(f.score - 6.0) < 1e-9
    ok(fs)


def test_relocate_neg_noise():
    evs = [ev(NOW - i * 100, "CREATE", 1, object=i, shape=i % 5) for i in range(40)]
    assert detect_relocate(evs, NOW) == []


def test_relocate_neg_near_miss():
    assert detect_relocate(reloc(2), NOW) == []
    assert detect_relocate(reloc(5, lat=700.0), NOW) == []
    mixed = reloc(2) + reloc(1, d=3, base=NOW - DAY)
    assert detect_relocate(mixed, NOW) == []


def test_no_banned_words():
    src = (Path(__file__).parent.parent / "src/friction_engine/detect_repeat.py").read_text().lower()
    banned = ["chrome", "safari", "firefox", "terminal", "slack", "whatsapp", "linkedin",
              "email", "gmail", "chat", "review", "github", "figma", "excel", "pdf",
              "browser", "clipboard", "paste", "pull request", "person", "website"]
    hits = [w for w in banned if re.search(r"\b" + re.escape(w) + r"\b", src)]
    assert hits == []
    assert ".source" not in src


def test_perf():
    evs = []
    for i in range(100_000):
        evs.append(Event(t=NOW - (i * 25.9), app=tok(i % 7), action=("FOCUS", "COPY", "EDIT", "QUERY", "CREATE", "MOVE")[i % 6],
                         source="x", object=tok(i % 500), shape=tok(i % 11), value=tok(i % 300), dwell=5.0))
    tracemalloc.start()
    t0 = time.time()
    for fn in (detect_carry, detect_re_type, detect_re_query, detect_relocate):
        fn(evs, NOW)
    dt = time.time() - t0
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert dt < 2.0
    assert peak < 200e6
