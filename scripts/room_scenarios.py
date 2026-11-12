#!/usr/bin/env python
"""Standing scenario tester for the Kai room. Run it before declaring any room change done.

Each scenario = a seed brain (built fresh in a temp folder, a copy: the real brain is never
touched), ordered inputs (typed text, a quick-reply button, an inbox button) and assertions
on Kai's replies and on file changes. Inputs go through the same CLI the app calls:
`agentic managers kai|say`, `agentic inbox answer`, `agentic managers list --json`.

Stub mode (default): no model is called. Replies for the few model-backed turns come from the
scenario's `stub_replies`. `gh`, `wezterm` and `brew` are stub scripts. Pushes go to a local
bare repo. Live mode (`--live`): real claude_cli, only scenarios marked `"live": true`, with
a hard cap on model calls (`--cap`, default 40).

  scripts/room_scenarios.py                 run all, print a PASS/FAIL table, exit 1 on failure
  scripts/room_scenarios.py --only push     only scenarios whose name contains "push"
  scripts/room_scenarios.py --live --cap 40
  scripts/room_scenarios.py --list
Scenario files: tests/scenarios/*.json (a list of scenarios) and seed.json. Format: see
tests/scenarios/README.txt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

VERBOSE = False
ROOT = Path(__file__).resolve().parents[1]
SCEN = ROOT / "tests" / "scenarios"
SRC = ROOT / "src"
GID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}
BANNED = re.compile(r"\b(owner|digest)\b", re.I)
FILLER = re.compile(r"green-light\?|I can'?t push anything|cannot push anything", re.I)


# ---- environment and seed ------------------------------------------------------------------
def sh(*cmd: str, cwd: Path | None = None) -> str:
    r = subprocess.run(list(cmd), cwd=cwd, capture_output=True, text=True, env={**os.environ, **GID})
    if r.returncode:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip()}")
    return r.stdout


def make_stubs(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True)
    scripts = {
        "gh": 'echo "$@" >> "$KAI_STUB_LOG/gh.log"\nexit ${KAI_GH_RC:-0}\n',
        "wezterm": 'echo "$@" >> "$KAI_STUB_LOG/wezterm.log"\nexit 0\n',
        "brew": ('echo "$@" >> "$KAI_STUB_LOG/brew.log"\n'
                 'case "$1" in outdated) echo "sonora (1.0) != 1.1";; esac\nexit 0\n'),
        "open": 'echo "$@" >> "$KAI_STUB_LOG/open.log"\nexit 0\n',
    }
    for name, body in scripts.items():
        f = d / name
        f.write_text("#!/bin/sh\n" + body)
        f.chmod(f.stat().st_mode | stat.S_IEXEC)


def make_repo(base: Path, name: str, spec: dict) -> Path:
    url = spec["url"] if "url" in spec else f"https://github.com/suprxsidh/{name}.git"
    holder = base / spec.get("dir", "")
    holder.mkdir(parents=True, exist_ok=True)
    repo = holder / name
    repo.mkdir()
    sh("git", "init", "-q", "-b", "main", cwd=repo)
    (repo / "a.txt").write_text("a")
    for rel, body in (spec.get("files") or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(body)
    sh("git", "add", "-f", ".", cwd=repo)
    sh("git", "commit", "-q", "-m", "init", cwd=repo)
    if url:
        bare = base / "_bare" / f"{name}.git"
        bare.parent.mkdir(exist_ok=True)
        sh("git", "init", "-q", "--bare", "-b", "main", str(bare))
        sh("git", "remote", "add", "origin", url, cwd=repo)
        sh("git", "config", f"url.{bare}.insteadOf", url, cwd=repo)
        sh("git", "push", "-q", "-u", "origin", "main", cwd=repo)
        if spec.get("reject"):
            hook = bare / "hooks" / "pre-receive"
            hook.write_text("#!/bin/sh\necho 'remote: rejected by scenario hook' >&2\nexit 1\n")
            hook.chmod(0o755)
    for i in range(int(spec.get("ahead", 0))):
        sh("git", "commit", "-q", "--allow-empty", "-m", f"c{i}", cwd=repo)
    if spec.get("dirty"):
        (repo / "wip.txt").write_text("wip")
    return repo


def merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def build_world(work: Path, setup: dict) -> dict:
    """Make the brain copy, repos and stubs under `work`. Returns the env for the CLI."""
    seed = merge(json.loads((SCEN / "seed.json").read_text()), setup)
    brain, R = work / "brain", work / "repos"
    (brain / "projects").mkdir(parents=True)
    R.mkdir()
    logs = work / "logs"
    logs.mkdir()
    make_stubs(work / "stub")
    env = {
        "PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1",
        "AGENTIC_BRAIN": str(brain), "AGENTIC_STATE": str(work / "state"),
        "KAI_ROOM_LOG_DIR": str(work / "roomlog"), "KAI_LEDGER_DIR": str(work / "ledger"),
        "KAI_INBOX_DIR": str(work / "inbox"), "KAI_RELEASE_FILE": str(work / "release.json"),
        "KAI_APPS_FILE": str(work / "apps.json"), "KAI_HUB_DIR": str(work / "hub"),
        "KAI_EVENING_STATE": str(work / "evening.json"), "KAI_IDEAS_FILE": str(work / "ideas.md"),
        "KAI_SCHEDULE_FILE": str(work / "schedule.json"), "KAI_HOME": str(work / "kaihome"),
        "KAI_STUB_BIN": str(work / "stub"), "KAI_STUB_LOG": str(logs),
        "KAI_ROOM_NO_ACTIVATE": "1", "KAI_ROOM_HIDDEN": "1", **(seed.get("env") or {}),
    }
    (work / "hub").mkdir()
    (brain / "kai").mkdir()
    (brain / "kai" / "aliases.json").write_text(json.dumps(seed["aliases"]))
    apps = json.loads(json.dumps(seed["apps"]).replace("{R}", str(R)))
    (work / "apps.json").write_text(json.dumps(apps))
    app = R / "Sonora.app" / "Contents"
    app.mkdir(parents=True)
    with open(app / "Info.plist", "wb") as fh:
        plistlib.dump({"CFBundleShortVersionString": "1.0", "CFBundleIdentifier": "x.sonora"}, fh)
    # the rest of this function writes through the app's own modules, with the same env
    os.environ.update(env)
    sys.path.insert(0, str(SRC))
    from agentic_os import inbox, managers, release  # noqa: PLC0415

    today = date.today()
    for name, p in seed["projects"].items():
        if p is None:
            continue
        path = ""
        if p.get("repo") is not None:
            path = str(make_repo(R, name, p["repo"]))
        head = f"# {name}\n" + (f"**Path:** {path}\n" if path else "") + "**Status:** active\n"
        (brain / "projects" / f"{name}.md").write_text(head + f"\n## What it is\n{p.get('about', '')}\n")
        band = p.get("band", "active")
        contact = today - timedelta(days=60 if band == "stale" else 2)
        m = managers.Manager(name, band=band, last_contact=contact, ask=p.get("ask", ""),
                             ask_since=today if p.get("ask") else None)
        managers.save_manager(brain, m)
    ids = {}
    for key in seed.get("inbox_release", []):
        ids[f"release:{key}"] = inbox.add(brain, key, "decide", release.question(
            {"project": key, "ahead": 98, "suggested": None, "personal": True}), release.OPTIONS,
            size="big", run=release.RUN_TAG)
    for i, it in enumerate(seed.get("inbox", [])):
        ids[f"inbox:{i}"] = inbox.add(brain, it["project"], it.get("kind", "approve"), it["question"],
                                      it.get("options") or {"A": "merge", "B": "keep"}, size="big")
    return {"env": env, "brain": brain, "repos": R, "ids": ids, "logs": logs}


# ---- running the CLI the way the app does ----------------------------------------------------
class Runner:
    def __init__(self, world: dict, live: bool, call_log: Path, cap: int, replies: list):
        self.w, self.live, self.call_log, self.cap = world, live, call_log, cap
        self.replies = replies

    def env(self) -> dict:
        e = dict(self.w["env"])
        e["KAI_CALL_LOG"] = str(self.call_log)
        e["KAI_CALL_CAP"] = str(self.cap)
        if self.live:
            e["HOME"] = os.environ["HOME"]  # real login for claude_cli
        else:
            e["HOME"] = str(Path(self.w["env"]["AGENTIC_BRAIN"]).parent / "home")
            Path(e["HOME"]).mkdir(exist_ok=True)
            e["KAI_STUB_MODEL"] = "1"
            e["KAI_STUB_REPLIES"] = json.dumps(self.replies)
        return e

    def calls(self) -> int:
        try:
            return sum(1 for _ in open(self.call_log, encoding="utf-8"))
        except OSError:
            return 0

    def run(self, *args: str) -> tuple[int, str, str]:
        r = subprocess.run([sys.executable, "-m", "agentic_os.cli", *args], capture_output=True,
                           text=True, env=self.env(), cwd=str(self.w["brain"].parent), timeout=300)
        return r.returncode, r.stdout, r.stderr


def flatten(kind: str, out) -> tuple[str, list[str]]:
    """(text the user would read, quick-reply choices)."""
    if kind == "say":
        return str(out.get("text") or ""), list(out.get("choices") or [])
    if kind == "inbox":
        return str(out.get("message") or ""), []
    if kind == "list":
        return "\n".join(r.get("chip", "") for r in out.get("managers", []) if r.get("chip")), []
    parts = [str(out.get("note") or "")]
    parts += [f"{k}: {v}" for k, v in (out.get("answers") or {}).items()]
    parts += [f"{a.get('project')}: {a.get('message')}" for a in out.get("actions") or []
              if not a.get("ok")]
    return "\n".join(p for p in parts if p), list(out.get("choices") or [])


def snapshot(brain: Path) -> dict[str, str]:
    snap = {}
    for f in brain.rglob("*"):
        if f.is_file() and ".git" not in f.parts:
            snap[str(f.relative_to(brain))] = hashlib.md5(f.read_bytes()).hexdigest()
    return snap


def repo_ahead(world: dict, name: str) -> int:
    repo = next(c for c in world["repos"].glob(f"**/{name}") if (c / ".git").exists())
    out = subprocess.run(["git", "-C", str(repo), "rev-list", "--count", "origin/main..HEAD"],
                         capture_output=True, text=True).stdout.strip()
    return int(out or 0)


def read_log(world: dict, name: str) -> str:
    f = world["logs"] / name
    return f.read_text() if f.exists() else ""


# ---- one scenario ----------------------------------------------------------------------------
def check_text(text: str, step: dict, errs: list, label: str) -> None:
    low = text.lower()
    for s in step.get("contains", []):
        if s.lower() not in low:
            errs.append(f"{label}: missing {s!r} in {text[:160]!r}")
    for s in step.get("not_contains", []):
        if s.lower() in low:
            errs.append(f"{label}: should not contain {s!r}: {text[:160]!r}")
    for rx in step.get("regex", []):
        if not re.search(rx, text, re.I | re.S):
            errs.append(f"{label}: no match for /{rx}/ in {text[:160]!r}")
    for rx in step.get("not_regex", []):
        if re.search(rx, text, re.I | re.S):
            errs.append(f"{label}: unwanted /{rx}/ in {text[:160]!r}")


def run_scenario(sc: dict, live: bool, cap: int, keep: bool, total_log: Path) -> dict:
    work = Path(tempfile.mkdtemp(prefix="room-scn-"))
    errs: list[str] = []
    calls_used = 0
    try:
        world = build_world(work, sc.get("setup", {}))
        d = date.today()
        subs = {"{today}": d.isoformat(), "{tomorrow}": (d + timedelta(days=1)).isoformat(),
                "{in3}": (d + timedelta(days=3)).isoformat()}
        replies = json.loads(re.sub(r"\{(today|tomorrow|in3)\}", lambda m: subs[m.group(0)],
                                    json.dumps(sc.get("stub_replies", []))))
        run = Runner(world, live, total_log, cap, replies)
        before = snapshot(world["brain"])
        for i, step in enumerate(sc["steps"], 1):
            label = f"step {i}"
            c0 = run.calls()
            text = ""
            if "say" in step or "button" in step:
                typed = step.get("say", step.get("button"))
                for key, iid in world["ids"].items():
                    typed = typed.replace("{" + key + "}", iid)
                rc, out, err = run.run("managers", "kai", "--", typed)
                kind = "kai"
            elif "say_to" in step:
                proj, typed = step["say_to"]
                rc, out, err = run.run("managers", "say", "--", proj, typed)
                kind = "say"
            elif "inbox_answer" in step:
                iid = world["ids"][step["inbox_answer"][0]]
                rc, out, err = run.run("inbox", "answer", "--via", "room", "--", iid, step["inbox_answer"][1])
                kind = "inbox"
            elif step.get("chips"):
                rc, out, err = run.run("managers", "list", "--json")
                kind = "list"
            else:
                errs.append(f"{label}: unknown step {step}")
                continue
            try:
                data = json.loads(out)
            except ValueError:
                errs.append(f"{label}: not JSON (rc {rc}): {out[:120]!r} {err[-200:]!r}")
                continue
            text, choices = flatten(kind, data)
            if VERBOSE:
                said = step.get("say") or step.get("button") or step.get("say_to") or step.get("inbox_answer") or "chips"
                print(f"[{sc['name']}] {said!r}\n    -> {text!r} {choices if choices else ''}", file=sys.stderr)
            used = run.calls() - c0
            calls_used += used
            if kind != "list" and not step.get("raw"):
                if BANNED.search(text):
                    errs.append(f"{label}: banned word in {text[:140]!r}")
                if FILLER.search(text):
                    errs.append(f"{label}: old filler line in {text[:140]!r}")
            check_text(text, step, errs, label)
            if "choices" in step and [c.lower() for c in choices] != [c.lower() for c in step["choices"]]:
                errs.append(f"{label}: choices {choices} != {step['choices']}")
            if "calls" in step and not live and used != step["calls"]:
                errs.append(f"{label}: {used} model calls, expected {step['calls']}")
            if kind == "list":
                chips = [r["chip"] for r in data["managers"] if r.get("chip")]
                if len(chips) > step.get("max_chips", 99):
                    errs.append(f"{label}: {len(chips)} chips")
                if any(len(c) > 90 for c in chips):
                    errs.append(f"{label}: a chip is too long")
        after = snapshot(world["brain"])
        for rel in sc.get("files_changed", []):
            if before.get(rel) == after.get(rel):
                errs.append(f"file not changed: {rel}")
        for rel in sc.get("files_unchanged", []):
            if before.get(rel) != after.get(rel):
                errs.append(f"file changed: {rel}")
        for name, want in (sc.get("repo_ahead") or {}).items():
            got = repo_ahead(world, name)
            if got != want:
                errs.append(f"repo {name} ahead {got}, expected {want}")
        for name, want in (sc.get("logs") or {}).items():
            body = read_log(world, name)
            for s in want.get("contains", []):
                if s not in body:
                    errs.append(f"{name} log missing {s!r}")
            for s in want.get("not_contains", []):
                if s in body:
                    errs.append(f"{name} log should not contain {s!r}")
            if "lines" in want and len(body.splitlines()) != want["lines"]:
                errs.append(f"{name} log has {len(body.splitlines())} lines, expected {want['lines']}")
        for key, want in (sc.get("inbox_status") or {}).items():
            sys.path.insert(0, str(SRC))
            from agentic_os import inbox  # noqa: PLC0415

            os.environ.update(world["env"])
            item = inbox.get(world["brain"], world["ids"][key])
            got = (item or {}).get("status")
            if got != want:
                errs.append(f"inbox {key} is {got}, expected {want}")
        if sc.get("ledger_kinds") is not None:
            lf = Path(world["env"]["KAI_LEDGER_DIR"]) / "ledger.jsonl"
            kinds = [json.loads(ln).get("kind") for ln in lf.read_text().splitlines()] if lf.exists() else []
            for k in sc["ledger_kinds"]:
                if k not in kinds:
                    errs.append(f"ledger has no {k} row")
        if "max_calls" in sc and calls_used > sc["max_calls"]:
            errs.append(f"{calls_used} model calls, max {sc['max_calls']}")
    except Exception as exc:  # a broken scenario fails, never crashes the table
        errs.append(f"runner error: {type(exc).__name__}: {exc}")
    finally:
        if keep:
            print(f"kept {work}", file=sys.stderr)
        else:
            shutil.rmtree(work, ignore_errors=True)
    return {"name": sc["name"], "errs": errs, "calls": calls_used, "steps": len(sc["steps"])}


def load_scenarios() -> list[dict]:
    out = []
    for f in sorted(SCEN.glob("*.json")):
        if f.name == "seed.json":
            continue
        data = json.loads(f.read_text())
        for sc in data:
            sc["file"] = f.name
            out.append(sc)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="substring of the scenario name")
    ap.add_argument("--live", action="store_true", help="real model, only scenarios marked live")
    ap.add_argument("--cap", type=int, default=40, help="max model calls in a --live run")
    ap.add_argument("--keep", action="store_true", help="keep the temp worlds")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every reply")
    a = ap.parse_args(argv)
    global VERBOSE
    VERBOSE = a.verbose
    if shutil.disk_usage(Path.home()).free < 20 * 2**30:
        print("less than 20 GB free: stop", file=sys.stderr)
        return 2
    scs = [s for s in load_scenarios() if a.only in s["name"] and (not a.live or s.get("live"))
           and (a.live or not s.get("live_only"))]
    if a.list:
        for s in scs:
            print(f"{s['file']:16s} {s['name']}")
        return 0
    total = Path(tempfile.mkdtemp(prefix="room-calls-")) / "calls.log"
    rows = []
    for s in scs:
        if a.live and total.exists() and sum(1 for _ in open(total)) >= a.cap:
            rows.append({"name": s["name"], "errs": ["skipped: call cap reached"], "calls": 0,
                         "steps": 0, "skipped": True})
            continue
        rows.append(run_scenario(s, a.live, a.cap if a.live else 0, a.keep, total))
    width = max([len(r["name"]) for r in rows] + [8])
    print(f"{'SCENARIO'.ljust(width)}  RESULT  STEPS  CALLS")
    for r in rows:
        res = "SKIP" if r.get("skipped") else ("FAIL" if r["errs"] else "PASS")
        print(f"{r['name'].ljust(width)}  {res:6s}  {r['steps']:5d}  {r['calls']:5d}")
        for e in r["errs"]:
            print(f"    - {e}")
    bad = [r for r in rows if r["errs"] and not r.get("skipped")]
    used = sum(1 for _ in open(total)) if total.exists() else 0
    print(f"\n{len(rows) - len(bad)} of {len(rows)} scenarios pass. "
          f"{'Live' if a.live else 'Stub'} mode, {used} model calls logged.")
    shutil.rmtree(total.parent, ignore_errors=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
