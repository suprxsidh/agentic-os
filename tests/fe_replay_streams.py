"""Scripted event-stream builders for the friction engine replay tests.

Built from the written spec (primitives table), not from detector code.
All raw strings are fake. Every string field of an event is a token.
"""
from __future__ import annotations

import random

from friction_engine.events import Event
from friction_engine.tokens import Tokenizer

KEY = b"fe-replay-fixed-test-key-0123456789"
BASE = 1_760_000_000.0          # fixed start time (a "Monday 09:00" in the test world)
H = 3600.0
M = 60.0
DAY = 86400.0

APP_NAMES = ["editor", "terminal", "notes-app", "calendar-app", "music-app", "reader-app"]
SHAPE_POOL = [f"title-shape-{i}" for i in range(12)]
DIR_POOL = ["dir-alpha", "dir-beta", "dir-gamma", "dir-delta"]


def new_tokenizer() -> Tokenizer:
    return Tokenizer(KEY)


def _ev(t, app, action, source, **kw) -> Event:
    return Event(t=float(t), app=app, action=action, source=source, **kw)


def background(tk: Tokenizer, rng: random.Random, start: float, hours: float,
               tag: str = "bg") -> list[Event]:
    """Varied, non-repeating work: focus spans over 6 apps, typing, file creates,
    a few answered messages, a few copies. Nothing repeats as a task."""
    apps = [tk.tok("app", n) for n in APP_NAMES]
    shapes = [tk.tok("shape", s) for s in SHAPE_POOL]
    dirs = [tk.tok("dirshape", d) for d in DIR_POOL]
    shell_app = apps[1]
    out: list[Event] = []
    t = start
    end = start + hours * H
    n_file = 0
    n_copy = 0
    while t < end:
        r = rng.random()
        if r < 0.62:
            app = rng.choice(apps)
            dwell = rng.uniform(40, 900)
            out.append(_ev(t, app, "FOCUS", "focus",
                           object=tk.tok("title", f"{tag}-doc-{rng.randrange(600)}"),
                           shape=rng.choice(shapes), dwell=dwell))
            t += dwell
        elif r < 0.77:
            n = rng.randint(3, 12)
            for _ in range(n):
                out.append(_ev(t, shell_app, "EDIT", "shell",
                               value=tk.tok("cmd", f"{tag}-cmd-{rng.randrange(10**6)}"),
                               shape=tk.tok("word", f"w{rng.randrange(60)}")))
                t += rng.uniform(5, 40)
        elif r < 0.85:
            n_file += 1
            out.append(_ev(t, tk.tok("app", "files-app"), "CREATE", "files",
                           object=tk.tok("path", f"{tag}-file-{rng.randrange(10**6)}"),
                           shape=rng.choice(dirs)))
            t += rng.uniform(20, 120)
        elif r < 0.93:
            who = tk.tok("actor", f"{tag}-person-{rng.randrange(25)}")
            thread = tk.tok("thread", f"{tag}-thread-{rng.randrange(40)}")
            app = apps[3]
            out.append(_ev(t, app, "SEND", "msg", actor=who, object=thread))
            gap = rng.uniform(60, 600)
            out.append(_ev(t + gap, app, "RECEIVE", "msg", actor=who, object=thread))
            t += gap + rng.uniform(20, 200)
        elif n_copy < 3 * max(1, int(hours // 8)):
            n_copy += 1
            app = rng.choice(apps)
            out.append(_ev(t, app, "COPY", "clip",
                           value=tk.tok("clip", f"{tag}-clip-{rng.randrange(10**6)}"),
                           shape=tk.tok("kind", rng.choice(["text", "number", "word"]))))
            t += rng.uniform(30, 200)
        else:
            t += rng.uniform(60, 300)
    return out


def build_waiting_stream(tk: Tokenizer, reply_at_min: float | None = None):
    """Case (a). A review request goes out, then for 4+ hours the person
    re-opens the item page and nudges the reviewer in a message app.
    reply_at_min set: the reviewer answers after that many minutes; later
    nudges stop and the page visits stay (reading the answer)."""
    rng = random.Random(11)
    reviewer = tk.tok("actor", "reviewer-person-one")
    item = tk.tok("object", "https://code.example.test/acme/repo/item/4411")
    item_shape = tk.tok("shape", "item-page-shape")
    thread = tk.tok("thread", "reviewer-chat-thread")
    host_app = tk.tok("app", "codehost-app")
    browser = tk.tok("app", "browser-app")
    msg_app = tk.tok("app", "message-app")

    t0 = BASE + 2 * H                      # request sent 2 h into the day
    ev: list[Event] = background(tk, rng, BASE, 8.0)
    ev.append(_ev(t0, host_app, "SEND", "codehost", actor=reviewer, object=item))

    # Page visits: one per ~12 min in the first hour (poll burst), then 1 per 25 min.
    visits = [t0 + k * 6 * M for k in range(1, 11)]
    visits += [t0 + 70 * M + k * 25 * M for k in range(0, 8)]
    # Nudges at 40, 130, 215 min after the request.
    nudges = [t0 + x * M for x in (40, 130, 215)]
    if reply_at_min is not None:
        cut = t0 + reply_at_min * M
        nudges = [x for x in nudges if x < cut]
        ev.append(_ev(cut, msg_app, "RECEIVE", "msg", actor=reviewer, object=thread))
    for v in visits:
        ev.append(_ev(v, browser, "FOCUS", "browser", object=item, shape=item_shape,
                      dwell=rng.uniform(5, 20)))
    for n in nudges:
        ev.append(_ev(n, msg_app, "SEND", "msg", actor=reviewer, object=thread))
    ev.sort(key=lambda e: e.t)
    now = BASE + 10.5 * H
    return ev, now, {"reviewer": reviewer, "item": item, "thread": thread}


def build_sorting_stream(tk: Tokenizer, days: int = 3, per_day: int = 300):
    """Case (b). An analyst opens ~300 pages a day (same page shape, object
    varies), copies one field, then edits in a sheet app. 3 days."""
    rng = random.Random(22)
    browser = tk.tok("app", "browser-app")
    sheet = tk.tok("app", "sheet-app")
    page_shape = tk.tok("shape", "person-page-shape")
    sheet_shape = tk.tok("shape", "sheet-window-shape")
    sheet_title = tk.tok("title", "candidate-sheet-window")
    field_kind = tk.tok("kind", "short-text")
    ev: list[Event] = []
    for d in range(days):
        t = BASE + d * DAY + 1 * H
        for i in range(per_day):
            page = tk.tok("object", f"https://people.example.test/p/{d}-{i}-{rng.randrange(10**6)}")
            dw = rng.uniform(14, 24)
            ev.append(_ev(t, browser, "FOCUS", "browser", object=page, shape=page_shape, dwell=dw))
            t += dw
            ev.append(_ev(t, browser, "COPY", "clip",
                          value=tk.tok("clip", f"field-{d}-{i}-{rng.randrange(10**6)}"),
                          shape=field_kind))
            t += rng.uniform(1, 3)
            dw2 = rng.uniform(10, 20)
            ev.append(_ev(t, sheet, "FOCUS", "focus", object=sheet_title, shape=sheet_shape, dwell=dw2))
            t += dw2 + rng.uniform(1, 4)
    ev.sort(key=lambda e: e.t)
    now = BASE + (days - 1) * DAY + 8 * H
    return ev, now


def build_noise_stream(tk: Tokenizer, days: int = 5, seed: int = 5):
    """5 days of varied work, no repeated task."""
    rng = random.Random(seed)
    ev: list[Event] = []
    for d in range(days):
        ev += background(tk, rng, BASE + d * DAY, 8.0, tag=f"noise{d}")
    ev.sort(key=lambda e: e.t)
    return ev, BASE + (days - 1) * DAY + 8.5 * H
