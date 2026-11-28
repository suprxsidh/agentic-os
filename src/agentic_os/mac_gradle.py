"""Mac Gradle runs for Kai's phone build route (gap G6).

A card is a phone prompt that only a signed tap answers. `propose` saves an `apk_build` card and runs
nothing. A yes starts Gradle in the background. After a passing `assembleDebug`, a separate
`apk_install` card asks to install over adb. Every step needs its own tap.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from agentic_os import builds

MIN_FREE_BYTES = builds.MIN_FREE_BYTES
GRADLE_TIMEOUT_S = 15 * 60
RSS_LIMIT_BYTES = 6 * 1024**3
POLL_S = 2.0
JAVA_HOME = "/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home"
APK_REL = "app/build/outputs/apk/debug/app-debug.apk"
TASKS = {"test": "testDebugUnitTest", "apk": "assembleDebug"}
SCRATCH_DIRS = ("build", "app/build", ".gradle")  # under <worktree>/phone/android; ~/.gradle stays
_KINDS = ("apk_build", "apk_install")
_ENV_KEEP = ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "ANDROID_HOME", "ANDROID_SDK_ROOT")
_RUN_LOCK = threading.Lock()  # one Gradle run at a time
_BUILD_NAMES = {"gradlew", "gradlew.bat", "gradle.properties", "local.properties", "settings.gradle",
                "settings.gradle.kts", "build.gradle", "build.gradle.kts"}
_BUILD_DIRS = ("gradle", "buildSrc")  # path parts that mark a build-logic folder
_BASE_REFS = ("main", "origin/main")
MAX_SHOWN = 8


# ---- probes (tests replace these; nothing real runs in tests) ---------------------------------

def _free_bytes() -> int:
    return shutil.disk_usage(Path.home()).free


def _ps_table() -> dict[int, tuple[int, int]]:
    """pid -> (ppid, rss bytes)."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,rss="], capture_output=True, text=True, timeout=10).stdout
    table = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            table[int(parts[0])] = (int(parts[1]), int(parts[2]) * 1024)
    return table


def _tree_pids(root: int, table: dict[int, tuple[int, int]]) -> list[int]:
    kids: dict[int, list[int]] = {}
    for pid, (ppid, _) in table.items():
        kids.setdefault(ppid, []).append(pid)
    out, todo = [], [root]
    while todo:
        p = todo.pop()
        if p in table or p == root:
            out.append(p)
        todo.extend(kids.get(p, []))
    return out


def _tree_rss(pid: int) -> int:
    """Total resident bytes of a process and all its children."""
    table = _ps_table()
    return sum(table[p][1] for p in _tree_pids(pid, table) if p in table)


def _kill_tree(proc) -> None:
    try:
        table = _ps_table()
        pids = _tree_pids(proc.pid, table)
    except Exception:
        pids = [proc.pid]
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # the run has its own session
    except (OSError, ProcessLookupError):
        pass
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass


def _supervise(proc, timeout: float, rss_of=_tree_rss, kill=_kill_tree, poll: float = POLL_S,
               limit: int = RSS_LIMIT_BYTES, clock=time.monotonic, sleep=time.sleep) -> str:
    """Wait for proc. Kill its tree over `limit` bytes or `timeout` seconds. Returns "", "memory" or "time"."""
    end = clock() + timeout
    while proc.poll() is None:
        try:
            if rss_of(proc.pid) > limit:
                kill(proc)
                return "memory"
        except Exception:
            pass  # a failed probe must not stop the build
        if clock() >= end:
            kill(proc)
            return "time"
        sleep(poll)
    return ""


def _run_process(argv: list[str], cwd: Path, env: dict, timeout: float = GRADLE_TIMEOUT_S):
    """Run argv with no shell, outside any sandbox. Returns (returncode, output tail, kill reason)."""
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
        reason = _supervise(proc, timeout)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
        out.seek(0, os.SEEK_END)
        size = out.tell()
        out.seek(max(0, size - 4000))
        tail = out.read().decode("utf-8", "replace")
    return proc.returncode, tail, reason


def _adb() -> str:
    """adb under launchd: its PATH is short, so look in the usual places too."""
    found = shutil.which("adb")
    if found:
        return found
    home = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
    for c in (f"{home}/platform-tools/adb" if home else "", "/opt/homebrew/bin/adb", "/usr/local/bin/adb",
              str(Path.home() / "Library/Android/sdk/platform-tools/adb")):
        if c and os.access(c, os.X_OK):
            return c
    return "adb"


def _adb_devices() -> list[str]:
    """Serials of devices in the `device` state."""
    out = subprocess.run([_adb(), "devices"], capture_output=True, text=True, timeout=30).stdout
    serials = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) == 2 and parts[1] == "device":
            serials.append(parts[0])
    return serials


def _adb_install(serial: str, apk: Path) -> tuple[bool, str]:
    r = subprocess.run([_adb(), "-s", serial, "install", "-r", str(apk)], capture_output=True, text=True,
                       timeout=180)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-300:]


def _spawn_thread(fn) -> None:
    threading.Thread(target=fn, daemon=True).start()


def _project_folder(brain_root: Path, project: str) -> Path | None:
    from agentic_os import managers
    path = managers.project_paths(brain_root).get(project)
    if not path:
        from agentic_os import room_router
        path = room_router.project_folder(brain_root, project)
    return Path(path) if path else None


# ---- cards ------------------------------------------------------------------------------------

def _android(job) -> Path:
    return Path(job.worktree) / "phone" / "android"


def _find_job(brain_root: Path, project: str, job_id: str):
    return next((j for j in builds.list_jobs(brain_root, project) if j.id == job_id), None)


def _newest_job(brain_root: Path, project: str):
    jobs = [j for j in builds.list_jobs(brain_root, project) if j.worktree and Path(j.worktree).is_dir()]
    return max(jobs, key=lambda j: (j.started, j.id)) if jobs else None


def _new_card(cards: dict, kind: str, job, task: str, now: float) -> str:
    cid = uuid.uuid4().hex[:8]
    cards[cid] = {"kind": kind, "project": job.project, "job_id": job.id, "round": job.round,
                  "issued": now, "expires": now + builds.card_ttl(kind), "used": False,
                  "task": task, "sent": False}
    return cid


def propose(brain_root: Path, project: str, task: str, now: float) -> str:
    """Save an apk_build card. Nothing runs before a tap."""
    if task not in TASKS:
        raise ValueError(f"unknown task {task!r}; use test or apk")
    job = _newest_job(brain_root, project)
    if job is None:
        raise ValueError(f"no build with a worktree for {project}")
    with builds._cards_lock(brain_root):
        cards = builds._load_cards(brain_root)
        for c in cards.values():  # an open twin is not doubled
            if (c.get("kind") == "apk_build" and c.get("job_id") == job.id and c.get("task") == task
                    and not c.get("used") and now <= float(c.get("expires", 0))):
                return f"A {task} build card for {project} is already waiting on your phone."
        _new_card(cards, "apk_build", job, task, now)
        builds._save_cards(brain_root, cards)
    what = "the unit tests" if task == "test" else "the app"
    return f"I put a card on your phone to build {what} for {project} on the Mac. Nothing runs until you tap."


def is_build_file(rel: str) -> bool:
    """True for a file that Gradle runs as code or reads as build config."""
    parts = Path(rel).parts
    name = parts[-1] if parts else ""
    return (name in _BUILD_NAMES or name.endswith((".gradle", ".gradle.kts", ".versions.toml"))
            or any(d in parts[:-1] for d in _BUILD_DIRS))


def changed_build_files(job) -> list[str] | None:
    """Build files the branch changed (committed vs main, plus uncommitted). None = git cannot say."""
    wt = job.worktree
    base = next((b for b in _BASE_REFS if builds._git_out(wt, "rev-parse", "--verify", "-q", b) is not None), None)
    if base is None:
        return None
    mb = builds._git_out(wt, "merge-base", "HEAD", base)
    diff = builds._git_out(wt, "diff", "--name-only", mb.strip()) if mb and mb.strip() else None
    status = builds._git_out(wt, "status", "--porcelain", "-uall")
    if diff is None or status is None:
        return None
    names = set(diff.split("\n"))
    for line in status.split("\n"):
        if len(line) > 3:
            names.add(line[3:].split(" -> ")[-1].strip().strip('"'))
    return sorted(n for n in names if n and is_build_file(n))


def _files_line(files: list[str] | None) -> str:
    if files is None:
        return "I could not check which build files changed. Treat them all as changed."
    if not files:
        return "No Gradle build files changed."
    shown = ", ".join(files[:MAX_SHOWN])
    more = f" and {len(files) - MAX_SHOWN} more" if len(files) > MAX_SHOWN else ""
    return f"Gradle runs these changed build files with no sandbox: {shown}{more}."


def _card_text(card: dict) -> str:
    project = card["project"]
    if card["kind"] == "apk_install":
        return (f"Install {APK_REL.rsplit('/', 1)[-1]} on your phone over USB? "
                f"Build passed for {project}. One phone must be plugged in.")
    what = "unit tests" if card.get("task") == "test" else "debug app"
    return (f"Build the {project} {what} on the Mac with Gradle? Up to 15 minutes, never pushed. "
            f"{_files_line(card.get('build_files'))}")


def pending_cards(brain_root: Path, now: float) -> list[dict]:
    """apk cards not yet sent. Marks each sent."""
    out = []
    with builds._cards_lock(brain_root):
        cards = builds._load_cards(brain_root)
        for cid, c in cards.items():
            if (isinstance(c, dict) and c.get("kind") in _KINDS and not c.get("sent") and not c.get("used")
                    and now <= float(c.get("expires", 0))):
                c["sent"] = True
                if c["kind"] == "apk_build":  # list build files now; answer() re-checks them at the tap
                    job = _find_job(brain_root, c["project"], c["job_id"])
                    c["build_files"] = changed_build_files(job) if job and job.worktree else None
                out.append({"kind": c["kind"], "to": c["project"], "text": _card_text(c), "id": cid})
        if out:
            builds._save_cards(brain_root, cards)
    return out


def _live_card(brain_root: Path, card_id: str, now: float) -> dict | None:
    c = builds._load_cards(brain_root).get(card_id)
    if not isinstance(c, dict) or c.get("kind") not in _KINDS or c.get("used") or now > float(c.get("expires", 0)):
        return None
    return c


def _set_used(brain_root: Path, card_id: str, used: bool) -> None:
    with builds._cards_lock(brain_root):
        cards = builds._load_cards(brain_root)
        if card_id in cards:
            cards[card_id]["used"] = used
            builds._save_cards(brain_root, cards)


# ---- run and clean up -------------------------------------------------------------------------

def cleanup(job, copied_props: bool = False) -> None:
    """Delete the build, app/build and .gradle dirs (never ~/.gradle) and the copied local.properties."""
    root = _android(job)
    for rel in SCRATCH_DIRS:
        d = root / rel
        if d.is_dir() and not d.is_symlink():
            shutil.rmtree(d, ignore_errors=True)
    props = root / "local.properties"
    if copied_props and props.is_file() and not props.is_symlink():
        props.unlink()


def result_file(brain_root: Path, project: str, job_id: str) -> Path:
    return builds.builds_dir(brain_root) / f"{project}-{job_id}.gradle.txt"  # not *.md: list_jobs skips it


def _gradle_env() -> dict:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env["JAVA_HOME"] = JAVA_HOME
    env["PATH"] = f"{JAVA_HOME}/bin:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin"
    return env


def _write_result(brain_root: Path, project: str, job_id: str, text: str) -> None:
    try:
        p = result_file(brain_root, project, job_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    except OSError:
        pass


def _run_gradle(brain_root: Path, card: dict, now: float) -> None:
    """Background body for a yes on apk_build. Holds _RUN_LOCK; always releases it."""
    project, job_id, task = card["project"], card["job_id"], card.get("task", "test")
    job = _find_job(brain_root, project, job_id)
    copied = False
    try:
        if job is None:
            return
        root = _android(job)
        dst = root / "local.properties"
        folder = _project_folder(brain_root, project)
        src = folder / "phone" / "android" / "local.properties" if folder else None
        if src is not None and src.is_file() and not dst.exists():
            shutil.copyfile(src, dst)
            copied = True
        argv = ["./gradlew", "--no-daemon", "-Dorg.gradle.jvmargs=-Xmx2g",
                "-Pkotlin.compiler.execution.strategy=in-process", TASKS[task]]
        rc, tail, reason = _run_process(argv, root, _gradle_env())
        apk = root / APK_REL
        passed = rc == 0 and not reason
        if reason == "memory":
            line = f"Gradle killed: over {RSS_LIMIT_BYTES // 1024**3} GB of memory."
        elif reason == "time":
            line = f"Gradle killed: over {GRADLE_TIMEOUT_S // 60} minutes."
        elif passed:
            line = f"Gradle {TASKS[task]} passed."
        else:
            line = f"Gradle {TASKS[task]} failed (exit {rc})."
        _write_result(brain_root, project, job_id, f"{line}\n\n{tail}")
        if passed and task == "apk" and apk.is_file():
            with builds._cards_lock(brain_root):  # keep the APK until he installs or skips
                cards = builds._load_cards(brain_root)
                _new_card(cards, "apk_install", job, "install", time.time())
                builds._save_cards(brain_root, cards)
        else:
            cleanup(job, copied)
            copied = False
    except Exception as e:
        _write_result(brain_root, project, job_id, f"Gradle run crashed: {type(e).__name__}")
        if job is not None:
            cleanup(job, copied)
    finally:
        _RUN_LOCK.release()


# ---- answer -----------------------------------------------------------------------------------

def answer(brain_root: Path, card_id: str, answer: str, now_iso: str, now: float,
           spawn=None) -> tuple[bool, str, str, str]:
    """A signed phone tap on an apk_* card. Returns (ok, line, say, spoken), like builds.answer_card."""
    from . import hands_spoken
    refuse = lambda t: (False, t, t, hands_spoken.cap(t, "I could not do that."))
    ok = lambda t: (True, t, t, hands_spoken.cap(t, ""))
    c = _live_card(brain_root, card_id, now)
    if c is None:
        return refuse("That build card is old.")
    project, kind = c["project"], c["kind"]
    job = _find_job(brain_root, project, c["job_id"])
    if job is None or not job.worktree or not Path(job.worktree).is_dir():
        return refuse("That build is gone. Ask me again.")
    if answer != "yes":
        cleanup(job, True)
        _set_used(brain_root, card_id, True)
        return ok(f"Skipped. I cleaned the {project} build folders.")
    if kind == "apk_build":
        if c.get("task") not in TASKS:
            return refuse("That card has no valid task.")
        if _free_bytes() < MIN_FREE_BYTES:
            return refuse("Less than 20 GB free on the Mac disk. Nothing ran.")
        if not (_android(job) / "gradlew").is_file():
            return refuse("This build has no phone/android/gradlew.")
        if "build_files" in c and changed_build_files(job) != c["build_files"]:
            _set_used(brain_root, card_id, True)  # the tap saw an old list: spend the card
            return refuse("The build files changed after the card. Nothing ran. Ask me again.")
        if not _RUN_LOCK.acquire(blocking=False):
            return refuse("A Gradle run is already going. Try again when it ends.")
        _set_used(brain_root, card_id, True)
        try:
            (spawn or _spawn_thread)(lambda: _run_gradle(brain_root, c, now))
        except Exception as e:
            _RUN_LOCK.release()
            _set_used(brain_root, card_id, False)
            return refuse(f"Could not start Gradle: {type(e).__name__}")
        return ok(f"Gradle started for {project}. It runs in the background.")
    # apk_install
    apk = _android(job) / APK_REL
    if not apk.is_file():
        return refuse("The APK is gone. Build again.")
    try:
        devices = _adb_devices()
    except Exception as e:
        return refuse(f"adb failed: {type(e).__name__}")
    if len(devices) != 1:
        n = "No phone" if not devices else f"{len(devices)} phones"
        return refuse(f"{n} found on adb. Plug in exactly one phone, then tap again.")
    try:
        done, out = _adb_install(devices[0], apk)
    except Exception as e:
        return refuse(f"adb install failed: {type(e).__name__}")
    if not done:  # a failed install ends the build: clean up, spend the card
        cleanup(job, True)
        _set_used(brain_root, card_id, True)
        return refuse(f"adb install failed: {out[-120:]}")
    cleanup(job, True)
    _set_used(brain_root, card_id, True)
    return ok(f"Installed on your phone. I cleaned the {project} build folders.")
