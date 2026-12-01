"""Replay acceptance for the friction engine detectors.

Detectors are written by other agents. Each test skips if the function it
needs is missing, so this file runs now and gates later.
"""
from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import fe_replay_streams as S  # noqa: E402

from friction_engine import allowlist, leakscan  # noqa: E402
from friction_engine.events import Event  # noqa: E402
from friction_engine.findings import Finding  # noqa: E402

MODULES = ("detect_wait", "detect_seq", "detect_repeat")
FUNCS = ("detect_open_loop", "detect_poll_check", "detect_converge",
         "detect_repeat_sequence", "detect_rebuild", "detect_carry",
         "detect_re_type", "detect_re_query", "detect_relocate")
BANNED = ("pr", "pull", "review", "chat", "whatsapp", "linkedin", "profile",
          "email", "slack", "github", "browser", "sheet")
SRC = Path(__file__).resolve().parents[1] / "src" / "friction_engine"


def _load():
    found = {}
    for m in MODULES:
        try:
            mod = importlib.import_module(f"friction_engine.{m}")
        except ImportError:
            continue
        for f in FUNCS:
            if hasattr(mod, f):
                found[f] = getattr(mod, f)
    return found


def _need(*names):
    fns = _load()
    missing = [n for n in names if n not in fns]
    if missing:
        pytest.skip(f"detector(s) not present yet: {missing}")
    return [fns[n] for n in names]


def _run_all(events, now):
    out = {}
    for name, fn in _load().items():
        out[name] = list(fn(events, now))
    return out


def _flat(res):
    return [f for fl in res.values() for f in fl]


@pytest.fixture
def tk():
    return S.new_tokenizer()


# ---- stream sanity (always runs) ----

def test_streams_are_valid_events_and_sorted(tk):
    for evs in (S.build_waiting_stream(tk)[0], S.build_waiting_stream(tk, 20)[0],
                S.build_sorting_stream(tk)[0], S.build_noise_stream(tk)[0]):
        assert len(evs) > 100
        assert all(isinstance(e, Event) for e in evs)
        for e in evs:
            e.validate()
        assert [e.t for e in evs] == sorted(e.t for e in evs)


def test_waiting_stream_has_background_over_six_apps(tk):
    evs, _, _ = S.build_waiting_stream(tk)
    apps = {e.app for e in evs if e.source == "focus"}
    assert len(apps) == 6


# ---- 1. waiting case ----

def test_waiting_case_fires_open_loop_and_poll_check(tk):
    open_loop, poll_check = _need("detect_open_loop", "detect_poll_check")
    evs, now, ids = S.build_waiting_stream(tk)
    ol = [f for f in open_loop(evs, now) if f.primitive == "open-loop"]
    assert any({ids["reviewer"], ids["item"]} & set(f.tokens) for f in ol), ol
    pc = [f for f in poll_check(evs, now) if f.primitive == "poll-check"]
    assert any(ids["item"] in f.tokens for f in pc), pc


def test_waiting_case_negative_when_reviewer_replies(tk):
    (open_loop,) = _need("detect_open_loop")
    evs, now, ids = S.build_waiting_stream(tk, reply_at_min=20)
    ol = [f for f in open_loop(evs, now) if f.primitive == "open-loop"]
    bad = [f for f in ol if {ids["reviewer"], ids["item"]} & set(f.tokens)]
    assert not bad, bad


# ---- 2. repetitive sorting case ----

def test_sorting_case_fires_repeat_sequence_and_carry(tk):
    rs, carry = _need("detect_repeat_sequence", "detect_carry")
    evs, now = S.build_sorting_stream(tk)
    assert [f for f in rs(evs, now) if f.primitive == "repeat-sequence"]
    assert [f for f in carry(evs, now) if f.primitive == "carry"]


# ---- 3. noise only ----

def test_noise_only_has_at_most_one_finding(tk):
    fns = _load()
    if not fns:
        pytest.skip("no detectors present yet")
    evs, now = S.build_noise_stream(tk)
    allf = _flat(_run_all(evs, now))
    assert len(allf) <= 1, [(f.primitive, f.score) for f in allf]


# ---- 4. domain words ----

@pytest.mark.parametrize("mod", MODULES)
def test_no_domain_words_in_detector_source(mod):
    p = SRC / f"{mod}.py"
    if not p.exists():
        pytest.skip(f"{mod}.py not present yet")
    text = p.read_text()
    hits = []
    for w in BANNED:
        for m in re.finditer(rf"\b{re.escape(w)}\b", text, re.I):
            line = text.count("\n", 0, m.start()) + 1
            hits.append((w, line))
    assert not hits, hits


# ---- 5. payloads ----

def _all_findings(tk):
    out = []
    for evs, now in (
        S.build_waiting_stream(tk)[:2],
        S.build_waiting_stream(tk, 20)[:2],
        S.build_sorting_stream(tk),
        S.build_noise_stream(tk),
    ):
        out += _flat(_run_all(evs, now))
    return out


def test_every_finding_payload_is_allowlisted_and_clean(tk):
    if not _load():
        pytest.skip("no detectors present yet")
    found = _all_findings(tk)
    raws = tk.raw_strings()
    assert raws
    for f in found:
        assert isinstance(f, Finding)
        assert all(re.match(r"^tok_[0-9a-f]{12}$", x) for x in f.tokens)
        p = f.to_payload()
        allowlist.validate_payload(p)
        leakscan.assert_clean(json.dumps(p), raws)


# ---- 6. combined evidence table ----

def test_combined_table(tk, capsys):
    _need("detect_open_loop", "detect_poll_check", "detect_repeat_sequence", "detect_carry")
    e1, n1, ids = S.build_waiting_stream(tk)
    e2, n2 = S.build_sorting_stream(tk)
    rows = []
    for label, evs, now in (("waiting", e1, n1), ("sorting", e2, n2)):
        for fl in _run_all(evs, now).values():
            for f in fl:
                rows.append((label, f.primitive, round(f.score, 1), len(f.tokens), f.counts))
    rows.sort(key=lambda r: (r[0], -r[2]))
    with capsys.disabled():
        print("\nstream    primitive         score     tokens  counts")
        for r in rows:
            print(f"{r[0]:<9} {r[1]:<16} {r[2]:>9}  {r[3]:>5}   {r[4]}")
    prims = {(r[0], r[1]) for r in rows}
    assert ("waiting", "open-loop") in prims
    assert ("waiting", "poll-check") in prims
    assert ("sorting", "repeat-sequence") in prims
    assert ("sorting", "carry") in prims
