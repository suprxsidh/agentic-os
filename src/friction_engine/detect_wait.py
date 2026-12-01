"""Detectors for waiting patterns: open-loop, poll-check, converge.

Pure functions over token events. No I/O, no clock reads: `now` is a
parameter. Rules speak only about actions, tokens and times.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right

from friction_engine.events import Event
from friction_engine.findings import Finding

_H = 3600.0


def _live(events, now):
    return sorted((e for e in events if e.t <= now), key=lambda e: e.t)


def _p75(vals):
    s = sorted(vals)
    return s[min(len(s) - 1, int(0.75 * (len(s) - 1) + 0.5))]


def _push(d, key, val):
    d.setdefault(key, []).append(val)


def _toks(*vals):
    return tuple(dict.fromkeys(v for v in vals if v))


def _dedupe(found):
    best = {}
    for f in found:
        old = best.get(f.key)
        if old is None or f.score > old.score:
            best[f.key] = f
    return sorted(best.values(), key=lambda f: f.score, reverse=True)


# ---------------------------------------------------------------- open-loop

def detect_open_loop(events, now, *, min_gap_s=1800.0, min_touches=2,
                     min_samples=3, max_age_hours=72.0,
                     reverse_min_focus=2):
    """An outgoing SEND with no RECEIVE back, while the user keeps touching
    the same actor or object. Also the reverse: an incoming RECEIVE left
    without a SEND back while its object keeps getting FOCUS.

    max_age_hours drops loops older than that (abandoned, not friction now).
    """
    ev = _live(events, now)
    touch_idx = {}      # token -> ascending list of event indexes
    gaps = {}           # actor -> closed SEND-to-RECEIVE gaps in seconds
    open_by_tok = {}    # token -> open loop (dict)
    loops = []          # every loop that is still open at the end
    last_recv = {}      # (actor, object) -> (t, idx)
    last_send = {}      # token -> latest SEND time

    for i, e in enumerate(ev):
        a = e.action
        if a in ("FOCUS", "EDIT", "SEND"):
            for tok in _toks(e.object, e.actor):
                _push(touch_idx, tok, i)
        if a == "SEND":
            for tok in _toks(e.object, e.actor):
                last_send[tok] = e.t
            if e.actor is None and e.object is None:
                continue
            if (e.actor and e.actor in open_by_tok) or (
                    e.object and e.object in open_by_tok):
                continue    # a touch of a loop that is already open
            lp = {"actor": e.actor, "obj": e.object, "t": e.t, "i": i,
                  "open": True}
            loops.append(lp)
            for tok in _toks(e.actor, e.object):
                open_by_tok[tok] = lp
        elif a == "RECEIVE":
            if e.actor is not None or e.object is not None:
                last_recv[(e.actor, e.object)] = (e.t, i)
            hit = {id(open_by_tok[t]): open_by_tok[t]
                   for t in _toks(e.actor, e.object) if t in open_by_tok}
            for lp in hit.values():
                lp["open"] = False
                if lp["actor"] is not None:
                    _push(gaps, lp["actor"], e.t - lp["t"])
                for tok in _toks(lp["actor"], lp["obj"]):
                    if open_by_tok.get(tok) is lp:
                        del open_by_tok[tok]

    def threshold(actor):
        g = gaps.get(actor) if actor else None
        if g and len(g) >= min_samples:
            return max(min_gap_s, _p75(g))
        return min_gap_s

    def after(tok, idx):
        lst = touch_idx.get(tok, ())
        return lst[bisect_right(lst, idx):]

    found = []
    max_age = max_age_hours * _H
    for lp in loops:
        if not lp["open"]:
            continue
        gap = now - lp["t"]
        if gap <= threshold(lp["actor"]) or gap > max_age:
            continue
        idxs = set()
        for tok in _toks(lp["actor"], lp["obj"]):
            idxs.update(after(tok, lp["i"]))
        if len(idxs) < min_touches:
            continue
        acts = ["SEND"] + sorted({ev[j].action for j in idxs} - {"SEND"})
        found.append(Finding(
            "open-loop", (gap / _H) * (1 + len(idxs)),
            _toks(lp["actor"], lp["obj"]), tuple(dict.fromkeys(
                acts + [ev[j].action for j in idxs])),
            {"gap_hours": gap / _H, "touches": len(idxs)},
            lp["t"], ev[max(idxs)].t if idxs else lp["t"]))

    # reversed: incoming with no answer
    for (actor, obj), (rt, ri) in last_recv.items():
        sent = max(last_send.get(actor, -1.0) if actor else -1.0,
                   last_send.get(obj, -1.0) if obj else -1.0)
        gap = now - rt
        if sent > rt or obj is None:
            continue
        if gap <= threshold(actor) or gap > max_age:
            continue
        foc = [j for j in after(obj, ri) if ev[j].action == "FOCUS"
               and ev[j].object == obj]
        if len(foc) < reverse_min_focus:
            continue
        found.append(Finding(
            "open-loop", (gap / _H) * (1 + len(foc)),
            _toks(actor, obj), ("RECEIVE", "FOCUS"),
            {"gap_hours": gap / _H, "touches": len(foc)},
            rt, ev[foc[-1]].t))
    return _dedupe(found)


# --------------------------------------------------------------- poll-check

def detect_poll_check(events, now, *, min_visits=5, max_dwell_s=30.0,
                      window_s=3600.0):
    """Many short FOCUS visits to one object in a window, with no EDIT or
    SEND on it. A long visit, an EDIT or a SEND on the object ends a run."""
    per = {}
    for e in _live(events, now):
        if e.object is None:
            continue
        if e.action == "FOCUS":
            short = e.dwell is not None and e.dwell < max_dwell_s
            _push(per, e.object, (e.t, short, e.app))
        elif e.action in ("EDIT", "SEND"):
            _push(per, e.object, (e.t, None, e.app))   # run breaker
    found = []
    for obj, items in per.items():
        runs, cur = [], []
        for t, short, app in items:
            if short:
                cur.append((t, app))
            else:
                if cur:
                    runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        best = None
        for run in runs:
            if len(run) < min_visits:
                continue
            ts = [t for t, _ in run]
            j = 0
            for i in range(len(ts)):
                j = max(j, i)
                while j + 1 < len(ts) and ts[j + 1] - ts[i] <= window_s:
                    j += 1
                n = j - i + 1
                if n < min_visits:
                    continue
                span_h = max((ts[j] - ts[i]) / _H, 0.1)
                sc = n * span_h
                if best is None or sc > best[0]:
                    best = (sc, n, span_h, ts[i], ts[j], run[i][1])
        if best:
            sc, n, span_h, t0, t1, app = best
            found.append(Finding(
                "poll-check", sc, _toks(obj, app), ("FOCUS",),
                {"visits": n, "span_hours": span_h}, t0, t1))
    return _dedupe(found)


# ----------------------------------------------------------------- converge

def detect_converge(events, now, *, min_turns=3, turn_window_s=48 * _H,
                    create_within_s=2 * _H):
    """3+ SEND/RECEIVE turns with one thread (its object, else its actor)
    inside 48 h, then a CREATE within 2 h after the last turn."""
    ev = _live(events, now)
    groups = {}     # key token -> (times, actors)
    all_t, all_k = [], []
    creates = []
    for e in ev:
        if e.action in ("SEND", "RECEIVE"):
            key = e.object or e.actor
            if key is None:
                continue
            g = groups.setdefault(key, ([], []))
            g[0].append(e.t)
            g[1].append(e.actor)
            all_t.append(e.t)
            all_k.append(key)
        elif e.action == "CREATE":
            creates.append(e.t)
    best = {}
    for ct in creates:
        lo = bisect_left(all_t, ct - create_within_s)
        hi = bisect_right(all_t, ct)
        for key in set(all_k[lo:hi]):
            ts, acts = groups[key]
            hi_g = bisect_right(ts, ct)         # turns up to the CREATE
            last = ts[hi_g - 1]
            lo_g = bisect_left(ts, last - turn_window_s)
            n = hi_g - lo_g
            if n < min_turns:
                continue
            span_h = max((last - ts[lo_g]) / _H, 0.1)
            sc = n * span_h
            if key not in best or sc > best[key][0]:
                best[key] = (sc, n, span_h, ts[lo_g], ct,
                             _toks(*acts[lo_g:hi_g])[:5])
    found = [Finding("converge", sc, _toks(key, *actors),
                     ("SEND", "RECEIVE", "CREATE"),
                     {"runs": n, "span_hours": span_h}, t0, t1)
             for key, (sc, n, span_h, t0, t1, actors) in best.items()]
    return _dedupe(found)
