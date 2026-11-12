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


# ---- push from the room (one yes, code runs git, never claims unverified success) -----
PERSONAL_OWNER = "suprxsidh"
_SECRET_NAME = re.compile(
    r"^(?:\.env(?!\.(?:example|sample|template|dist)$)(?:\..+)?|.+\.pem|.+\.p12|.+\.pfx|id_rsa.*|id_ed25519.*|"
    r".*credentials.*|(?:.+[-_.])?tokens?(?:[-_.][^/]*)?\.(?:json|txt|key|pickle|pkl|secret|env))$",
    re.I)
_GH_URL = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", re.I)


def _stub_bin() -> str:
    return os.environ.get("KAI_STUB_BIN", "")


def _exe(name: str) -> str:
    """Executable path: a stub dir (env KAI_STUB_BIN, tests only) wins over the system."""
    import shutil

    d = _stub_bin()
    if d and os.access(os.path.join(d, name), os.X_OK):
        return os.path.join(d, name)
    return shutil.which(name) or next((f"{p}/{name}" for p in ("/opt/homebrew/bin", "/usr/local/bin")
                                       if os.access(f"{p}/{name}", os.X_OK)), name)


def _run(cmd: list[str], timeout: int = 120) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as exc:
        return 126, "", str(exc)
    return r.returncode, r.stdout or "", r.stderr or ""


def secret_files(repo: str) -> list[str]:
    out = _git(repo, "ls-files") or ""
    return [p for p in out.splitlines() if _SECRET_NAME.match(os.path.basename(p))]


def _count(repo: str, *args: str) -> int | None:
    n = _git(repo, "rev-list", "--count", *args)
    return int(n) if n and n.isdigit() else None


def push_preflight(root: Path, project: str, path: str = "") -> dict:
    """Read-only checks for one push. {"ok": False, "reason": text} or {"ok": True, project, path,
    branch, ahead, dirty, slug, url, nothing (bool)}. Local refs only: no fetch."""
    path = path or managers.project_paths(root).get(project, "")
    no = lambda why: {"ok": False, "reason": why, "project": project}  # noqa: E731
    if not path:
        return no(f"I have no folder for {project}. Add a Path line to its note.")
    if managers.is_een(root, project) or project in managers.FREELANCE or _skip_path(project, path):
        return no(f"{project} is on my never-push list. I do not push it.")
    if not os.path.isdir(path) or not _is_repo_root(path):
        return no(f"{path} is not the root of a git repo.")
    url = _git(path, "config", "--get", "remote.origin.url") or ""
    if not url:
        return no(f"{project} has no origin remote. Nothing to push to.")
    m = _GH_URL.search(url)
    if not m:
        return no(f"The origin of {project} ({url}) is not a GitHub repo I know.")
    owner, repo = m.group(1), m.group(2)
    if owner.lower() != PERSONAL_OWNER:
        return no(f"The origin of {project} belongs to {owner}, not {PERSONAL_OWNER}. I do not push it.")
    if repo.lower() == "boredroom":
        return no("boredroom is a frozen archive. I never push to it.")
    branch = _git(path, "symbolic-ref", "--short", "-q", "HEAD")
    if not branch:
        return no(f"{project} is on a detached HEAD. Check out a branch first.")
    secrets = secret_files(path)
    if secrets:
        shown = ", ".join(secrets[:5]) + (f" and {len(secrets) - 5} more" if len(secrets) > 5 else "")
        return no(f"Refused: {project} tracks secret-looking files: {shown}. "
                  "Remove them from git first.")
    ref = f"refs/remotes/origin/{branch}"
    if _git(path, "rev-parse", "--verify", "-q", ref):
        ahead = _count(path, f"{ref}..HEAD")
    else:
        ahead = _count(path, "HEAD", "--not", "--remotes=origin")
    if ahead is None:
        return no(f"I could not count the commits of {project}.")
    dirty = len([ln for ln in (_git(path, "status", "--porcelain") or "").splitlines() if ln.strip()])
    return {"ok": True, "project": project, "path": path, "branch": branch, "ahead": ahead,
            "dirty": dirty, "slug": f"{owner}/{repo}", "url": url, "nothing": ahead == 0}


def push_confirm_text(pf: dict) -> str:
    n = pf["ahead"]
    line = (f"Push {n} commit{'s' if n != 1 else ''} of {pf['project']} ({pf['branch']}) "
            f"to github {pf['slug']}? yes/no")
    if pf.get("dirty"):
        one = pf["dirty"] == 1
        line += f" {pf['dirty']} uncommitted file{'' if one else 's'} {'stays' if one else 'stay'} local."
    return line


def _first_err(err: str, out: str = "") -> str:
    lines = [ln.strip() for ln in (err or out or "").splitlines() if ln.strip()]
    return " | ".join(lines[-4:])[:400] if lines else "no error text"


def push_run(root: Path, pf: dict) -> dict:
    """Run the push the user confirmed. Returns {"ok", "message"}. Success is claimed only
    when `git status -sb` and the local refs show ahead 0 afterwards."""
    project, path, branch = pf["project"], pf["path"], pf["branch"]
    fresh = push_preflight(root, project, path)  # the repo may have changed since the question
    if not fresh["ok"]:
        return {"ok": False, "message": fresh["reason"]}
    if fresh["branch"] != branch:
        return {"ok": False, "message": f"{project} moved to branch {fresh['branch']}. Ask me again."}
    rc, out, err = _run([_exe("gh"), "auth", "switch", "--user", PERSONAL_OWNER])
    if rc != 0:
        return {"ok": False, "message": f"I did not push. gh auth switch failed (exit {rc}): "
                                        f"{_first_err(err, out)}"}
    rc, out, err = _run([_exe("git"), "-C", path, "push", "origin", branch])
    if rc != 0:
        return {"ok": False, "message": f"The push failed (exit {rc}): {_first_err(err, out)}"}
    status = _git(path, "status", "-sb") or ""
    head = status.splitlines()[0] if status else ""
    left = push_preflight(root, project, path)
    left_n = left.get("ahead") if left["ok"] else None
    m = re.search(r"\[ahead (\d+)", head)
    if left_n != 0 or m:
        n = int(m.group(1)) if m else left_n
        return {"ok": False, "message": f"git push exited 0 but {project} still shows "
                                        f"{n if n is not None else 'unknown'} commits ahead ({head}). "
                                        "I do not call that pushed."}
    n = pf["ahead"]
    return {"ok": True, "pushed": n, "head": head,
            "message": f"Pushed {n} commit{'s' if n != 1 else ''} of {project} ({branch}) to "
                       f"github {pf['slug']}. Checked: git status says {head or 'level with origin'}."}


def answer_release_item(root: Path, project: str) -> str:
    """After a verified push: answer the pending release question for this repo as A."""
    for it in inbox.pending(root):
        if it.get("run") == RUN_TAG and it["project"] == project:
            res = inbox.answer(root, it["id"], "A", "room")
            return it["id"] if res.get("ok") else ""
    return ""
