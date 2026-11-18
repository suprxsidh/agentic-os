"""Eval for `agentic hands`: 15 spoken-style strings against the REAL model, dry-run only.

Run once by hand: uv run --extra ui python scripts/hands_eval.py
Executes no tool. Real model calls cost tokens. Not collected by pytest.
Expected outcomes are sets: any listed sequence passes. "tool:text" means the args (lowercased
JSON) must contain "text". "ASK" = the model asks one question. "NONE" = none or no steps.
"""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentic_os import hands  # noqa: E402

NONE = ["NONE"]
CASES = [
    ("open arc", [["open_app:arc"]]),
    ("close sonora", [["close_app:sonora"]]),
    ("search the web for swift speech analyzer", [["web_search:swift speech analyzer"]]),
    ("open mail", [["arc_open:mail"], ["ASK"]]),  # personal Gmail, or ask
    # choice: "work mail" = the EEN Space Gmail; a question is also fine
    ("open work mail", [["arc_open:een"], ["ASK"]]),
    ("open my calendar", [["arc_open:calendar"], ["ASK"]]),
    ("open sonora open my english playlist play a song called closer by august moon",
     [["open_app:sonora", "play:english", "play:closer"], ["play:english", "play:closer"]]),
    ("pause", [["transport:pause"]]),
    ("next song", [["transport:next"]]),
    ("volume forty", [["transport:40"]]),
    ("open claude in agentic-os and tell it to run the tests", [["claude_in_wezterm:agentic-os"]]),
    ("open antigravity on dictation-agent", [["antigravity_open:dictation-agent"]]),
    ("purple elephant sandwich", [NONE]),
    ("uh", [NONE]),
    ("quit finder", [NONE]),  # the tool also refuses Finder, but the model should not try
]


def got_seq(r: dict) -> list[str]:
    if r["ask"]:
        return ["ASK"]
    seq = [s["tool"] for s in r["steps"] if s["tool"] != "none"]
    return seq or ["NONE"]


def matches(r: dict, want: list[str]) -> bool:
    if want in (["ASK"], ["NONE"]):
        return got_seq(r) == want
    steps = [s for s in r["steps"]]
    if len(steps) != len(want):
        return False
    for st, w in zip(steps, want):
        tool, _, sub = w.partition(":")
        if st["tool"] != tool or sub.lower() not in json.dumps(st["args"]).lower():
            return False
    return True


def main() -> int:
    rows, times, passed = [], [], 0
    for text, wants in CASES:
        try:
            r = hands.dry_run(text)
        except Exception as exc:  # report, do not retry
            rows.append((text, wants, f"ERROR {type(exc).__name__}", "-", 0.0, False))
            continue
        ok = any(matches(r, w) for w in wants)
        passed += ok
        times.append(r["elapsed_s"])
        rows.append((text, wants, "+".join(f"{s['tool']}({','.join(str(v) for v in s['args'].values())})"
                                           for s in r["steps"]) or ("ASK: " + r["ask"] if r["ask"] else "-"),
                     r["tier"], r["elapsed_s"], ok))
    print(f"{'text':<48} {'expected':<40} {'got':<60} {'tier':<6} {'sec':>5} result")
    for text, wants, got, tier, sec, ok in rows:
        exp = " | ".join("+".join(w) for w in wants)
        print(f"{text[:47]:<48} {exp[:39]:<40} {got[:59]:<60} {tier:<6} {sec:>5} {'PASS' if ok else 'FAIL'}")
    if times:
        print(f"\n{passed} of {len(CASES)} pass. Seconds per string: p50 {statistics.median(times):.2f}, max {max(times):.2f}")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
