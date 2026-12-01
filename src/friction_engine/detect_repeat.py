"""Detectors for repeated-transfer primitives: carry, re-type, re-query, relocate.

Each detector is pure: detect_<name>(events, now, **params) -> list[Finding].
Rules use only actions, tokens and times.

Limits of the current events:
- re-type: field-set overlap (60%) is not observable. Only exact value repeats count.
- re-query: word overlap (50%) is not observable from hashes. Only exact match counts.
- re-type: no character counts are captured, so the score uses 10 per repeat.
"""
from __future__ import annotations

from collections import defaultdict

from friction_engine.events import Event
from friction_engine.findings import Finding

DAY = 86400.0


def _sorted(events):
    return sorted(events, key=lambda e: e.t)


def _in_window(events, now, days):
    lo = now - days * DAY
    return [e for e in events if lo <= e.t <= now]


def detect_carry(events: list[Event], now: float, *, window_s: float = 120.0,
                 min_per_day: int = 10) -> list[Finding]:
    evs = _sorted(events)
    # Per (A, B): day -> list of (t, gap)
    pairs: dict = defaultdict(lambda: defaultdict(list))
    n = len(evs)
    for i, e in enumerate(evs):
        if e.action != "COPY":
            continue
        for j in range(i + 1, n):
            f = evs[j]
            if f.t - e.t > window_s:
                break
            if f.action in ("FOCUS", "EDIT") and f.app != e.app:
                pairs[(e.app, f.app)][int(e.t // DAY)].append((e.t, f.t - e.t))
                break
    out = []
    for (a, b), days in pairs.items():
        hot = [d for d, v in days.items() if len(v) >= min_per_day]
        if not hot:
            continue
        rows = [x for d in hot for x in days[d]]
        mean_gap = sum(g for _, g in rows) / len(rows)
        out.append(Finding(
            primitive="carry",
            score=len(rows) * mean_gap,
            tokens=(a, b),
            actions=("COPY", "FOCUS"),
            counts={"runs": len(rows), "days": len(hot)},
            first_t=min(t for t, _ in rows),
            last_t=max(t for t, _ in rows),
        ))
    out.sort(key=lambda f: f.score, reverse=True)
    return out


def detect_re_type(events: list[Event], now: float, *, window_days: float = 14.0,
                   min_repeats: int = 3, min_objects: int = 2) -> list[Finding]:
    groups: dict = defaultdict(list)
    for e in _in_window(events, now, window_days):
        if e.action == "EDIT" and e.value and e.object:
            groups[e.value].append(e)
    out = []
    for value, rows in groups.items():
        objs = {r.object for r in rows}
        if len(rows) < min_repeats or len(objs) < min_objects:
            continue
        out.append(Finding(
            primitive="re-type",
            score=len(rows) * 10.0,
            tokens=(value,),
            actions=("EDIT",),
            counts={"repeats": len(rows)},
            first_t=min(r.t for r in rows),
            last_t=max(r.t for r in rows),
        ))
    out.sort(key=lambda f: f.score, reverse=True)
    return out


def detect_re_query(events: list[Event], now: float, *, window_days: float = 14.0,
                    min_repeats: int = 3) -> list[Finding]:
    groups: dict = defaultdict(list)
    for e in _in_window(events, now, window_days):
        if not e.value:
            continue
        if e.action == "QUERY":
            groups[("QUERY", e.value, None)].append(e)
        elif e.action == "EDIT" and e.object is None and e.shape:
            groups[("EDIT", e.value, e.shape)].append(e)
    out = []
    for (action, value, shape), rows in groups.items():
        if len(rows) < min_repeats:
            continue
        minutes = sum((r.dwell or 0.0) for r in rows) / 60.0
        out.append(Finding(
            primitive="re-query",
            score=len(rows) * max(minutes, 1.0),
            tokens=(value,) if shape is None else (value, shape),
            actions=(action,),
            counts={"repeats": len(rows), "minutes": round(minutes)},
            first_t=min(r.t for r in rows),
            last_t=max(r.t for r in rows),
        ))
    out.sort(key=lambda f: f.score, reverse=True)
    return out


def detect_relocate(events: list[Event], now: float, *, window_days: float = 14.0,
                    max_latency_s: float = 600.0, min_repeats: int = 3) -> list[Finding]:
    evs = _sorted(_in_window(events, now, window_days))
    created: dict = {}  # object -> (t, shape)
    pairs: dict = defaultdict(list)  # (S, D) -> [(t_move, latency)]
    for e in evs:
        if e.object is None:
            continue
        if e.action == "CREATE" and e.shape:
            created[e.object] = (e.t, e.shape)
        elif e.action == "MOVE" and e.value and e.object in created:
            t0, s = created[e.object]
            lat = e.t - t0
            if 0 <= lat <= max_latency_s:
                pairs[(s, e.value)].append((e.t, lat))
                del created[e.object]
    out = []
    for (s, d), rows in pairs.items():
        if len(rows) < min_repeats:
            continue
        mean_min = sum(l for _, l in rows) / len(rows) / 60.0
        out.append(Finding(
            primitive="relocate",
            score=len(rows) * mean_min,
            tokens=(s, d),
            actions=("CREATE", "MOVE"),
            counts={"repeats": len(rows), "minutes": round(mean_min)},
            first_t=min(t for t, _ in rows) - max(l for _, l in rows),
            last_t=max(t for t, _ in rows),
        ))
    out.sort(key=lambda f: f.score, reverse=True)
    return out
