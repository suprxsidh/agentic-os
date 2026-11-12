"""Kai push reminder. Kai merges only into local main and never pushes. This module finds
personal repos with enough unpushed work and queues ONE inbox question per repo.

Local git refs only: no fetch, no push, no gh. Kai never runs git push.
State file: ~/brain/kai/release.json (env KAI_RELEASE_FILE). Keys: stopped (list of projects),
pushed ({project: date}), snooze ({project: date until}), last_check (date), handled (inbox ids).

Public API:
  candidates(root, now=None) -> list[dict]   read-only; repos that qualify and are not snoozed
  check(root, now=None, dry_run=False) -> list[dict]   adds inbox items unless dry_run
  daily(root, now=None) -> list[dict]        check() at most once per calendar day
  suggest_version(repo, ahead, subjects) -> (current, suggested) or (None, None)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

from . import inbox, managers

MIN_AHEAD_BIG = 15
MIN_AHEAD_SMALL = 5
MIN_AGE_DAYS = 7
SNOOZE_DAYS = 7
PUSHED_WAIT_DAYS = 14
RUN_TAG = "release"
OPTIONS = {"A": "I'll push it myself", "B": "remind me in a week", "C": "not this repo, stop asking"}
_NEVER_PUSH = ("/intern projects/", "/yt automator 2.0", "/blue ocean")
_NEVER_NAMES = {"blue-ocean", "yt-automator-2-0", "boredroom"}
_FEATURE = re.compile(r"^feat|\badd(ed|s)?\b|\bbuild\b", re.I)
_SEMVER = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


# ---- state file ----------------------------------------------------------------------
def state_path(root: Path) -> Path:
    env = os.environ.get("KAI_RELEASE_FILE")
    return Path(env) if env else Path(root) / "kai" / "release.json"


def load_state(root: Path) -> dict:
    try:
        d = json.loads(state_path(root).read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            d = {}
    except (OSError, ValueError):
        d = {}
    d.setdefault("stopped", [])
    d.setdefault("pushed", {})
    d.setdefault("snooze", {})
    d.setdefault("handled", [])
    return d


def save_state(root: Path, st: dict) -> None:
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(st, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


# ---- git (local refs only) -----------------------------------------------------------
def _git(repo: str, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=20,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _is_repo_root(repo: str) -> bool:
    top = _git(repo, "rev-parse", "--show-toplevel")
    return bool(top) and os.path.realpath(top) == os.path.realpath(repo)


def _base_ref(repo: str) -> str | None:
    br = _git(repo, "symbolic-ref", "--short", "-q", "HEAD")
    for name in ([br] if br else []) + ["main", "master"]:
        ref = f"refs/remotes/origin/{name}"
        if _git(repo, "rev-parse", "--verify", "-q", ref):
            return ref
    return None


def _skip_path(name: str, path: str) -> bool:
    low = path.lower() + "/"
    return name in _NEVER_NAMES or any(s in low for s in _NEVER_PUSH)


# ---- version -------------------------------------------------------------------------
def _manifest_version(repo: str) -> str | None:
    p = Path(repo)
    pats = {"pyproject.toml": r'(?m)^version\s*=\s*"([^"]+)"',
            "package.json": r'"version"\s*:\s*"([^"]+)"',
            "Package.swift": r'(?m)version\s*[:=]\s*"(\d+\.\d+\.\d+)"',
            "pubspec.yaml": r'(?m)^version:\s*([0-9]+\.[0-9]+\.[0-9]+)'}
    for fn, pat in pats.items():
        try:
            m = re.search(pat, (p / fn).read_text(errors="replace"))
        except OSError:
            continue
        if m and _SEMVER.search(m.group(1)):
            return m.group(1)
    return None


def suggest_version(repo: str, ahead: int, subjects: list[str]) -> tuple[str | None, str | None]:
    """(current, suggested). Minor bump for 15+ commits or any feature-like message, else patch.
    Only a suggestion: no version file is edited."""
    tag = _git(repo, "describe", "--tags", "--abbrev=0")
    cur = tag if tag and _SEMVER.search(tag) else _manifest_version(repo)
    m = _SEMVER.search(cur or "")
    if not m:
        return None, None
    x, y, z = (int(g) for g in m.groups())
    minor = ahead >= MIN_AHEAD_BIG or any(_FEATURE.search(s) for s in subjects)
    return cur, (f"{x}.{y + 1}.0" if minor else f"{x}.{y}.{z + 1}")


# ---- inbox state sync ----------------------------------------------------------------
def _release_rows(root: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for it in inbox._state(root).values():
        if it.get("run") == RUN_TAG:
            out.setdefault(it["project"], []).append(it)
    for v in out.values():
        v.sort(key=lambda i: i.get("created") or "")
    return out


def _synced(root: Path, st: dict) -> dict:
    """Fold answered release items into a copy of the state (pure)."""
    st = json.loads(json.dumps(st))
    for proj, items in _release_rows(root).items():
        for it in items:
            if it.get("status") != "answered" or it["id"] in st["handled"]:
                continue
            when = (inbox._parse(it.get("answered_at")) or inbox._parse(it.get("created"))
                    or datetime.now()).date()
            a = it.get("answer")
            if a == "A":
                st["pushed"][proj] = when.isoformat()
            elif a == "B":
                st["snooze"][proj] = (when + timedelta(days=SNOOZE_DAYS)).isoformat()
            elif a == "C" and proj not in st["stopped"]:
                st["stopped"].append(proj)
            st["handled"].append(it["id"])
    return st


def _waiting(st: dict, proj: str, today: date) -> bool:
    if proj in st["stopped"]:
        return True
    try:
        if proj in st["snooze"] and today < date.fromisoformat(st["snooze"][proj]):
            return True
        if proj in st["pushed"] and today < date.fromisoformat(st["pushed"][proj]) + timedelta(days=PUSHED_WAIT_DAYS):
            return True
    except ValueError:
        pass
    return False


# ---- check ---------------------------------------------------------------------------
def _inspect(name: str, path: str, now: datetime) -> dict | None:
    if _skip_path(name, path) or not os.path.isdir(path) or not _is_repo_root(path):
        return None
    url = _git(path, "remote", "get-url", "origin")
    if not url:
        return None
    low = url.lower()
    if "suprxsidh/boredroom" in low or "suprasidh-een" in low:
        return None
    base = _base_ref(path)
    if not base:
        return None
    rng = f"{base}..HEAD"
    n = _git(path, "rev-list", "--count", rng)
    ahead = int(n) if n and n.isdigit() else 0
    if ahead < MIN_AHEAD_SMALL:
        return None
    stamps = (_git(path, "log", rng, "--format=%ct") or "").split()
    oldest = datetime.fromtimestamp(int(stamps[-1])) if stamps else now
    age = max((now - oldest).days, 0)
    if not (ahead >= MIN_AHEAD_BIG or age >= MIN_AGE_DAYS):
        return None
    subjects = (_git(path, "log", rng, "--format=%s") or "").splitlines()
    cur, sug = suggest_version(path, ahead, subjects)
    return {"project": name, "path": path, "ahead": ahead, "days": age, "current": cur,
            "suggested": sug, "personal": "suprxsidh" in low}


def candidates(root: Path, now: datetime | None = None) -> list[dict]:
    """Read-only. Repos that qualify, are not stopped or snoozed, and have no pending item."""
    t = now or datetime.now()
    st = _synced(root, load_state(root))
    pend = {i["project"] for i in inbox.pending(root) if i.get("run") == RUN_TAG}
    out, seen = [], set()
    for name, path in sorted(managers.project_paths(root).items()):
        real = os.path.realpath(path)
        if real in seen or name in pend or _waiting(st, name, t.date()):
            continue
        seen.add(real)
        try:
            if managers.is_een(root, name) or name in managers.FREELANCE:
                continue
            c = _inspect(name, path, t)
        except Exception:
            continue
        if c:
            out.append(c)
    return out


def question(c: dict) -> str:
    sug = f" Suggest v{c['suggested']} (a suggestion, no file edited)." if c.get("suggested") else ""
    acct = " Run gh auth switch --user suprxsidh first." if c.get("personal") else ""
    return f"{c['project']}: {c['ahead']} unpushed commits.{sug} Push to GitHub?{acct}"


def check(root: Path, now: datetime | None = None, dry_run: bool = False) -> list[dict]:
    """Queue one inbox item per qualifying repo. Returns the candidates found."""
    t = now or datetime.now()
    found = candidates(root, t)
    if dry_run:
        return found
    st = load_state(root)
    new = _synced(root, st)
    if new != st:
        save_state(root, new)
    for c in found:
        try:
            c["id"] = inbox.add(root, c["project"], "decide", question(c), OPTIONS,
                                size="big", run=RUN_TAG, now=t)
        except inbox.Refused:
            continue
    return found


def daily(root: Path, now: datetime | None = None) -> list[dict]:
    """check() at most once per calendar day."""
    t = now or datetime.now()
    st = load_state(root)
    if st.get("last_check") == t.date().isoformat():
        return []
    st["last_check"] = t.date().isoformat()
    save_state(root, st)
    return check(root, t)


def format_candidates(found: list[dict]) -> str:
    if not found:
        return "No repo needs a push reminder."
    lines = []
    for c in found:
        v = f"v{c['suggested']} (now {c['current']})" if c.get("suggested") else "no version found"
        lines.append(f"{c['project']}: {c['ahead']} unpushed, oldest {c['days']}d, suggest {v}")
    return "\n".join(lines)
