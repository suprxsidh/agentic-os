import random
import re
import time
from pathlib import Path

from friction_engine import detect_seq
from friction_engine.allowlist import validate_payload
from friction_engine.detect_seq import detect_rebuild, detect_repeat_sequence
from friction_engine.events import Event

DAY = 86400.0
T0 = 1_700_000_000.0 - (1_700_000_000.0 % DAY)  # a UTC midnight


def tok(n: int) -> str:
    return "tok_%012x" % n


A, B, C, D = tok(1), tok(2), tok(3), tok(4)
SH = [tok(100 + i) for i in range(4)]


def seq_stream(days, runs_per_day, n_objects=50, vary=True, step_s=5.0):
    evs = []
    for d in range(days):
        t = T0 + d * DAY + 3600
        for r in range(runs_per_day):
            o = tok(1000 + (r % n_objects if vary else 0))
            evs.append(Event(t, A, "FOCUS", "x", object=o, shape=SH[0], dwell=step_s))
            evs.append(Event(t + step_s, B, "COPY", "x", object=o, shape=SH[1], dwell=step_s))
            evs.append(Event(t + 2 * step_s, C, "EDIT", "x", object=o, shape=SH[2], dwell=step_s))
            evs.append(Event(t + 3 * step_s, D, "SEND", "x", object=o, shape=SH[3], dwell=step_s))
            t += 4 * step_s + 20
    return evs


def check(fs):
    for f in fs:
        validate_payload(f.to_payload())


# ---- repeat-sequence
def test_seq_fires_200_runs_one_day():
    fs = detect_repeat_sequence(seq_stream(1, 200), T0 + DAY)
    assert len(fs) == 1
    f = fs[0]
    assert f.primitive == "repeat-sequence"
    assert f.counts["runs"] == 200 and f.counts["days"] == 1
    assert {A, B, C, D, SH[0]} <= set(f.tokens)
    assert f.score > 0
    check(fs)


def test_seq_fires_10_runs_three_days():
    fs = detect_repeat_sequence(seq_stream(3, 10), T0 + 3 * DAY)
    assert len(fs) == 1 and fs[0].counts["days"] == 3
    check(fs)


def test_seq_negative_same_object():
    assert detect_repeat_sequence(seq_stream(1, 200, vary=False), T0) == []


def test_seq_negative_near_miss():
    assert detect_repeat_sequence(seq_stream(1, 29), T0) == []
    assert detect_repeat_sequence(seq_stream(2, 20), T0) == []
    assert detect_repeat_sequence(seq_stream(3, 9), T0) == []


def test_seq_negative_varied_work_and_pure_switching():
    rnd = random.Random(3)
    acts = ["FOCUS", "EDIT", "COPY", "SEND"]
    evs = [Event(T0 + i * 30.0, tok(rnd.randrange(1, 9)), rnd.choice(acts), "x",
                 object=tok(rnd.randrange(500, 600)), shape=tok(rnd.randrange(100, 106)),
                 dwell=10.0) for i in range(2000)]
    assert detect_repeat_sequence(evs, T0) == []
    # only app switching, no shape: weak signal
    sw = []
    for r in range(300):
        for k, a in enumerate((A, B, C)):
            sw.append(Event(T0 + r * 60 + k * 10, a, "FOCUS", "x", object=tok(2000 + r)))
    assert detect_repeat_sequence(sw, T0) == []


def test_seq_longest_wins_and_no_subsequence():
    evs = []
    t = T0
    for r in range(60):
        for k in range(6):
            evs.append(Event(t, tok(k + 1), "EDIT", "x", object=tok(900 + r),
                             shape=tok(300 + k), dwell=2.0))
            t += 3
        t += 100
    fs = detect_repeat_sequence(evs, T0)
    assert len(fs) == 1 and fs[0].counts["runs"] == 60
    assert len(fs[0].actions) == 1


def test_seq_perf():
    rnd = random.Random(1)
    evs = [Event(T0 + i * 25.0, tok(rnd.randrange(1, 12)), rnd.choice(["FOCUS", "EDIT", "COPY"]),
                 "x", object=tok(rnd.randrange(1, 4000)), shape=tok(rnd.randrange(100, 108)),
                 dwell=5.0) for i in range(100_000)]
    t = time.perf_counter()
    detect_repeat_sequence(evs, T0)
    assert time.perf_counter() - t < 2.0


# ---- rebuild
O1, O2, O3 = tok(501), tok(502), tok(503)


def rebuild_day(d, with_edit_first=False, long_focus=True):
    base = T0 + d * DAY + 9 * 3600
    evs = []
    f = 700.0 if long_focus else 100.0
    evs.append(Event(base, A, "FOCUS", "x", object=O1, dwell=f))
    evs.append(Event(base + f, A, "FOCUS", "x", object=O2, dwell=f))
    ret = base + 2 * f + 600  # away 10 min
    if with_edit_first:
        evs.append(Event(ret, A, "EDIT", "x", object=O1))
    evs.append(Event(ret + 1, A, "FOCUS", "x", object=O1, dwell=20))
    evs.append(Event(ret + 21, A, "FOCUS", "x", object=O2, dwell=20))
    evs.append(Event(ret + 41, A, "FOCUS", "x", object=O1, dwell=20))
    evs.append(Event(ret + 70, A, "EDIT", "x", object=O1))
    return evs


def test_rebuild_fires():
    evs = [e for d in range(3) for e in rebuild_day(d)]
    fs = detect_rebuild(evs, T0 + 5 * DAY)
    assert len(fs) == 1
    assert fs[0].counts["repeats"] == 3 and fs[0].counts["minutes"] >= 3
    assert {O1, O2} <= set(fs[0].tokens)
    check(fs)


def test_rebuild_negatives():
    # only 2 in a week
    assert detect_rebuild([e for d in range(2) for e in rebuild_day(d)], T0) == []
    # spread over more than 7 days
    assert detect_rebuild([e for d in (0, 5, 10) for e in rebuild_day(d)], T0) == []
    # edit comes first
    assert detect_rebuild([e for d in range(4) for e in rebuild_day(d, True)], T0) == []
    # too little focus time
    assert detect_rebuild([e for d in range(4) for e in rebuild_day(d, False, False)], T0) == []


def test_rebuild_normal_noise():
    rnd = random.Random(5)
    evs = []
    t = T0
    for _ in range(3000):
        evs.append(Event(t, A, rnd.choice(["FOCUS", "EDIT"]), "x",
                         object=tok(rnd.randrange(1, 400)), dwell=rnd.uniform(5, 60)))
        t += rnd.uniform(5, 700)
    assert detect_rebuild(evs, T0) == []


def test_rebuild_perf():
    rnd = random.Random(2)
    evs = []
    t = T0
    for _ in range(100_000):
        evs.append(Event(t, A, rnd.choice(["FOCUS", "FOCUS", "EDIT"]), "x",
                         object=tok(rnd.randrange(1, 30)), dwell=rnd.uniform(5, 200)))
        t += rnd.uniform(5, 900)
    s = time.perf_counter()
    detect_rebuild(evs, T0)
    assert time.perf_counter() - s < 2.0


def test_no_domain_words():
    src = Path(detect_seq.__file__).read_text().lower()
    banned = ["chrome", "safari", "slack", "whatsapp", "linkedin", "email", "gmail",
              "github", "chat", "review", "pull request", "vscode", "terminal",
              "browser", "clipboard", "message", "person", "website"]
    hits = [w for w in banned if re.search(r"\b" + re.escape(w), src)]
    assert hits == []
