import re
import time
from pathlib import Path

from friction_engine import allowlist
from friction_engine import detect_wait as dw
from friction_engine.events import Event

H = 3600.0
NOW = 1_000_000.0


def tok(n):
    return "tok_%012x" % n


APP, X, Y, O, P = tok(1), tok(2), tok(3), tok(4), tok(5)


def ev(t, action, **kw):
    kw.setdefault("app", APP)
    return Event(t=t, action=action, source="s", **kw)


def check(fs):
    for f in fs:
        allowlist.validate_payload(f.to_payload())


# open-loop ---------------------------------------------------------------
def test_open_loop_fires_four_hours_three_touches():
    t0 = NOW - 4 * H
    evs = [ev(t0, "SEND", actor=X, object=O),
           ev(t0 + H, "FOCUS", object=O, dwell=5),
           ev(t0 + 2 * H, "EDIT", object=O),
           ev(t0 + 3 * H, "SEND", actor=X, object=P)]
    fs = dw.detect_open_loop(evs, NOW)
    assert len(fs) == 1
    f = fs[0]
    assert f.counts["touches"] == 3 and abs(f.counts["gap_hours"] - 4) < 1e-6
    assert abs(f.score - 16) < 1e-6
    assert {X, O} <= set(f.tokens)
    check(fs)


def test_open_loop_closed_before_threshold_does_not_fire():
    t0 = NOW - 4 * H
    evs = [ev(t0, "SEND", actor=X, object=O),
           ev(t0 + 100, "FOCUS", object=O, dwell=5),
           ev(t0 + 200, "EDIT", object=O),
           ev(t0 + 300, "FOCUS", object=O, dwell=5),
           ev(t0 + 600, "RECEIVE", actor=X, object=O),
           ev(t0 + 900, "SEND", actor=X, object=O)]   # answered back
    assert dw.detect_open_loop(evs, NOW) == []


def test_open_loop_near_miss_short_gap_or_few_touches():
    short = [ev(NOW - 1500, "SEND", actor=X, object=O),
             ev(NOW - 1000, "FOCUS", object=O, dwell=5),
             ev(NOW - 800, "FOCUS", object=O, dwell=5),
             ev(NOW - 600, "FOCUS", object=O, dwell=5)]
    assert dw.detect_open_loop(short, NOW) == []
    few = [ev(NOW - 4 * H, "SEND", actor=X, object=O),
           ev(NOW - 2 * H, "FOCUS", object=O, dwell=5)]
    assert dw.detect_open_loop(few, NOW) == []


def test_open_loop_noise_unrelated_focus():
    evs = [ev(NOW - 4 * H, "SEND", actor=X, object=O)] + [
        ev(NOW - 3 * H + i, "FOCUS", object=P, dwell=5) for i in range(5)]
    assert dw.detect_open_loop(evs, NOW) == []


def test_open_loop_threshold_uses_p75_history():
    evs = []
    for k in range(3):                     # three past replies, 6 h each
        s = 10_000 + k * 100_000
        evs += [ev(s, "SEND", actor=X, object=tok(100 + k)),
                ev(s + 6 * H, "RECEIVE", actor=X, object=tok(100 + k))]
    t0 = NOW - 4 * H
    evs += [ev(t0, "SEND", actor=X, object=O),
            ev(t0 + H, "FOCUS", object=O, dwell=5),
            ev(t0 + 2 * H, "FOCUS", object=O, dwell=5)]
    assert dw.detect_open_loop(evs, NOW) == []    # 4 h < 6 h usual reply


def test_open_loop_actor_only_and_object_only_keys():
    t0 = NOW - 4 * H
    a = [ev(t0, "SEND", actor=X), ev(t0 + H, "FOCUS", object=X, dwell=3),
         ev(t0 + 2 * H, "SEND", actor=X)]
    assert len(dw.detect_open_loop(a, NOW)) == 1
    b = [ev(t0, "SEND", object=O), ev(t0 + H, "EDIT", object=O),
         ev(t0 + 2 * H, "FOCUS", object=O, dwell=3)]
    assert len(dw.detect_open_loop(b, NOW)) == 1


def test_open_loop_reversed_unanswered_incoming():
    t0 = NOW - 3 * H
    evs = [ev(t0, "RECEIVE", actor=Y, object=O),
           ev(t0 + H, "FOCUS", object=O, dwell=4),
           ev(t0 + 2 * H, "FOCUS", object=O, dwell=4)]
    fs = dw.detect_open_loop(evs, NOW)
    assert len(fs) == 1 and fs[0].counts["touches"] == 2
    check(fs)
    evs.append(ev(t0 + 2.5 * H, "SEND", actor=Y, object=O))
    assert dw.detect_open_loop(evs, NOW) == []


# poll-check --------------------------------------------------------------
def test_poll_check_fires():
    evs = [ev(NOW - 3000 + i * 600, "FOCUS", object=O, dwell=8)
           for i in range(6)]
    fs = dw.detect_poll_check(evs, NOW)
    assert len(fs) == 1
    assert fs[0].counts["visits"] == 6 and O in fs[0].tokens
    check(fs)


def test_poll_check_negative_long_dwell_noise():
    evs = [ev(NOW - 3000 + i * 600, "FOCUS", object=O, dwell=90)
           for i in range(6)]
    assert dw.detect_poll_check(evs, NOW) == []


def test_poll_check_near_miss():
    four = [ev(NOW - 3000 + i * 600, "FOCUS", object=O, dwell=8)
            for i in range(4)]
    assert dw.detect_poll_check(four, NOW) == []
    spread = [ev(NOW - 20000 + i * 4000, "FOCUS", object=O, dwell=8)
              for i in range(6)]            # 6 visits, never 5 in 60 min
    assert dw.detect_poll_check(spread, NOW) == []
    edited = [ev(NOW - 3000 + i * 600, "FOCUS", object=O, dwell=8)
              for i in range(6)]
    edited.insert(3, ev(NOW - 3000 + 1500, "EDIT", object=O))
    assert dw.detect_poll_check(edited, NOW) == []


# converge ----------------------------------------------------------------
def turns(n, start, step, actor=X, obj=O):
    return [ev(start + i * step, "SEND" if i % 2 == 0 else "RECEIVE",
               actor=actor, object=obj) for i in range(n)]


def test_converge_fires():
    t = NOW - 30 * H
    evs = turns(4, t, 3 * H)
    evs.append(ev(t + 9 * H + 3600, "CREATE", object=P))
    fs = dw.detect_converge(evs, NOW)
    assert len(fs) == 1 and fs[0].counts["runs"] == 4
    assert abs(fs[0].counts["span_hours"] - 9) < 1e-6
    check(fs)


def test_converge_negatives():
    t = NOW - 30 * H
    late = turns(4, t, 3 * H) + [ev(t + 9 * H + 3 * H, "CREATE", object=P)]
    assert dw.detect_converge(late, NOW) == []          # CREATE after 3 h
    two = turns(2, t, H) + [ev(t + 1.5 * H, "CREATE", object=P)]
    assert dw.detect_converge(two, NOW) == []
    wide = turns(3, t - 100 * H, 30 * H) + [
        ev(t - 100 * H + 60 * H + 600, "CREATE", object=P)]
    assert dw.detect_converge(wide, NOW) == []          # turns span 60 h


# shared ------------------------------------------------------------------
def test_no_banned_words():
    src = Path(dw.__file__).read_text().lower()
    banned = ["whatsapp", "linkedin", "email", "chat", "review", "github",
              "slack", "chrome", "safari", "gmail", "browser", "pull request",
              "figma", "notion", "jira", "outlook", "calendar"]
    assert [w for w in banned if w in src] == []
    assert not re.search(r"\.source\b", src)
    assert not re.search(r"\bpr\b", src)


def test_perf_100k_events():
    import random
    rnd = random.Random(1)
    toks = [tok(1000 + i) for i in range(300)]
    acts = ["FOCUS", "FOCUS", "EDIT", "SEND", "RECEIVE", "CREATE", "COPY"]
    evs = [ev(rnd.uniform(0, 30 * 86400), rnd.choice(acts),
              object=rnd.choice(toks), actor=rnd.choice(toks + [None]),
              dwell=rnd.uniform(1, 60)) for _ in range(100_000)]
    now = 30 * 86400
    t = time.time()
    for fn in (dw.detect_open_loop, dw.detect_poll_check, dw.detect_converge):
        fs = fn(evs, now)
        assert fs == sorted(fs, key=lambda f: f.score, reverse=True)
        check(fs)
    assert time.time() - t < 2.0
