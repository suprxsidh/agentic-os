"""Detectors for repeated step sequences and for rebuilt working sets.

Pure functions. Input: Event list and `now`. Output: Finding list.
Only tokens, actions and times are read.
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

from friction_engine.events import Event
from friction_engine.findings import Finding

_MOD = (1 << 61) - 1
_BASE = 1_000_003
_DAY = 86400.0


def _end(e: Event) -> float:
    return e.t + (e.dwell or 0.0)


# ---------------------------------------------------------------- repeat-sequence

def detect_repeat_sequence(events: list[Event], now: float, *,
                           min_len: int = 3, max_len: int = 8,
                           runs_per_day: int = 30, multi_day_runs: int = 10,
                           multi_days: int = 3, max_step_gap_s: float = 600.0,
                           min_object_variety: float = 0.05,
                           tz_offset_s: float = 0.0) -> list[Finding]:
    evs = sorted(events, key=lambda e: e.t)
    m = len(evs)
    if m < min_len * min(runs_per_day, multi_day_runs):
        return []
    ids: dict = {}
    syms = []
    weak = []
    for e in evs:
        key = (e.app, e.action, e.shape)
        s = ids.get(key)
        if s is None:
            s = ids[key] = len(ids) + 1
        syms.append(s)
        weak.append(1 if (e.action == "FOCUS" and e.shape is None) else 0)
    # prefix sums: breaks (long gap before event k) and weak steps
    brk = [0] * (m + 1)
    wk = [0] * (m + 1)
    for k in range(m):
        b = 1 if (k > 0 and evs[k].t - evs[k - 1].t > max_step_gap_s) else 0
        brk[k + 1] = brk[k] + b
        wk[k + 1] = wk[k] + weak[k]
    pref = [0] * (m + 1)
    for k in range(m):
        pref[k + 1] = (pref[k] * _BASE + syms[k]) % _MOD

    min_total = min(runs_per_day, multi_day_runs)
    cands = []  # (n, steps tuple, runs list of start idx)
    for n in range(min_len, max_len + 1):
        if m < n:
            break
        bn = pow(_BASE, n, _MOD)
        cnt: Counter = Counter()
        hs = [None] * (m - n + 1)
        for i in range(m - n + 1):
            # window i..i+n-1 valid: no long gap inside, not all weak
            if brk[i + n] - brk[i + 1] or wk[i + n] - wk[i] == n:
                continue
            h = (pref[i + n] - pref[i] * bn) % _MOD
            hs[i] = h
            cnt[h] += 1
        keep = {h for h, c in cnt.items() if c >= min_total}
        if not keep:
            continue
        pos: dict = defaultdict(list)
        for i, h in enumerate(hs):
            if h is not None and h in keep:
                pos[h].append(i)
        for h, plist in pos.items():
            steps = tuple(syms[plist[0]:plist[0] + n])
            plist = [p for p in plist if tuple(syms[p:p + n]) == steps]
            # slice of a shorter cycle: drop, the shorter length covers it
            per = next((p for p in range(1, n)
                        if all(steps[i] == steps[i + p] for i in range(n - p))), 0)
            if per:
                ps = set(plist)
                chained = sum(1 for p in plist if p + per in ps)
                if chained * 2 >= len(plist):
                    continue
            runs, last = [], -1
            for p in plist:
                if p > last:
                    runs.append(p)
                    last = p + n - 1
            if len(runs) >= min_total:
                cands.append((n, steps, runs))

    results = []
    for n, steps, runs in cands:
        objs = [tuple(evs[p + j].object for j in range(n)) for p in runs]
        distinct = len(set(objs))
        if distinct < 2 or distinct < min_object_variety * len(runs):
            continue
        per_day: Counter = Counter()
        for p in runs:
            per_day[int((evs[p].t + tz_offset_s) // _DAY)] += 1
        multi = sum(1 for c in per_day.values() if c >= multi_day_runs) >= multi_days
        single = any(c >= runs_per_day for c in per_day.values())
        if not (multi or single):
            continue
        floor = multi_day_runs if multi else runs_per_day
        good = {d for d, c in per_day.items() if c >= floor}
        sel = [p for p in runs
               if int((evs[p].t + tz_offset_s) // _DAY) in good]
        secs = [max(0.0, _end(evs[p + n - 1]) - evs[p].t) for p in sel]
        total = sum(secs)
        mean = total / len(sel)
        window = evs[sel[0]:sel[-1] + n]
        toks = []
        for e in evs[sel[0]:sel[0] + n]:
            for t in (e.app, e.shape):
                if t is not None and t not in toks:
                    toks.append(t)
        acts = []
        for e in evs[sel[0]:sel[0] + n]:
            if e.action not in acts:
                acts.append(e.action)
        f = Finding("repeat-sequence", len(sel) * mean, tuple(toks), tuple(acts),
                    {"runs": len(sel), "days": len(good),
                     "minutes": int(round(total / 60.0))},
                    evs[sel[0]].t, _end(evs[sel[-1] + n - 1]))
        results.append((n, steps, f))

    # one finding per cycle class (rotations), longest first, drop sub-sequences
    best: dict = {}
    for n, steps, f in results:
        k = min(steps[i:] + steps[:i] for i in range(n))
        if k not in best or _rank(f) > _rank(best[k][2]):
            best[k] = (n, steps, f)
    ordered = sorted(best.values(), key=lambda r: (-r[0], -r[2].score))
    kept: list = []
    for n, steps, f in ordered:
        if any(_contains(k[1], steps) for k in kept):
            continue
        kept.append((n, steps, f))
    return sorted((k[2] for k in kept), key=lambda f: -f.score)


def _rank(f: Finding):
    # most runs first; among rotations, the tightest run (least idle time)
    return (f.counts["runs"], -f.score / f.counts["runs"])


def _contains(big: tuple, small: tuple) -> bool:
    # the long sequence repeats, so its wrap-around windows count too
    n = len(small)
    big = big + big[:n - 1]
    return any(big[i:i + n] == small for i in range(len(big) - n + 1))


# ---------------------------------------------------------------- rebuild

def detect_rebuild(events: list[Event], now: float, *,
                   min_objects: int = 2, min_focus_s: float = 600.0,
                   block_s: float = 3600.0, away_s: float = 300.0,
                   min_return_focus: int = 3, min_repeats: int = 3,
                   window_s: float = 7 * _DAY, post_s: float = 1800.0,
                   min_overlap: float = 0.5) -> list[Finding]:
    evs = sorted(events, key=lambda e: e.t)
    m = len(evs)
    if m < 2:
        return []
    ts = [e.t for e in evs]
    run_end = []
    cur = -math.inf
    for e in evs:
        cur = max(cur, _end(e))
        run_end.append(cur)

    occ = []  # (return time, frozenset set, minutes)
    for i in range(m - 1):
        gap_start = run_end[i]
        if ts[i + 1] - gap_start < away_s:
            continue
        lo = bisect_left(ts, gap_start - block_s)
        dw: dict = defaultdict(float)
        for k in range(lo, i + 1):
            e = evs[k]
            if e.action == "FOCUS" and e.object is not None:
                dw[e.object] += e.dwell or 0.0
        wset = frozenset(o for o, d in dw.items() if d >= min_focus_s)
        if len(wset) < min_objects:
            continue
        # events after the gap, until the next away gap or a time limit
        hits = 0
        third_end = None
        ret_t = ts[i + 1]
        j = i + 1
        while j < m and ts[j] - ret_t <= post_s:
            if j > i + 1 and ts[j] - run_end[j - 1] >= away_s:
                break
            e = evs[j]
            if e.action == "EDIT":
                break
            if e.action == "FOCUS" and e.object in wset:
                hits += 1
                if hits == min_return_focus:
                    third_end = _end(e)
                    break
            j += 1
        if third_end is not None:
            occ.append((ret_t, wset, max(1.0, math.ceil((third_end - ret_t) / 60.0))))

    clusters: list = []  # [rep set, [occ...]]
    for o in occ:
        for c in clusters:
            u = len(c[0] | o[1])
            if u and len(c[0] & o[1]) / u >= min_overlap:
                c[1].append(o)
                break
        else:
            clusters.append([o[1], [o]])

    out = []
    for rep, lst in clusters:
        lst.sort(key=lambda o: o[0])
        best = (0, 0, 0)  # count, start idx, end idx
        a = 0
        for b in range(len(lst)):
            while lst[b][0] - lst[a][0] > window_s:
                a += 1
            if b - a + 1 > best[0]:
                best = (b - a + 1, a, b)
        if best[0] < min_repeats:
            continue
        sel = lst[best[1]:best[2] + 1]
        minutes = sum(o[2] for o in sel)
        freq = Counter(x for o in sel for x in o[1])
        toks = tuple(t for t, _ in sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))[:10])
        out.append(Finding("rebuild", float(minutes * best[0]), toks,
                           ("FOCUS", "EDIT"),
                           {"repeats": best[0], "minutes": int(minutes)},
                           sel[0][0], sel[-1][0]))
    return sorted(out, key=lambda f: -f.score)
