"""Kai app updater: "what's outdated", "update sonora", "add <app> to my list".
Code decides and runs everything; no model call and no model wording. Replies are fixed
strings built from what brew, gh and the app's Info.plist said. Success is claimed only
when the command exit code is 0 AND the installed version changed. Nothing runs without
his yes. No `brew update` unless he asks. The old app is moved to a backup folder, never
deleted. Registry: ~/brain/kai/apps.json (env KAI_APPS_FILE)."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

SEED = [
    {"name": "Sonora", "aliases": ["sonora"], "method": "brew", "cask": "sonora",
     "repo": "sonorahq/sonora", "app_path": "/Applications/Sonora.app", "bundle_id": ""},
    {"name": "Vorssaint", "aliases": ["vorssaint"], "method": "manual", "repo": "",
     "app_path": "/Applications/Vorssaint.app", "bundle_id": "com.vorssaint.utils"},
]
PENDING_MAX_MIN = 30
_YES = re.compile(r"^(yes|yeah|yep|y|sure|ok|okay|do it)$", re.I)
_NO = re.compile(r"^(no|nope|n|nah)$", re.I)
_CHECK = re.compile(r"\bwhat(?:'?s|\s+is|\s+are)\s+outdated\b|\boutdated\s+apps?\b|"
                    r"\bany\s+app\s+updates?\b|\bapp\s+updates?\b|\bcheck\s+(?:my\s+)?apps?\b", re.I)
_UPDATE = re.compile(r"^\W*(?:kai\b[,\s]*)?(?:(?:please|pls|can you|could you)\s+)?"
                     r"(?:update|upgrade)\s+(.+?)\W*$", re.I)
_ADD = re.compile(r"\badd\s+(.+?)\s+to\s+my\s+(?:app\s+)?list\b", re.I)
_REPO = re.compile(r"\b([\w.-]+/[\w.-]+)\b")


# ---- running commands (tests replace RUN) ----------------------------------------------------
def _run(cmd: list[str], timeout: int = 180) -> tuple[int, str, str]:
    exe = cmd[0]
    if "/" not in exe:
        stub = os.environ.get("KAI_STUB_BIN", "")  # tests: stub brew/gh first
        for d in ([stub] if stub else []) + ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]:
            if os.access(f"{d}/{exe}", os.X_OK):
                exe = f"{d}/{exe}"
                break
    env = {**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ENV_HINTS": "1",
           "PATH": "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")}
    try:
        p = subprocess.run([exe] + cmd[1:], capture_output=True, text=True, timeout=timeout, env=env)
        return p.returncode, p.stdout or "", p.stderr or ""
    except FileNotFoundError:
        return 127, "", f"{cmd[0]} not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError as exc:
        return 126, "", str(exc)


RUN = _run


# ---- registry --------------------------------------------------------------------------------
def registry_path(root: Path) -> Path:
    env = os.environ.get("KAI_APPS_FILE")
    return Path(env) if env else root / "kai" / "apps.json"


def load_apps(root: Path) -> list[dict]:
    p = registry_path(root)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict) and d.get("name")]
    except (OSError, ValueError):
        pass
    if not p.exists():
        save_apps(root, SEED)
        return [dict(d) for d in SEED]
    return []


def save_apps(root: Path, apps: list[dict]) -> None:
    p = registry_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(apps, indent=2) + "\n", encoding="utf-8")


def find_app(apps: list[dict], text: str) -> dict | None:
    low = text.lower()
    for a in apps:
        for n in [a["name"], *a.get("aliases", [])]:
            if re.search(rf"(?<![a-z0-9]){re.escape(n.lower())}(?![a-z0-9])", low):
                return a
    return None


# ---- versions --------------------------------------------------------------------------------
def installed_version(app: dict) -> str:
    p = Path(app.get("app_path") or "") / "Contents" / "Info.plist"
    try:
        with open(p, "rb") as fh:
            d = plistlib.load(fh)
        return str(d.get("CFBundleShortVersionString") or d.get("CFBundleVersion") or "")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""


def _vtuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v.split(",")[0]))


def is_newer(new: str, old: str) -> bool:
    a, b = _vtuple(new), _vtuple(old)
    return bool(a) and bool(b) and a > b


def _first_line(text: str) -> str:
    return next((ln.strip() for ln in text.splitlines() if ln.strip()), "no detail")[:140]


def brew_latest(cask: str) -> tuple[str | None, str]:
    """(new version or None when current, error text)."""
    rc, out, err = RUN(["brew", "outdated", "--cask", "--verbose", cask])
    if rc not in (0, 1):  # brew outdated exits 1 on some versions when something is outdated
        return None, f"brew failed (exit {rc}): {_first_line(err or out)}"
    for ln in out.splitlines():
        m = re.match(rf"\s*{re.escape(cask)}\b.*?(?:!=|<)\s*(\S+)", ln)
        if m:
            return m.group(1), ""
    return None, ""


def github_latest(repo: str) -> tuple[dict | None, str]:
    rc, out, err = RUN(["gh", "release", "view", "--repo", repo, "--json",
                        "tagName,publishedAt,assets"])
    if rc != 0:
        return None, f"gh failed (exit {rc}): {_first_line(err or out)}"
    try:
        d = json.loads(out)
        return (d, "") if isinstance(d, dict) and d.get("tagName") else (None, "gh gave no release")
    except ValueError:
        return None, "gh gave unreadable output"


def pick_asset(rel: dict) -> dict | None:
    items = [a for a in rel.get("assets") or [] if isinstance(a, dict)
             and str(a.get("name", "")).lower().endswith((".dmg", ".zip"))]
    items.sort(key=lambda a: (not a["name"].lower().endswith(".dmg"), a["name"]))
    return items[0] if items else None


def other_casks(apps: list[dict]) -> int:
    rc, out, _ = RUN(["brew", "outdated", "--cask", "--greedy"])
    mine = {a.get("cask") for a in apps if a.get("cask")}
    return len([ln for ln in out.splitlines() if ln.strip() and ln.split()[0] not in mine]) \
        if rc in (0, 1) else 0


def check_app(app: dict) -> dict:
    """{"app", "installed", "new" (str or ""), "line", "asset"}. Never acts."""
    name, cur = app["name"], installed_version(app)
    r = {"app": app, "installed": cur, "new": "", "asset": None, "tag": ""}
    method = app.get("method")
    if method == "brew" and app.get("cask"):
        new, err = brew_latest(app["cask"])
        if err:
            r["line"] = f"{name}: could not check. {err}."
        elif new:
            r.update(new=new, line=f"{name}: {cur or '?'} installed, {new} available.")
        else:
            r["line"] = f"{name}: current at {cur or '?'}."
    elif method == "github" and app.get("repo"):
        rel, err = github_latest(app["repo"])
        if err or not rel:
            r["line"] = f"{name}: could not check. {err}."
        else:
            tag = str(rel["tagName"])
            r["tag"] = tag
            if cur and is_newer(tag, cur):
                r.update(new=tag.lstrip("vV"), asset=pick_asset(rel),
                         line=f"{name}: {cur} installed, {tag.lstrip('vV')} available.")
            else:
                r["line"] = f"{name}: current at {cur or '?'}."
    else:
        r["line"] = f"{name}: check {name} yourself. I have no repo or cask for it (installed {cur or '?'})."
    return r


# ---- pending state (one yes, like builds) ----------------------------------------------------
def _pfile(root: Path) -> Path:
    from . import meeting

    return meeting._state_path(root, "pending-app.json")


def pending_load(root: Path) -> dict | None:
    try:
        d = json.loads(_pfile(root).read_text(encoding="utf-8"))
        if datetime.fromisoformat(d["t"]) < datetime.now() - timedelta(minutes=PENDING_MAX_MIN):
            return None
        return d if d.get("stage") else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def pending_set(root: Path, d: dict | None) -> None:
    f = _pfile(root)
    try:
        if d is None:
            f.unlink(missing_ok=True)
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**d, "t": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")
    except OSError:
        pass


def is_apps_turn(root: Path, text: str) -> bool:
    """True when this line belongs to the app updater (the ledger must not also save it)."""
    if pending_load(root) is not None:
        return True
    t = re.sub(r"\s+", " ", text or "").strip()
    if _CHECK.search(t) or _ADD.search(t):
        return True
    m = _UPDATE.match(t)
    return bool(m and find_app(load_apps(root), m.group(1)))


def _reply(note: str, **kw) -> dict:
    return {"picked": [], "answers": {}, "ranked": [], "actions": [], "note": note, **kw}


# ---- ledger ----------------------------------------------------------------------------------
def log_update(root: Path, app: dict, old: str, new: str, quote: str, today: date) -> None:
    """Ledger row (kind fact, his words) plus one line in kai/apps.md."""
    from . import record

    ctx = record.Ctx(root, today)
    line = f"- {today.isoformat()} {app['name']} {old} -> {new}"
    record.file_append(ctx, root / "kai" / "apps.md", line, "apps log")
    eid = os.urandom(4).hex()
    record._append_entries(root, [{
        "id": eid, "batch": eid, "t": datetime.now().isoformat(timespec="seconds"), "project": None,
        "kind": "fact", "quote": quote, "source": "room", "changes": ctx.changes,
        "snaps": record._save_snaps(root, ctx, eid), "undone": False}])


# ---- routes ----------------------------------------------------------------------------------
def check_route(root: Path, text: str) -> dict | None:
    if not _CHECK.search(text):
        return None
    apps = load_apps(root)
    lines = [check_app(a)["line"] for a in apps]
    n = other_casks(apps)
    if n:
        lines.append(f"{n} other casks are outdated. I leave them alone.")
    return _reply(" ".join(lines) or "Your app list is empty.")


def _is_running(app: dict) -> bool:
    p = app.get("app_path")
    if not p:
        return False
    rc, out, _ = RUN(["pgrep", "-f", f"{p}/Contents/MacOS"])
    return rc == 0 and bool(out.strip())


def update_route(root: Path, text: str) -> dict | None:
    m = _UPDATE.match(re.sub(r"\s+", " ", text).strip())
    if not m:
        return None
    app = find_app(load_apps(root), m.group(1))
    if not app:
        return None
    r = check_app(app)
    name = app["name"]
    if app.get("method") not in ("brew", "github") or not (app.get("cask") or app.get("repo")):
        return _reply(r["line"])
    if not r["new"]:
        return _reply(r["line"])
    run_note = " It is running now, and the update replaces it." if _is_running(app) else ""
    if app["method"] == "github" and not r["asset"]:
        return _reply(f"{name}: {r['installed']} installed, {r['new']} available, but the "
                      f"release has no .dmg or .zip file. Update {name} yourself.")
    pending_set(root, {"stage": "update", "name": name, "from": r["installed"], "to": r["new"],
                       "tag": r["tag"], "quote": text})
    return _reply(f"{name}: {r['installed']} installed, {r['new']} available.{run_note} "
                  "Update now? yes/no", choices=["Yes", "No"])


def _finish(root: Path, app: dict, old: str, new: str, quote: str, today: date, rc: int,
            err: str) -> dict:
    name = app["name"]
    now = installed_version(app)
    if rc != 0:
        return _reply(f"The update of {name} failed (exit {rc}): {_first_line(err)}. "
                      f"{name} stays at {now or old}.")
    if not now or now == old:
        return _reply(f"The command ended with exit 0, but {name} still shows {now or '?'}. "
                      "I do not call that updated.")
    try:
        log_update(root, app, old, now, quote, today)
    except Exception:
        pass
    if _is_running(app):
        pending_set(root, {"stage": "reopen", "name": name, "quote": quote})
        return _reply(f"{name} is now {now} (was {old}). It replaced the running copy. "
                      f"Reopen {name}? yes/no", choices=["Yes", "No"])
    return _reply(f"{name} is now {now} (was {old}).")


def _download(root: Path, app: dict, pend: dict, today: date) -> dict:
    rel, err = github_latest(app["repo"])
    asset = pick_asset(rel) if rel else None
    if not asset:
        return _reply(f"I could not get the {app['name']} release file. {err}".strip())
    scratch = Path(tempfile.mkdtemp(prefix="kai-app-"))
    rc, out, e = RUN(["gh", "release", "download", str(rel["tagName"]), "--repo", app["repo"],
                      "--pattern", asset["name"], "--dir", str(scratch)], 600)
    f = scratch / asset["name"]
    if rc != 0 or not f.is_file():
        shutil.rmtree(scratch, ignore_errors=True)
        return _reply(f"The download failed (exit {rc}): {_first_line(e or out)}. Nothing changed.")
    mb = f.stat().st_size / 1_000_000
    pending_set(root, {**pend, "stage": "replace", "file": str(f)})
    return _reply(f"Downloaded {f.name} ({mb:.1f} MB) to {scratch}. Replace "
                  f"{app['app_path']} with it? The old app goes to the backup folder. yes/no",
                  choices=["Yes", "No"])


def _replace(root: Path, app: dict, pend: dict, today: date) -> dict:
    f = Path(pend["file"])
    old_path = Path(app["app_path"])
    new_dir = Path(tempfile.mkdtemp(prefix="kai-app-new-"))
    mnt = None
    try:
        if f.suffix.lower() == ".zip":
            rc, _, e = RUN(["ditto", "-x", "-k", str(f), str(new_dir)])
            if rc != 0:
                return _reply(f"Unpacking failed (exit {rc}): {_first_line(e)}. Nothing changed.")
        else:
            mnt = Path(tempfile.mkdtemp(prefix="kai-mnt-"))
            rc, _, e = RUN(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(f)])
            if rc != 0:
                return _reply(f"Mounting failed (exit {rc}): {_first_line(e)}. Nothing changed.")
            src = next(iter(sorted(mnt.glob("*.app"))), None)
            if src is None:
                return _reply("The disk image holds no app. Nothing changed.")
            rc, _, e = RUN(["ditto", str(src), str(new_dir / src.name)])
            if rc != 0:
                return _reply(f"Copying failed (exit {rc}): {_first_line(e)}. Nothing changed.")
        built = next(iter(sorted(new_dir.glob("*.app"))), None)
        if built is None:
            return _reply("No .app inside the download. Nothing changed.")
        backup = root / "_app-backup" / today.isoformat()
        backup.mkdir(parents=True, exist_ok=True)
        dest = backup / old_path.name
        if dest.exists():
            dest = backup / f"{old_path.stem}-{datetime.now().strftime('%H%M%S')}.app"
        if old_path.exists():
            shutil.move(str(old_path), str(dest))
        try:
            shutil.move(str(built), str(old_path))
        except OSError as exc:
            if dest.exists():
                shutil.move(str(dest), str(old_path))  # put the old app back
            return _reply(f"Install failed: {exc}. The old app is back. Nothing changed.")
    finally:
        if mnt:
            RUN(["hdiutil", "detach", str(mnt)])
        shutil.rmtree(new_dir, ignore_errors=True)
        shutil.rmtree(f.parent, ignore_errors=True)
    res = _finish(root, app, pend["from"], pend["to"], pend["quote"], today, 0, "")
    res["note"] += f" Old app is in {backup}."
    return res


def _add_method(root: Path, text: str, pend: dict) -> dict:
    name = pend["name"]
    t = text.strip()
    low = t.lower()
    app_path = f"/Applications/{name}.app"
    if not Path(app_path).exists():
        app_path = ""
    entry = {"name": name, "aliases": [name.lower()], "method": "manual", "repo": "",
             "app_path": app_path, "bundle_id": ""}
    if app_path:
        try:
            with open(Path(app_path) / "Contents" / "Info.plist", "rb") as fh:
                entry["bundle_id"] = str(plistlib.load(fh).get("CFBundleIdentifier") or "")
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    apps = load_apps(root)
    if find_app(apps, name) and any(a["name"].lower() == name.lower() for a in apps):
        pending_set(root, None)
        return _reply(f"{name} is already on the list.")
    m = re.match(r"^(?:brew|cask|homebrew)\s+(?:cask\s+)?([\w@.+-]+)$", low)
    if m:
        entry.update(method="brew", cask=m.group(1))
    elif re.match(r"^(?:github|gh|repo)\b", low) or _REPO.search(t):
        rm = _REPO.search(t)
        if rm:
            entry.update(method="github", repo=rm.group(1))
        else:
            q = re.sub(r"^(?:github|gh|repo)\s*", "", t, flags=re.I).strip() or name
            rc, out, _ = RUN(["gh", "search", "repos", q, "--limit", "1", "--json", "fullName,description"])
            try:
                hit = json.loads(out)[0] if rc == 0 else None
            except (ValueError, IndexError, TypeError):
                hit = None
            if not hit:
                pending_set(root, None)
                apps.append(entry)
                save_apps(root, apps)
                return _reply(f"I found no repo for {q}. I added {name} as manual: check it yourself.")
            pending_set(root, {"stage": "add_repo", "entry": entry, "repo": hit["fullName"]})
            return _reply(f"Top match: {hit['fullName']} ({str(hit.get('description') or '')[:80]}). "
                          "Is that the repo? yes/no", choices=["Yes", "No"])
    # anything else (manual, no, skip, unclear) stores manual
    apps.append(entry)
    save_apps(root, apps)
    pending_set(root, None)
    msg = {"brew": f"{name} added: Homebrew cask {entry.get('cask')}.",
           "github": f"{name} added: GitHub repo {entry.get('repo')}.",
           "manual": f"{name} added as manual. I will say to check it yourself."}[entry["method"]]
    return _reply(msg)


def confirm_route(root: Path, text: str, today: date) -> dict | None:
    pend = pending_load(root)
    if not pend:
        return None
    bare = re.sub(r"[^\w\s]", "", re.sub(r"\s+", " ", text)).strip()
    stage = pend["stage"]
    if stage == "add_method":
        return _add_method(root, text, pend)
    pending_set(root, None)
    if _NO.match(bare):
        return _reply("Okay, I leave it.")
    if not _YES.match(bare):
        return None
    if stage == "add_repo":
        entry = {**pend["entry"], "method": "github", "repo": pend["repo"]}
        apps = load_apps(root)
        apps.append(entry)
        save_apps(root, apps)
        return _reply(f"{entry['name']} added: GitHub repo {pend['repo']}.")
    app = next((a for a in load_apps(root) if a["name"] == pend.get("name")), None)
    if not app:
        return _reply("That app is no longer on my list.")
    if stage == "reopen":
        rc, _, e = RUN(["open", "-a", app["app_path"] or app["name"]])
        return _reply(f"{app['name']} reopened." if rc == 0 else
                      f"Could not reopen {app['name']} (exit {rc}): {_first_line(e)}.")
    if stage == "update":
        if app["method"] == "brew":
            rc, out, err = RUN(["brew", "upgrade", "--cask", app["cask"]], 900)
            return _finish(root, app, pend["from"], pend["to"], pend["quote"], today, rc, err or out)
        if app["method"] == "github":
            return _download(root, app, pend, today)
    if stage == "replace":
        return _replace(root, app, pend, today)
    return None


def add_route(root: Path, text: str) -> dict | None:
    m = _ADD.search(text)
    if not m:
        return None
    name = re.sub(r"^(?:the\s+)?", "", m.group(1).strip(" \"'"), flags=re.I).strip()
    if not name:
        return None
    if any(a["name"].lower() == name.lower() for a in load_apps(root)):
        return _reply(f"{name} is already on the list.")
    pending_set(root, {"stage": "add_method", "name": name})
    return _reply(f"How does {name} update? Say: brew <cask name>, github <owner/repo or app name>, "
                  "or manual.")


def route(root: Path, text: str, today: date) -> dict | None:
    """Early route for the room. The confirm turn comes first."""
    got = confirm_route(root, text, today)
    if got is not None:
        return got
    t = re.sub(r"\s+", " ", text or "").strip()
    return add_route(root, t) or update_route(root, t) or check_route(root, t)
