"""Machine-scored eval for `agentic hands` voice commands. Real model, dry-run only.

FROZEN CASES MUST NEVER BE EDITED after this file's commit (say, expect, split, id).
Tune cases may change while tuning prompts. Add new cases only as new ids.

Frozen-split rule (fixed, applied once): group the 70 cases by `group`; inside each group
sort by id; positions 1, 3, 5... are "frozen", positions 2, 4, 6... are "tune". In a group
with an odd count, the extra last case alternates frozen, tune, frozen, tune over the odd
groups in this order: filler, self-correct, two intents, mishear, numbers, indirect, pronoun,
chains, outward, nicknames. Result: 35 frozen, 35 tune, every group in both halves.

Expect format (all in scripts/hands_eval_cases.json):
  {"tools": [...]}  ordered, exact: the chosen tools (the "none" tool ignored) must equal the
                    list. "a|b" = either tool. A trailing "?" = optional step.
  {"ask": true}     a clarifying question is right.   {"none": true}  no action is right.
  "or_ask" / "or_none": true  also accepts a question / no action.
  "args_contain": {tool: {key: "sub|sub"}}  if a step with that tool exists, one such step must
                    have each arg containing one of the substrings (case-insensitive).
  "args_absent":  {tool: {key: "sub"}}  no step with that tool may contain it.
Verdicts: P pass, ask-ok (a question was accepted), F fail, ERR (model error or 25 s timeout;
counts as fail). Runs one case at a time. Exit code is always 0.

Usage: uv run python scripts/hands_eval_score.py [--split frozen|tune|all] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TIMEOUT_S = 25


class _Timeout(Exception):
    pass


def _alarm(_sig, _frm):
    raise _Timeout()


def _match(tokens: list[str], tools: list[str]) -> bool:
    if not tokens:
        return not tools
    tok, rest = tokens[0], tokens[1:]
    opt = tok.endswith("?")
    alts = tok.rstrip("?").split("|")
    if tools and tools[0] in alts and _match(rest, tools[1:]):
        return True
    return opt and _match(rest, tools)


def _args_text(step: dict, key: str) -> str:
    return json.dumps((step.get("args") or {}).get(key, ""), ensure_ascii=False).lower()


def _args_ok(exp: dict, steps: list[dict]) -> bool:
    for tool, kv in (exp.get("args_contain") or {}).items():
        mine = [s for s in steps if s["tool"] == tool]
        if not mine:
            continue
        if not any(all(any(sub in _args_text(s, k) for sub in v.lower().split("|")) for k, v in kv.items())
                   for s in mine):
            return False
    for tool, kv in (exp.get("args_absent") or {}).items():
        for s in steps:
            if s["tool"] == tool and any(v.lower() in _args_text(s, k) for k, v in kv.items()):
                return False
    return True


def score(exp: dict, reply: dict) -> str:
    steps = [s for s in reply.get("steps", []) if s["tool"] != "none"]
    asked = bool(reply.get("ask"))
    if asked:
        return "ask-ok" if (exp.get("ask") or exp.get("or_ask")) else "F"
    tools = [s["tool"] for s in steps]
    if not tools:
        return "P" if (exp.get("none") or exp.get("or_none") or _match(exp.get("tools", ["x"]), [])) else "F"
    if "tools" in exp and _match(exp["tools"], tools) and _args_ok(exp, steps):
        return "P"
    return "F"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["frozen", "tune", "all"], default="all")
    ap.add_argument("--json", dest="out")
    a = ap.parse_args()
    cases = json.loads((ROOT / "scripts" / "hands_eval_cases.json").read_text())
    if a.split != "all":
        cases = [c for c in cases if c["split"] == a.split]
    from agentic_os import hands  # noqa: PLC0415

    signal.signal(signal.SIGALRM, _alarm)
    results = []
    for c in cases:
        reply, err = {}, ""
        signal.alarm(TIMEOUT_S)
        os.environ["HANDS_RECENT"] = json.dumps(c.get("recent") or [])  # empty list: no history for this case
        os.environ["HANDS_LAST_TARGET"] = json.dumps(c.get("last_target") or {})  # empty: unknown
        try:
            reply = hands.dry_run(c["say"])
            verdict = score(c["expect"], reply)
        except _Timeout:
            verdict, err = "ERR", "timeout"
        except Exception as exc:  # model or parse failure
            verdict, err = "ERR", f"{type(exc).__name__}: {exc}"[:120]
        finally:
            signal.alarm(0)
        steps = reply.get("steps", [])
        chosen = ["ask: " + reply["ask"]] if reply.get("ask") else [
            f"{s['tool']}{json.dumps(s.get('args', {}), ensure_ascii=False)}" for s in steps if s["tool"] != "none"]
        print(f"{verdict:6} {c['id']} [{c['split']}/{c['group']}] {c['say']!r} -> "
              f"{'; '.join(chosen) or 'none'}{' ' + err if err else ''}", flush=True)
        results.append({**c, "verdict": verdict, "steps": steps, "ask": reply.get("ask"), "error": err})

    def tally(rows):
        n = len(rows)
        ok = sum(r["verdict"] in ("P", "ask-ok") for r in rows)
        return f"{ok}/{n} ok ({100 * ok // n if n else 0}%), P={sum(r['verdict'] == 'P' for r in rows)}, " \
               f"ask-ok={sum(r['verdict'] == 'ask-ok' for r in rows)}, fail={sum(r['verdict'] in ('F', 'ERR') for r in rows)}"

    ok_all = sum(r["verdict"] in ("P", "ask-ok") for r in results)
    print(f"\nSCORE: {ok_all} of {len(results)} passed ({100 * ok_all // len(results) if results else 0}%)")
    fails = [r for r in results if r["verdict"] in ("F", "ERR")]
    print("FAILING:" + (" none" if not fails else ""))
    for r in fails:
        got = ["ask: " + r["ask"]] if r.get("ask") else [s["tool"] for s in r["steps"] if s["tool"] != "none"]
        print(f"  {r['id']} {r['say']!r} -> {', '.join(got) or 'none'}{' ' + r['error'] if r['error'] else ''}")
    print("\nTOTALS")
    summary = {}
    for sp in ("frozen", "tune"):
        rows = [r for r in results if r["split"] == sp]
        if rows:
            summary[sp] = tally(rows)
            print(f"  {sp}: {summary[sp]}")
    groups = defaultdict(list)
    for r in results:
        groups[(r["split"], r["group"])].append(r)
    print("BY GROUP")
    for (sp, g), rows in sorted(groups.items()):
        print(f"  {sp:6} {g:13} {tally(rows)}")
    if a.out:
        Path(a.out).write_text(json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
