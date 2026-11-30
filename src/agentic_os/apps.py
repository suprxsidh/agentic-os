"""Kai app updater: check outdated apps, update one, add one to the list, open one.
The room router (room_router.py) picks the app and the kind. This file only checks the app
name against the registry and runs it. No code here reads his message. No model wording. Replies are fixed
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
_REPO = re.compile(r"^[\w.-]+/[\w.-]+$")
APP_DIRS = ("/Applications", "~/Applications", "/System/Applications",
            "/System/Applications/Utilities")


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


def find_app(apps: list[dict], name: str) -> dict | None:
    """The registry entry whose name or alias is exactly this name (the router gives the name)."""
    low = (name or "").strip().lower()
    if not low:
        return None
    for a in apps:
        if low in [a["name"].lower(), *[str(x).lower() for x in a.get("aliases", [])]]:
            return a
    return None


def installed_path(root: Path, name: str) -> str:
    """The .app folder for this name: the registry path, else an app of that exact name in the
    app folders. "" when none exists."""
    low = (name or "").strip().lower()
    if not low or "/" in low:
        return ""
    if (a := find_app(load_apps(root), low)) and a.get("app_path") and Path(a["app_path"]).is_dir():
        return a["app_path"]
    for d in APP_DIRS:
        try:
            for f in sorted(Path(d).expanduser().glob("*.app")):
                if f.stem.lower() == low:
                    return str(f)
        except OSError:
            continue
    return ""


def open_app(root: Path, name: str) -> dict:
    """Open an installed app with macOS `open -a`. Nothing else runs."""
    path = installed_path(root, name)
    if not path:
        return _reply(f"I do not find an app called {name}. I opened nothing.")
    rc, _, e = RUN(["open", "-a", path])
    label = Path(path).stem
    return _reply(f"Opened {label}." if rc == 0 else f"Could not open {label} (exit {rc}): {_first_line(e)}.")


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
def _is_running(app: dict) -> bool:
    p = app.get("app_path")
    if not p:
        return False
    rc, out, _ = RUN(["pgrep", "-f", f"{p}/Contents/MacOS"])
    return rc == 0 and bool(out.strip())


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


def _team_id(app_path: Path) -> str:
    """TeamIdentifier of a signed app, or "" when unsigned or ad-hoc signed."""
    rc, out, err = RUN(["codesign", "-dv", "--verbose=2", str(app_path)])
    if rc != 0:
        return ""
    m = re.search(r"^TeamIdentifier=(\S+)", f"{err}\n{out}", re.M)
    return "" if not m or m.group(1) == "not" else m.group(1)


def _check_signature(old_path: Path, built: Path) -> tuple[str | None, str]:
    """(refusal reply or None, note to add). Runs before anything is swapped."""
    rc, _, _ = RUN(["codesign", "--verify", "--deep", "--strict", str(built)])
    if rc != 0:
        return "The new version failed the signature check. Nothing changed.", ""
    old_id = _team_id(old_path) if old_path.exists() else ""
    new_id = _team_id(built)
    if not old_id:
        return None, " The installed app is ad-hoc signed, so I could only check the new file's signature, not who made it."
    if new_id != old_id:
        return (f"The new version is signed by team {new_id or 'none'}, but the installed app is "
                f"signed by team {old_id}. Nothing changed."), ""
    return None, ""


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
        refuse, sig_note = _check_signature(old_path, built)
        if refuse:
            return _reply(refuse)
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
    res["note"] += f" Old app is in {backup}.{sig_note}"
    return res


def check_all(root: Path) -> dict:
    """What is outdated: one line per listed app. Nothing runs but the version checks."""
    apps = load_apps(root)
    lines = [check_app(a)["line"] for a in apps]
    n = other_casks(apps)
    if n:
        lines.append(f"{n} other casks are outdated. I leave them alone.")
    return _reply(" ".join(lines) or "Your app list is empty.")


def start_update(root: Path, name: str, quote: str) -> dict:
    """Check one listed app. If an update exists, ask yes/no. Nothing is installed here."""
    app = find_app(load_apps(root), name)
    if not app:
        return _reply(f"{name} is not on my app list. Say add {name} to my list first.")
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
                       "tag": r["tag"], "quote": quote})
    return _reply(f"{name}: {r['installed']} installed, {r['new']} available.{run_note} "
                  "Update now? yes/no", choices=["Yes", "No"])


def waiting_row(root: Path) -> str:
    """One line for the router prompt: what the app updater waits for, or ""."""
    pend = pending_load(root)
    if not pend:
        return ""
    st, name = pend["stage"], pend.get("name") or (pend.get("entry") or {}).get("name", "")
    if st == "add_method":
        return (f"- [app] add {name} to the list: waiting for how it updates "
                "(brew + cask name, github + repo or app name, or manual)")
    what = {"update": f"update {name} {pend.get('from', '?')} to {pend.get('to', '?')}",
            "replace": f"replace {name} with the downloaded file (old app goes to backup)",
            "reopen": f"reopen {name}", "add_repo": f"use repo {pend.get('repo')} for {name}"}
    return f"- [app] {what.get(st, st)}"


def _add_entry(root: Path, name: str) -> dict:
    app_path = installed_path(root, name)
    entry = {"name": name, "aliases": [name.lower()], "method": "manual", "repo": "",
             "app_path": app_path, "bundle_id": ""}
    if app_path:
        try:
            with open(Path(app_path) / "Contents" / "Info.plist", "rb") as fh:
                entry["bundle_id"] = str(plistlib.load(fh).get("CFBundleIdentifier") or "")
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    return entry


def add_app(root: Path, name: str, how: str = "", value: str = "") -> dict:
    """Add an app in two turns. Turn 1 (no pending add for this app): ask how it updates, save
    nothing. Turn 2 (how = brew, github or manual, plus value): save it. Same ask-first rule
    as the old flow."""
    name = (name or "").strip(" \"'")
    if not name or "/" in name:
        return _reply("Which app should I add? Give me its name.")
    apps = load_apps(root)
    if any(a["name"].lower() == name.lower() for a in apps):
        pending_set(root, None)
        return _reply(f"{name} is already on the list.")
    pend = pending_load(root)
    if not (pend and pend.get("stage") == "add_method" and pend.get("name", "").lower() == name.lower()):
        pending_set(root, {"stage": "add_method", "name": name})
        return _reply(f"How does {name} update? Say: brew <cask name>, github <owner/repo or app name>, "
                      "or manual.")
    how, value = (how or "").strip().lower(), (value or "").strip()
    entry = _add_entry(root, name)
    if how == "brew" and re.fullmatch(r"[\w@.+-]+", value):
        entry.update(method="brew", cask=value)
    elif how == "github" and value:
        if _REPO.match(value):
            entry.update(method="github", repo=value)
        else:
            rc, out, _ = RUN(["gh", "search", "repos", value, "--limit", "1", "--json", "fullName,description"])
            try:
                hit = json.loads(out)[0] if rc == 0 else None
            except (ValueError, IndexError, TypeError):
                hit = None
            if not hit:
                pending_set(root, None)
                apps.append(entry)
                save_apps(root, apps)
                return _reply(f"I found no repo for {value}. I added {name} as manual: check it yourself.")
            pending_set(root, {"stage": "add_repo", "entry": entry, "repo": hit["fullName"]})
            return _reply(f"Top match: {hit['fullName']} ({str(hit.get('description') or '')[:80]}). "
                          "Is that the repo? yes/no", choices=["Yes", "No"])
    elif how != "manual":
        return _reply(f"I did not get how {name} updates. Say: brew <cask name>, "
                      "github <owner/repo or app name>, or manual.")
    apps.append(entry)
    save_apps(root, apps)
    pending_set(root, None)
    msg = {"brew": f"{name} added: Homebrew cask {entry.get('cask')}.",
           "github": f"{name} added: GitHub repo {entry.get('repo')}.",
           "manual": f"{name} added as manual. I will say to check it yourself."}[entry["method"]]
    return _reply(msg)


def answer_pending(root: Path, answer: str, today: date) -> dict:
    """His yes or no (the router gives exactly yes or no) to the one waiting app step."""
    pend = pending_load(root)
    if not pend:
        return _reply("Nothing was waiting for your yes on apps.")
    stage = pend["stage"]
    if stage == "add_method":
        return _reply(f"I still need to know how {pend['name']} updates: brew <cask>, github "
                      "<repo or app name>, or manual.")
    pending_set(root, None)
    if answer != "yes":
        return _reply("Okay, I leave it.")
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
    return _reply("I did not know that step, so I did nothing.")
