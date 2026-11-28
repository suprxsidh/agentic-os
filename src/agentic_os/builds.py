"""Kai build jobs. One `key: value` file per job in <brain_root>/kai/builds/
named <project>-<id>.md. Open jobs (running, finished, failed) block Kai from
saying a project is done. No network."""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime
from dataclasses import dataclass, fields
from pathlib import Path

from agentic_os import dispatch, managers, progress
from agentic_os.managers import _check_name

WAITING = "waiting for you"  # a plan he has not said yes to; no branch, no process
NEEDS_APPROVAL = "needs approval"  # the build asked for one exact command; a tap on the phone answers
NEEDS_ANSWER = "needs answer"      # the build asked a question; a typed answer continues it
STATUSES = ("running", "finished", "failed", "ready", "stopped", "merged", WAITING, NEEDS_APPROVAL, NEEDS_ANSWER)
OPEN_STATUSES = ("running", "finished", "failed", NEEDS_APPROVAL, NEEDS_ANSWER)
_BUILD = re.compile(r"^\s*BUILD(?:\s+(sonnet|opus))?\s*:\s*(\S.*?)\s*$", re.I | re.S)


@dataclass
class Job:
    id: str
    project: str
    request: str
    status: str
    model: str = "sonnet"
    cap_usd: float = 0.0
    branch: str = ""
    worktree: str = ""
    pid: int = 0
    started: str = ""
    summary: str = ""
    pending_command: str = ""   # the one command the build asked to run (exact string, run as stored)
    pending_why: str = ""
    pending_question: str = ""
    spent_usd: float = 0.0      # cumulative over the first run and every resume
    round: int = 0              # how many runs have ended; a new round earns a new card
    fail_resumes: int = 0       # times a failing approved command was handed back to the build
    commits: int = -1           # commits on the job branch at the last end; -1 = unknown
    dirty: int = 0              # 1 = uncommitted changes in the worktree
    tests: str = ""             # best-effort test line from the build's final message
    last_output: str = ""       # last approved command output (max 4 KB) or his typed answer
    log: str = ""               # time-stamped approvals and results
    passed_sha: str = ""        # hash of the last command that passed (G5 guard)
    passed_tree: str = ""       # tree id (HEAD plus diff) when it passed
    passed_output: str = ""     # its output, handed back on a repeat ask
    passed_repeats: int = 0     # repeat asks at the same tree id


def builds_dir(brain_root: Path) -> Path:
    return brain_root / "kai" / "builds"


def _one_line(text: object) -> str:
    return re.sub(r"\s+", " ", str(text if text is not None else "")).strip()


def _path(brain_root: Path, project: str, job_id: str) -> Path:
    _check_name(project)
    _check_name(job_id)
    return builds_dir(brain_root) / f"{project}-{job_id}.md"


def render(j: Job) -> str:
    lines = [f"# Build: {j.project}-{j.id}"]
    lines += [f"{f.name}: {_one_line(getattr(j, f.name))}" for f in fields(Job)]
    return "\n".join(lines) + "\n"


def _num(raw, kind, default):
    try:
        return kind(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def parse(text: str) -> Job | None:
    """None when the text is not a usable job file."""
    vals: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#") or ":" not in line:
            continue
        key, _, val = line.partition(":")
        vals[key.strip()] = val.strip()
    try:
        if vals.get("status") not in STATUSES or not vals.get("id") or not vals.get("project"):
            return None
        return Job(id=vals["id"], project=vals["project"], request=vals.get("request", ""),
                   status=vals["status"], model=vals.get("model", "sonnet"),
                   cap_usd=float(vals.get("cap_usd") or 0), branch=vals.get("branch", ""),
                   worktree=vals.get("worktree", ""), pid=int(vals.get("pid") or 0),
                   started=vals.get("started", ""), summary=vals.get("summary", ""),
                   pending_command=vals.get("pending_command", ""), pending_why=vals.get("pending_why", ""),
                   pending_question=vals.get("pending_question", ""),
                   spent_usd=_num(vals.get("spent_usd"), float, 0.0), round=_num(vals.get("round"), int, 0),
                   fail_resumes=_num(vals.get("fail_resumes"), int, 0),
                   commits=_num(vals.get("commits"), int, -1), dirty=_num(vals.get("dirty"), int, 0),
                   tests=vals.get("tests", ""), last_output=vals.get("last_output", ""),
                   log=vals.get("log", ""), passed_sha=vals.get("passed_sha", ""),
                   passed_tree=vals.get("passed_tree", ""), passed_output=vals.get("passed_output", ""),
                   passed_repeats=_num(vals.get("passed_repeats"), int, 0))
    except ValueError:
        return None


def save_job(brain_root: Path, job: Job) -> None:
    p = _path(brain_root, job.project, job.id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(render(job))
    os.replace(tmp, p)


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _corrupt(p: Path, why: str) -> Job:
    stem = p.stem
    project, _, job_id = stem.rpartition("-")
    return Job(id=job_id or stem, project=project or stem, request="", status="failed",
               summary=f"unreadable job file {p.name}: {why}")


def _load(p: Path) -> Job:
    try:
        job = parse(p.read_text())
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return _corrupt(p, type(e).__name__)
    return job if job is not None else _corrupt(p, "bad format")


def list_jobs(brain_root: Path, project: str | None = None) -> list[Job]:
    """All jobs, oldest file name first. A corrupt file comes back as a failed job."""
    if project is not None:
        _check_name(project)
    d = builds_dir(brain_root)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.md")):
        job = _load(p)
        if project is None or job.project == project:
            out.append(job)
    return out


def open_jobs(brain_root: Path, project: str) -> list[Job]:
    """Jobs that block "done". A running job with a dead pid becomes failed (saved)."""
    out = []
    for job in list_jobs(brain_root, project):
        if job.status == "running" and not _alive(job.pid):
            job.status = "failed"
            job.summary = job.summary or "build process died"
            job.round += 1
            try:
                save_job(brain_root, job)
            except (OSError, ValueError):
                pass
        if job.status in OPEN_STATUSES:
            out.append(job)
    return out


def parse_build(reply: str) -> tuple[str, str] | None:
    """`BUILD: text` or `BUILD opus: text` -> (model, request). Else None."""
    m = _BUILD.match(reply or "")
    if not m:
        return None
    return (m.group(1) or "sonnet").lower(), _one_line(m.group(2))


CAPS = {"sonnet": 5, "opus": 10}
MAX_RUNNING = 2
MIN_FREE_BYTES = 20 * 10**9
ALLOWED_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash(git *)", "Bash(uv run pytest*)",
                 "Bash(python3 -m pytest*)", "Bash(npm test*)", "Bash(swift test*)",
                 "Bash(node --check*)")  # --check only parses a file; it never runs it
# `git -c k=v push`, `git --exec-path=.. ...`, `git -C x push` all put an option
# before the subcommand and dodge a plain `git push*` deny, so every
# option-first form is denied, plus any command line that names push at all.
DENIED_TOOLS = ("Bash(git -*)", "Bash(git *push*)", "Bash(git config*)", "Bash(git remote*)",
                "Bash(git push*)", "Bash(git checkout main*)", "Bash(git switch main*)",
                "Bash(git branch -f*)", "Bash(git reset --hard*)", "Bash(git worktree*)",
                "Bash(rm -rf*)")
RULES = ("Rules: work only on the current branch in this folder. Run the project's tests. "
         "Commit your work. Never push. "
         "Run each Bash command as its own simple call (git add, git commit -m, node --check, tests). "
         "Never chain commands with && or ; or |: a chain is denied when any part needs approval. "
         "Ask for a command only if a simple call was really denied (for example node tools/x.js). "
         "A node:test file runs with plain `node <file>`: never ask for `node --test`. "
         "Python tests run as `python -m pytest <file>` (the project's own venv is used): never ask for scripts, uv or a venv path. "
         "Then stop and end your final message with `NEEDS_COMMAND: <one exact command>` "
         "(one line per command, at most 5, in order) then `WHY: <one short line>`. "
         "Never ask again for a command that already passed: its output is in your brief. "
         "For Gradle, do not ask for a command: end with `DOUBT:` asking for the Mac step. "
         "If a doubt blocks you, end with exactly one line `DOUBT: <one question>`. "
         "Otherwise end with a 3-line summary.")
_DOUBT = re.compile(r"^\s*DOUBT:\s*(\S.*?)\s*$", re.M)
_NEEDS = re.compile(r"^\s*NEEDS_COMMAND:\s*(\S.*?)\s*$", re.M)
_WHY = re.compile(r"^\s*WHY:\s*(\S.*?)\s*$", re.M)
_TESTS = re.compile(r"\b(\d+ passed(?:, \d+ (?:failed|skipped|errors?|warnings?))*)")


def parse_markers(text: str) -> tuple[str, str, str]:
    """(command, why, question) from the build's final message. This is the model's output, not his
    speech. A command wins over a question. An old `DOUBT: May I run <cmd>` stays a question only."""
    found = _NEEDS.findall(text or "")
    if found:
        why = _WHY.findall(text)
        # Several lines (or one line chained with &&) are an ordered list of steps. It is the model's
        # output, not his speech; every step is still validated alone before anything runs.
        cmd = " && ".join(_one_line(f) for f in found)
        return cmd[:CMD_LIST_MAX], (_one_line(why[-1])[:200] if why else ""), ""
    return "", "", doubt_of(text)


def doubt_of(text: str) -> str:
    """The question in the last `DOUBT:` line of a job's final text, or ''."""
    found = _DOUBT.findall(text or "")
    return _one_line(found[-1])[:300] if found else ""


def _claude_binary() -> str:
    found = shutil.which("claude")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "claude"
    return str(fallback) if fallback.exists() else "claude"


_ENV_KEEP = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "TERM")


def _job_env() -> dict[str, str]:
    """Allowlist env: no provider keys, so claude uses the owner's login."""
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    front = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin"]
    env["PATH"] = os.pathsep.join(front + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p])
    return env


def project_python_env(wt: Path, env: dict) -> dict:
    """Use the project's own Python for `python -m pytest`: its .venv (found above the build worktree) and,
    for a src layout, the worktree's src first on the path, so tests run against the branch. No network."""
    out = dict(env)
    for base in [wt, *list(wt.parents)[:4]]:
        venv_bin = base / ".venv" / "bin"
        if (venv_bin / "python").exists():
            out["PATH"] = os.pathsep.join([str(venv_bin), out.get("PATH", "")])
            break
    if (wt / "src").is_dir():
        out["PYTHONPATH"] = os.pathsep.join([str(wt / "src"), out.get("PYTHONPATH", "")]).rstrip(os.pathsep)
    return out


def project_python_read_rules(wt: Path) -> list[str]:
    """Read-only access for the project's own venv and the Python it was made from (the sandbox hides home).
    Nothing is writable, and the network stays off."""
    q = dispatch._sbpl_string
    for base in [wt, *list(wt.parents)[:4]]:
        venv = base / ".venv"
        if (venv / "bin" / "python").exists():
            rules = [f'(allow file-read* (subpath "{q(venv.resolve())}"))']
            try:
                cfg = (venv / "pyvenv.cfg").read_text()
            except OSError:
                return rules
            for line in cfg.splitlines():
                if line.strip().startswith("home") and "=" in line:
                    home_bin = Path(line.split("=", 1)[1].strip()).resolve()
                    rules.append(f'(allow file-read* (subpath "{q(home_bin.parent)}"))')
            return rules
    return []


def _re_escape_sbpl(path: Path) -> str:
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", str(path))


def claude_sandbox_rules() -> list[str]:
    """Extra Seatbelt rules so the claude CLI itself runs inside the build sandbox.

    The dispatch profile hides the whole home dir. claude needs its own state
    dir, its config file, its binary and the login keychain. Settings, hooks
    and other files that the owner's later UNSANDBOXED claude would load and
    run stay unwritable (same reasoning as git hooks in the base profile).
    """
    home = Path.home().resolve()
    q = dispatch._sbpl_string
    rules = [
        f'(allow file-read* file-write* (subpath "{q(home / ".claude")}"))',
        f'(allow file-read* file-write* (regex #"^{_re_escape_sbpl(home)}/\\.claude\\.json"))',
        f'(allow file-read* (subpath "{q(home / ".local/share/claude")}"))',
        # Read-only: claude reads its login; a build must not rewrite keychains.
        f'(allow file-read* (subpath "{q(home / "Library/Keychains")}"))',
        f'(allow file-read* file-write* (subpath "{q(home / "Library/Caches/claude-cli-nodejs")}"))',
        # claude keeps its own scratch dir here, whatever TMPDIR says.
        f'(allow file-read* file-write* (subpath "/private/tmp/claude-{os.getuid()}"))',
        # The Bash tool's shell writes /tmp/claude-<hex>-cwd after every call. Blocked, it
        # turned every git add/commit into exit 1 and the model read that as "Bash is denied".
        '(allow file-read* file-write* (regex #"^/private/tmp/claude-[0-9a-f]+-cwd$"))',
    ]
    for name in ("hooks", "commands", "agents", "skills", "plugins", "output-styles"):
        rules.append(f'(deny file-write* (subpath "{q(home / ".claude" / name)}"))')
    for name in ("settings.json", "settings.local.json", "CLAUDE.md", "keybindings.json"):
        rules.append(f'(deny file-write* (literal "{q(home / ".claude" / name)}"))')
    return rules


def sandboxed_build_command(job: Job, brief: str, budget: float | None = None) -> tuple[list[str], dict[str, str]]:
    """(argv, env) for the build run, confined to the job's worktree.

    Network is web-only (HTTPS, DNS, loopback): claude must reach its API, and
    nothing else a build needs is more than HTTPS. ssh and odd ports are refused.
    """
    argv, sandbox_tmp = dispatch.confined_argv(
        build_command(job, brief, budget), Path(job.worktree),
        extra_rules=claude_sandbox_rules(), network=dispatch.NETWORK_WEB)
    env = _job_env()
    env["TMPDIR"] = str(sandbox_tmp)
    env["UV_CACHE_DIR"] = str(sandbox_tmp / "uv-cache")
    env["PIP_CACHE_DIR"] = str(sandbox_tmp / "pip-cache")
    env["npm_config_cache"] = str(sandbox_tmp / "npm-cache")
    # An empty value resets the helper list: git cannot use the keychain to push.
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="credential.helper",
               GIT_CONFIG_VALUE_0="", GIT_TERMINAL_PROMPT="0")
    return argv, env


def build_command(job: Job, brief: str, budget: float | None = None) -> list[str]:
    cap = CAPS[job.model] if budget is None else budget
    return [_claude_binary(), "-p", brief, "--model", job.model,
            "--max-budget-usd", f"{cap:g}",
            "--permission-mode", "acceptEdits",
            "--allowedTools", *ALLOWED_TOOLS,
            "--disallowedTools", *DENIED_TOOLS,
            "--output-format", "stream-json", "--verbose"]


# ---- stage file (shared progress tracker) ---------------------------------------------
STAGE_KIND = "kai-build"
STAGES = ["Plan", "Code", "Test", "Waiting for you", "Commit", "Done"]
_CODE_TOOLS = ("Edit", "Write", "NotebookEdit")
_log_stage = logging.getLogger(__name__)


def status_root() -> Path:
    env = os.environ.get("KAI_RUN_STATUS_DIR")
    return Path(env) if env else progress.DEFAULT_ROOT


def _stage_key(job: Job) -> str:
    return f"kai-{job.project}-{job.id}"


def _classify(tool_name: str, command: str = "") -> str | None:
    """Stage a tool call moves the build to, or None for no change."""
    if tool_name in _CODE_TOOLS:
        return "Code"
    if tool_name != "Bash":
        return None
    try:
        toks = shlex.split(command)
    except ValueError:
        toks = command.split()
    for i, t in enumerate(toks[:-1]):
        if t == "git" and toks[i + 1] == "commit":
            return "Commit"
    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if t == "pytest" or (t == "-m" and nxt == "pytest") or (t == "npm" and nxt == "test"):
            return "Test"
        if t == "node" and "test" in nxt.lower():
            return "Test"
    return None


def _stage(job: Job, stage: str) -> None:
    """Move the job to a stage (start the file if missing). A stage write never breaks a build."""
    try:
        root, key, now = status_root(), _stage_key(job), time.time()
        if progress.load(root, key) is None:
            progress.start(root, key, STAGE_KIND, job.request[:60], STAGES, stage, now)
        else:
            progress.move(root, key, stage, now)
    except (OSError, ValueError) as e:
        _log_stage.warning("stage write failed: %s", e)


def _stage_end(job: Job, result: str) -> None:
    _stage(job, "Done")
    try:
        progress.finish(status_root(), _stage_key(job), result, time.time())
    except (OSError, ValueError) as e:
        _log_stage.warning("stage write failed: %s", e)


def _stage_line(job: Job) -> str:
    """One timeline line for a card, or "" when the job has no stage file."""
    try:
        state = progress.load(status_root(), _stage_key(job))
        if state is None or not state["events"]:
            return ""
        now = time.time()
        if state["events"][-1]["stage"] == "Done":
            now = state["events"][-1]["at"]
            state = {**state, "events": state["events"][:-1]}
        return progress.timeline(state, now) if state["events"] else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _stage_of_line(job: Job, line: str) -> None:
    try:
        msg = json.loads(line)
        blocks = msg["message"]["content"] if msg.get("type") == "assistant" else []
        for b in blocks:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                inp = b.get("input") or {}
                stage = _classify(str(b.get("name")), str(inp.get("command", "")) if isinstance(inp, dict) else "")
                if stage:
                    _stage(job, stage)
    except (ValueError, KeyError, TypeError, AttributeError):
        pass


def _run_stream(argv: list[str], cwd: str, env: dict, on_line) -> tuple[int, str]:
    """Run argv, hand each stdout line to on_line as it arrives, return (exit code, all stdout)."""
    p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    lines = []
    for line in p.stdout:
        lines.append(line)
        on_line(line)
    p.wait()
    return p.returncode, "".join(lines)


def _result_of(out: str):
    """The last result record of a stream (or a plain one-record JSON output), else None."""
    found = None
    for line in out.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and (d.get("type") == "result" or ("result" in d and "type" not in d)):
            found = d
    return found


def _brief(request: str) -> str:
    return f"{request}\n\n{RULES}"


def _slug(request: str) -> str:
    words = re.findall(r"[a-z0-9]+", request.lower())
    return "-".join(words)[:30].strip("-") or "build"


def start_job(brain_root: Path, project: str, request: str, model: str, now: str,
              spawn=subprocess.Popen, folder: str | None = None) -> Job:
    _check_name(project)
    if model not in CAPS:
        raise ValueError(f"unknown model {model!r}")
    if managers.is_een(brain_root, project):
        raise PermissionError(f"{project} is a work project; Kai does not build it")
    path = folder or managers.project_paths(brain_root).get(project)
    if not path:  # no Path line: the same resolver the proposal step uses (import avoids a cycle)
        from . import room_router
        path = room_router.project_folder(brain_root, project)
    if not path:
        raise ValueError(f"no folder known for project {project}")
    if not dispatch.is_allowed_project_path(Path(path)):
        raise PermissionError(f"{path} is not in the build allowlist")
    if open_jobs(brain_root, project):
        raise RuntimeError(f"{project} already has an open build job")
    running = [j for j in list_jobs(brain_root)
               if j.status == "running" and _alive(j.pid)]
    if len(running) >= MAX_RUNNING:
        raise RuntimeError(f"{MAX_RUNNING} builds already running")
    if shutil.disk_usage(Path.home()).free < MIN_FREE_BYTES:
        raise RuntimeError("less than 20 GB free on disk")
    job_id = uuid.uuid4().hex[:8]
    branch = f"kai/{_slug(request)}-{job_id}"
    worktree = dispatch.create_dispatch_worktree(Path(path), job_id, branch=branch)
    job = Job(id=job_id, project=project, request=_one_line(request), status="running",
              model=model, cap_usd=float(CAPS[model]), branch=branch, worktree=str(worktree),
              pid=os.getpid(), started=now)
    save_job(brain_root, job)
    _stage(job, "Plan")
    try:
        proc = spawn([sys.executable, "-m", "agentic_os.builds", "run", project, job_id],
                     start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except BaseException as e:
        job.status = "failed"
        job.summary = f"could not start runner: {type(e).__name__}"
        try:
            save_job(brain_root, job)
        finally:
            _cleanup_worktree(Path(path), worktree, branch)
        raise
    fresh = next((j for j in list_jobs(brain_root, project) if j.id == job_id), job)
    if fresh.status == "running":
        fresh.pid = proc.pid
        save_job(brain_root, fresh)
    return fresh


def _cleanup_worktree(project_path: Path, worktree: Path, branch: str) -> None:
    for argv in (["git", "-C", str(project_path), "worktree", "remove", "--force", str(worktree)],
                 ["git", "-C", str(project_path), "branch", "-D", branch]):
        try:
            subprocess.run(argv, capture_output=True, text=True)
        except Exception:
            pass


def _command_of(pid: int) -> str:
    try:
        r = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                           capture_output=True, text=True)
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _find(brain_root: Path, project: str, job_id: str) -> Job:
    for j in list_jobs(brain_root, project):
        if j.id == job_id:
            return j
    raise ValueError(f"no job {project}-{job_id}")


def _git_out(worktree: str, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", worktree, *args],
                           capture_output=True, text=True, timeout=20)
    except Exception:
        return None
    return r.stdout if getattr(r, "returncode", 1) == 0 and isinstance(r.stdout, str) else None


def tree_id(worktree: str) -> str:
    """Hash of the worktree HEAD plus its diff and untracked files. Empty when git cannot say."""
    head = _git_out(worktree, "rev-parse", "HEAD")
    diff = _git_out(worktree, "diff", "HEAD")
    status = _git_out(worktree, "status", "--porcelain", "-uall")
    if head is None or diff is None or status is None:
        return ""
    return _sha(head.strip() + "\0" + diff + "\0" + status)


def _git_stats(job: Job) -> tuple[int, int]:
    """(commits on the job branch that no other branch has, 1 if uncommitted changes). (-1, 0) = unknown."""
    if not job.worktree or not job.branch or not os.path.isdir(job.worktree):
        return -1, 0
    n = _git_out(job.worktree, "rev-list", "--count", "HEAD", "--not",
                 f"--exclude={job.branch}", "--branches")  # relative to refs/heads: git ignores a refs/heads/ prefix here
    st = _git_out(job.worktree, "status", "--porcelain")
    try:
        return int((n or "").strip()), 1 if (st or "").strip() else 0
    except ValueError:
        return -1, 0


def stats_line(job: Job) -> str:
    if job.commits < 0:
        return ""
    bits = ["nothing committed" if job.commits == 0 else f"{job.commits} commit{'s' * (job.commits != 1)}"]
    if job.dirty:
        bits.append("uncommitted changes")
    if job.tests:
        bits.append(f"tests: {job.tests}")
    return ", ".join(bits)


def _log(job: Job, msg: str) -> None:
    job.log = _one_line(f"{job.log} ;; {datetime.now().isoformat(timespec='seconds')} {msg}".strip(" ;"))[-1500:]


# ---- proxy health: every claude run goes through :5588 (rolling-context) then :8787 (headroom) ----
PROXY_PORTS = ((5588, "rolling-context proxy"), (8787, "headroom proxy"))
PROXY_START = Path("~/.rolling-context/hooks/start-proxy.sh").expanduser()


class ProxyDown(RuntimeError):
    pass


def _port_up(port: int, timeout: float = 1.0) -> bool:
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _down_proxies() -> list[tuple[int, str]]:
    return [(p, n) for p, n in PROXY_PORTS if not _port_up(p)]


def _names(down: list[tuple[int, str]]) -> str:
    return ", ".join(f":{p} ({n})" for p, n in down)


def ensure_proxies(wait_s: float = 10.0) -> None:
    """Before a build: both proxies must answer. If one is down, run start-proxy.sh once, wait, recheck.
    Raises ProxyDown naming the real cause."""
    down = _down_proxies()
    if not down:
        return
    try:
        r = subprocess.run(["/bin/bash", str(PROXY_START)], capture_output=True, text=True, timeout=30,
                           stdin=subprocess.DEVNULL)
        started = f"start-proxy.sh exit {r.returncode}"
    except FileNotFoundError:
        raise ProxyDown(f"proxy down: {_names(down)} not answering, and {PROXY_START} was not found")
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ProxyDown(f"proxy down: {_names(down)} not answering, start-proxy.sh failed ({type(e).__name__})")
    deadline = time.monotonic() + wait_s
    while True:
        down = _down_proxies()
        if not down or time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    if down:
        raise ProxyDown(f"proxy down: {_names(down)} still not answering after {started}")


def _proxy_cause(text: str) -> str:
    """A claude run that died on a refused connection or a 502 fell through a dead proxy."""
    if "ECONNREFUSED" in text or re.search(r"\b502\b", text):
        down = _down_proxies()
        if down:
            return f"proxy down: {_names(down)}. "
    return ""


def run_job(brain_root: Path, project: str, job_id: str, notify, brief: str | None = None,
            _refused: bool = False) -> int:
    """Run (or, with `brief`, resume) the build. The $5/$10 cap is cumulative over every run."""
    job = _find(brain_root, project, job_id)
    marker = ("", "", "")
    refused_why = ""
    cost, subtype, ran = 0.0, "", False
    budget = CAPS.get(job.model, 5) - job.spent_usd
    try:
        if brief is not None and budget < 0.25:
            raise _CapHit(f"hit the ${CAPS[job.model]} cap")
        ensure_proxies()
        argv, env = sandboxed_build_command(job, brief if brief is not None else _brief(job.request), budget)
        if brief is not None:  # resumed after a yes or an answer: the build plans again
            st = progress.load(status_root(), _stage_key(job))
            if st and st["events"] and st["events"][-1]["stage"] == "Waiting for you":
                _stage(job, "Plan")
        returncode, stdout = _run_stream(argv, job.worktree, env, lambda ln: _stage_of_line(job, ln))
    except _CapHit as e:
        job.status, job.summary, code = "failed", str(e), 1
    except ProxyDown as e:
        job.status, job.summary, code = "failed", _one_line(str(e))[:300], 124
    except RuntimeError as e:  # no sandbox-exec: fail closed, never run unconfined
        job.status, job.summary, code = "failed", _one_line(f"build not confined: {e}")[:300], 125
    except FileNotFoundError:
        job.status, job.summary, code = "failed", "claude binary not found", 127
    except OSError as e:
        job.status, job.summary, code = "failed", f"could not run claude: {type(e).__name__}", 126
    else:
        code, ran = returncode, True
        out = stdout or ""
        data = _result_of(out)
        text = str(data.get("result", out)) if data else out
        if data:
            cost = _num(data.get("total_cost_usd"), float, 0.0)
            subtype = str(data.get("subtype") or "")
        marker = parse_markers(text) if code == 0 else ("", "", "")
        if marker[0]:  # a command that fails the check never becomes an Approve card
            checked, why = validate_steps(marker[0], Path(job.worktree))
            if checked is None:
                refused_why, marker = why, ("", "", "")
        tests = _TESTS.findall(text)
        if tests:
            job.tests = tests[-1]
        text = _one_line(text)[-300:]
        if code == 0:
            job.status, job.summary = "finished", text
            if marker[0]:
                job.status = NEEDS_APPROVAL
                job.pending_command, job.pending_why, job.pending_question = marker[0], marker[1], ""
            elif marker[2]:
                job.status = NEEDS_ANSWER
                job.pending_command, job.pending_why, job.pending_question = "", "", marker[2]
        else:
            job.status = "failed"
            job.summary = _one_line(f"{_proxy_cause(text)}claude exited with code {code}: {text}")[-300:]
            if "budget" in subtype:
                job.summary = f"hit the ${CAPS.get(job.model, 5)} cap. {text}"[-300:]
    job.spent_usd = round_usd(job.spent_usd + cost)
    job.round += 1
    if ran:
        job.commits, job.dirty = _git_stats(job)
    if refused_why and job.status == "finished":
        if _refused:  # asked twice: stop, say why
            job.status = "failed"
            job.summary = _one_line(f"build asked for a command that is not allowed: {refused_why}")[:300]
            save_job(brain_root, job)
        else:  # tell the build why, once, and let it carry on without that command
            job.status = "running"
            _log(job, f"refused its command: {refused_why}")
            save_job(brain_root, job)
            base = brief if brief is not None else _brief(job.request)  # keep what the build already knew
            return run_job(brain_root, project, job_id, notify, _refused=True, brief=(
                f"{base}\n\nYour last NEEDS_COMMAND was refused: {refused_why} "
                f"Do not ask for it again. Finish the work another way, or end with one allowed "
                f"command, or a `DOUBT:` line."))
    if job.status == NEEDS_APPROVAL and job.passed_sha and job.passed_sha == _sha(job.pending_command) \
            and job.passed_tree and job.passed_tree == tree_id(job.worktree):
        # G5: this command already passed at this exact tree. No card.
        job.passed_repeats += 1
        cmd = job.pending_command
        job.pending_command = job.pending_why = ""
        if job.passed_repeats >= 3:
            job.status = "failed"
            job.summary = _one_line(f"build asked for a passed command {job.passed_repeats} times: {cmd}")[:300]
            save_job(brain_root, job)
        else:
            job.status = "running"
            _log(job, f"repeat ask for passed command {cmd!r}: resumed with saved output")
            save_job(brain_root, job)
            base = brief if brief is not None else _brief(job.request)
            return run_job(brain_root, project, job_id, notify, _refused=_refused, brief=(
                f"{base}\n\nThe command `{cmd}` already passed at this exact tree. Its output "
                f"(cut to 4 KB):\n{_truncate(job.passed_output)}\n"
                f"Do not ask for it again. Finish the work, or change the code first."))
    save_job(brain_root, job)
    if job.status in (NEEDS_APPROVAL, NEEDS_ANSWER):
        _stage(job, "Waiting for you")
    elif job.status in ("finished", "failed", "stopped"):
        _stage_end(job, "done" if job.status == "finished" else job.status)
    doubt = marker[2]
    if doubt:  # the job has a question: it comes back as the manager's ask, in the room
        try:
            managers.set_ask(brain_root, project, f"My build has a doubt: {doubt}")
        except (OSError, ValueError):
            pass
    try:
        if job.status == NEEDS_APPROVAL:
            msg = f"Build needs approval: {job.pending_command}"
        else:
            msg = f"Build needs you: {doubt}" if doubt else f"Build {job.status}: {job.request[:80]}"
        notify(f"Kai: {project}", msg)
    except Exception:
        pass
    try:
        from . import ntfy
        if doubt or job.status == NEEDS_APPROVAL:
            ntfy.alert_ask()
        elif job.status == "failed":
            ntfy.alert_failed()
        else:
            ntfy.alert_done()
    except Exception:
        pass
    return code


class _CapHit(Exception):
    pass


def round_usd(x: float) -> float:
    return round(float(x), 4)


# ---- phone approval: validate, run in the sandbox, resume -----------------------------
CMD_TIMEOUT_S = 120
OUT_MAX = 4096
_META = set(";|&<>$`\n\r()\\")
_GIT_SUBS = {"status", "diff", "log", "add", "commit", "checkout"}
_GIT_BAD = ("-c", "-C", "--exec-path", "--git-dir", "--work-tree", "--upload-pack", "--receive-pack",
            "--config", "--output", "--ext-diff", "--no-index")
_PLAIN = {"node", "python3", "python", "pytest", "ruff"}
_SCRIPT = re.compile(r"^[A-Za-z0-9:_-]+$")


MAX_STEPS = 5
CMD_LIST_MAX = 400


def split_steps(cmd: str) -> tuple[list[str] | None, str]:
    """Split on `&&` outside quotes. Any other shell character outside quotes is refused. Inside quotes a
    newline or backslash is refused; other characters pass here (no shell runs) and `_check_step` limits
    them to a git commit message."""
    if not isinstance(cmd, str) or not cmd.strip():
        return None, "There is no command."
    bad = "The command has a shell character (; | & > < $ ` or a bracket). Only plain commands joined by && run."
    steps, cur, q, i = [], [], "", 0
    while i < len(cmd):
        ch = cmd[i]
        if q:
            if ch in "\n\r\\":
                return None, bad
            if ch == q:
                q = ""
            cur.append(ch)
        elif ch in "'\"":
            q = ch
            cur.append(ch)
        elif ch == "&" and cmd[i + 1:i + 2] == "&" and cmd[i + 2:i + 3] != "&":
            steps.append("".join(cur).strip())
            cur, i = [], i + 1
        elif ch in _META:
            return None, bad
        else:
            cur.append(ch)
        i += 1
    if q:
        return None, "The command has an open quote."
    steps.append("".join(cur).strip())
    if not all(steps):
        return None, "There is an empty step."
    return steps, ""


def validate_command(cmd: str, worktree: Path) -> tuple[list[str] | None, str]:
    """(argv, "") when `cmd` is one allowed command with every path inside the worktree, else
    (None, plain reason). No shell is ever used, so no metacharacter is accepted."""
    if isinstance(cmd, str) and len(cmd) > 300:
        return None, "The command is too long."
    steps, why = split_steps(cmd)
    if steps is None:
        return None, why
    if len(steps) != 1:
        return None, "Only one plain command runs here."
    return _check_step(steps[0], worktree)


def validate_steps(cmd: str, worktree: Path) -> tuple[list[list[str]] | None, str]:
    """(argv list, "") for an ordered list of steps joined by &&; every step passes `_check_step`."""
    if isinstance(cmd, str) and len(cmd) > CMD_LIST_MAX:
        return None, "The command list is too long."
    steps, why = split_steps(cmd)
    if steps is None:
        return None, why
    if len(steps) > MAX_STEPS:
        return None, f"More than {MAX_STEPS} steps."
    out = []
    for n, st in enumerate(steps, 1):
        if len(st) > 300:
            return None, f"Step {n} is too long."
        argv, why = _check_step(st, worktree)
        if argv is None:
            return None, why if len(steps) == 1 else f"Step {n}: {why}"
        out.append(argv)
    return out, ""


def _check_step(cmd: str, worktree: Path) -> tuple[list[str] | None, str]:
    if not cmd.strip():
        return None, "There is no command."
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return None, "The command has an open quote."
    if not argv:
        return None, "There is no command."
    head, rest = argv[0], argv[1:]
    msg_at = {k + 1 for k, a in enumerate(rest) if a == "-m"} if head == "git" and rest[:1] == ["commit"] else set()
    for k, a in enumerate(rest):
        if any(ch in _META for ch in a) and k not in msg_at:
            return None, "The command has a shell character (; | & > < $ ` or a bracket). Only plain commands run."
    if head == "git":
        if not rest or rest[0] not in _GIT_SUBS:
            return None, "Only git status, diff, log, add, commit and checkout -b are allowed."
        if any(a in _GIT_BAD or a.startswith(tuple(b + "=" for b in _GIT_BAD)) for a in rest):
            return None, "That git option is not allowed."
        if rest[0] == "checkout" and not (len(rest) == 3 and rest[1] == "-b"):
            return None, "Only git checkout -b <new branch> is allowed."
    elif head == "npm":
        if rest[:1] == ["test"]:
            pass
        elif rest[:1] == ["run"] and len(rest) >= 2 and _SCRIPT.match(rest[1]):
            pass
        else:
            return None, "Only npm test and npm run <script> are allowed (no network, no install)."
    elif head in _PLAIN:
        if head == "node" and rest[:1] == ["--check"]:
            if len(rest) != 2:
                return None, "node --check takes one script file."
        elif head == "node" and any(a.startswith("-") for a in rest):
            return None, "node runs a script file with no options. To run node:test tests, ask for `node <file>` with no flag."
        if head in ("python", "python3"):
            if rest[:2] in (["-m", "pytest"], ["-m", "ruff"]):
                pass
            elif not rest or rest[0].startswith("-"):
                return None, "python runs a script file or -m pytest only."
    else:
        return None, f"{head!r} is not an allowed command. Allowed: python -m pytest <file>, pytest <file>, node <file>, npm test, npm run <script>, ruff, and simple git."
    wt = worktree.resolve()
    for k, a in enumerate(rest):
        if k in msg_at:  # a commit message is text, not a path
            continue
        if a.startswith("-"):
            if "=" not in a:
                continue
            a = a.split("=", 1)[1]
            if not a:
                continue
        if a.startswith("~"):
            return None, f"{a!r} points outside the build folder."
        try:
            r = (wt / a).resolve()
        except (OSError, RuntimeError):
            return None, f"{a!r} cannot be resolved."
        if r != wt and wt not in r.parents:
            return None, f"{a!r} is outside the build folder (worktree)."
    return argv, ""


def _truncate(text: str) -> str:
    t = text or ""
    return t if len(t) <= OUT_MAX else t[-OUT_MAX:]


def run_approved_command(brain_root: Path, job: Job, cmd: str, runner=subprocess.run) -> tuple[bool, str]:
    """Run the approved command list: only the string stored in the job, every step validated again before
    the first runs, no shell, each step inside the sandbox (writes to the worktree and temp only, no
    network), 120 s per step, in order, stop at the first non-zero exit. Output cut to 4 KB and saved."""
    if not job.pending_command or cmd != job.pending_command:
        return False, "That is not the approved command."
    wt = Path(job.worktree)
    argvs, why = validate_steps(cmd, wt)
    if argvs is None:
        return False, why
    env = project_python_env(wt, _job_env())
    exes = []
    for argv in argvs:
        exe = shutil.which(argv[0], path=env["PATH"])
        if not exe:
            return False, f"{argv[0]} is not installed."
        exes.append(exe)
    names = split_steps(cmd)[0]
    n = len(argvs)
    parts, rc = [], 0
    for i, (exe, argv) in enumerate(zip(exes, argvs), 1):
        try:
            sbx, sandbox_tmp = dispatch.confined_argv([exe, *argv[1:]], wt, extra_rules=project_python_read_rules(wt),
                                                      network=dispatch.NETWORK_NONE)
        except (RuntimeError, OSError) as e:
            return False, _one_line(f"not confined: {e}")[:200]
        step_stage = _classify("Bash", names[i - 1])
        if step_stage:
            _stage(job, step_stage)
        env["TMPDIR"] = str(sandbox_tmp)
        env["npm_config_cache"] = str(sandbox_tmp / "npm-cache")
        env["AGENTIC_BUILD_SANDBOX"] = "1"  # tests can tell they run confined (see tests/conftest.py)
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="credential.helper",
                   GIT_CONFIG_VALUE_0="", GIT_TERMINAL_PROMPT="0")
        try:
            r = runner(sbx, cwd=str(wt), capture_output=True, text=True, env=env, timeout=CMD_TIMEOUT_S,
                       shell=False, stdin=subprocess.DEVNULL)
            rc = r.returncode
            out = _truncate((r.stdout or "") + (r.stderr or ""))
        except subprocess.TimeoutExpired as e:
            rc, out = -1, _truncate(f"timed out after {CMD_TIMEOUT_S} s. " + str(e.stdout or ""))
        except OSError as e:
            rc, out = -1, f"could not run: {type(e).__name__}"
        parts.append(out if n == 1 else f"[{i}/{n}] {names[i - 1]}\n{out}")
        fresh = next((j for j in list_jobs(brain_root, job.project) if j.id == job.id), job)
        _log(fresh, f"ran {names[i - 1]!r} rc={rc}")
        fresh.last_output = _truncate(_one_line("\n".join(parts)))
        save_job(brain_root, fresh)
        if rc != 0:
            if n == 1:
                return False, f"exit {rc}: {out}"
            return False, f"step {i} of {n} failed ({names[i - 1]}): exit {rc}: " + _truncate(out)[-3500:]
    return True, _truncate("\n".join(parts))


def resume_brief(job: Job, output: str | None = None) -> str:
    out = _truncate(output if output is not None else job.last_output)
    return (f"{job.request}\n\nThe command `{job.pending_command}` was approved and ran. "
            f"Its output (cut to 4 KB):\n{out}\n\nNow finish the work, run the tests and commit. "
            f"If a step above was a git commit, it is already done: do not repeat it.\n\n{RULES}")


def answer_brief(job: Job) -> str:
    return (f"{job.request}\n\nYou asked: {job.pending_question}\nHis answer: {job.last_output}\n\n"
            f"Continue, finish the work, run the tests and commit.\n\n{RULES}")


MAX_FAIL_RESUMES = 4  # a build may be handed failing test output this many rounds before it stops


def _ran_and_failed(out: str) -> bool:
    """True when the command ran and exited non-zero (output is useful to the build); false when it never ran."""
    return out.startswith("exit ") or (out.startswith("step ") and " failed (" in out[:60])


def approve_and_resume(brain_root: Path, project: str, job_id: str, notify) -> int:
    """Runner for an approved command: run it, then resume the build in the same worktree and branch."""
    job = _find(brain_root, project, job_id)
    cmd = job.pending_command
    ok, out = run_approved_command(brain_root, job, cmd)
    job = _find(brain_root, project, job_id)
    if not ok and _ran_and_failed(out) and job.fail_resumes < MAX_FAIL_RESUMES:
        # A failing test is information, not the end: hand the output back and let the build fix it.
        job.fail_resumes += 1
        job.round += 1
        brief = resume_brief(job, out) + "\nThe command failed (non-zero exit). Read the output, fix the cause, run it again."
        job.pending_command = job.pending_why = ""
        save_job(brain_root, job)
        return run_job(brain_root, project, job_id, notify, brief=brief)
    if not ok:
        job.status, job.summary = "failed", _one_line(f"approved command failed: {out}")[:300]
        job.pending_command = job.pending_why = ""
        job.round += 1
        job.commits, job.dirty = _git_stats(job)
        save_job(brain_root, job)
        _stage_end(job, "failed")
        try:
            notify(f"Kai: {project}", f"Build stopped: the approved command failed.")
        except Exception:
            pass
        return 1
    brief = resume_brief(job, out)
    new_sha = _sha(cmd)
    job.passed_repeats = job.passed_repeats if job.passed_sha == new_sha else 0
    job.passed_sha, job.passed_tree, job.passed_output = new_sha, tree_id(job.worktree), _truncate(out)
    job.pending_command = job.pending_why = ""
    save_job(brain_root, job)
    return run_job(brain_root, project, job_id, notify, brief=brief)


def resume_after_answer(brain_root: Path, project: str, job_id: str, notify) -> int:
    job = _find(brain_root, project, job_id)
    brief = answer_brief(job)
    job.pending_question = ""
    save_job(brain_root, job)
    return run_job(brain_root, project, job_id, notify, brief=brief)


def _spawn_runner(brain_root: Path, job: Job, verb: str, spawn) -> None:
    """Start the detached runner; on failure put the job back and re-raise."""
    proc = spawn([sys.executable, "-m", "agentic_os.builds", verb, job.project, job.id],
                 start_new_session=True, stdin=subprocess.DEVNULL,
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fresh = next((j for j in list_jobs(brain_root, job.project) if j.id == job.id), job)
    if fresh.status == "running":
        fresh.pid = proc.pid
        save_job(brain_root, fresh)


def answer_question(brain_root: Path, project: str, job_id: str, text: str, spawn=None) -> tuple[bool, str]:
    """His typed answer to a build question: store it and resume the build. Once per question."""
    spawn = spawn or subprocess.Popen
    job = next((j for j in list_jobs(brain_root, project) if j.id == job_id), None)
    if job is None or job.status != NEEDS_ANSWER:
        return False, "That build question is old."
    answer = _one_line(text)[:500]
    if not answer:
        return False, "I heard no answer."
    job.status, job.last_output, job.pid = "running", answer, os.getpid()
    _log(job, f"answered {answer!r}")
    save_job(brain_root, job)
    try:
        _spawn_runner(brain_root, job, "resume", spawn)
    except Exception as e:
        job.status = NEEDS_ANSWER
        save_job(brain_root, job)
        return False, f"Could not continue the build: {type(e).__name__}"
    return True, f"Sent your answer. The {project} build continues."


def ask_approval(brain_root: Path, job_id: str, command: str | list[str], why: str) -> Job:
    """Put an existing job into `needs approval` (for `agentic build-ask`). A new round means a new card."""
    job = next((j for j in list_jobs(brain_root) if j.id == job_id), None)
    if job is None:
        raise ValueError(f"no job {job_id}")
    if not isinstance(command, str):  # a list of steps is stored as one `a && b` string; the card sha binds it
        command = " && ".join(_one_line(c) for c in command)
    job.status, job.pending_command, job.pending_why = NEEDS_APPROVAL, _one_line(command), _one_line(why)
    job.pending_question = ""
    job.round += 1
    save_job(brain_root, job)
    return job


# ---- room v2: a plan waits for his yes, then it becomes a real job --------------
def waiting_jobs(brain_root: Path, project: str | None = None) -> list[Job]:
    return [j for j in list_jobs(brain_root, project) if j.status == WAITING]


def propose_job(brain_root: Path, project: str, change: str, plan: str, now: str) -> Job:
    """Save a plan as a job file with status "waiting for you". Nothing runs. An older
    waiting plan of the same project is replaced. The request holds the change and the plan."""
    _check_name(project)
    for old in waiting_jobs(brain_root, project):
        old.status, old.summary = "stopped", "replaced by a newer plan"
        save_job(brain_root, old)
        _stage_end(old, "stopped")
    job = Job(id=uuid.uuid4().hex[:8], project=project,
              request=_one_line(f"{change} | Plan: {plan}")[:1500], status=WAITING,
              model="sonnet", cap_usd=float(CAPS["sonnet"]), started=now)
    save_job(brain_root, job)
    _stage(job, "Plan")
    return job


def drop_proposal(brain_root: Path, project: str) -> bool:
    jobs = waiting_jobs(brain_root, project)
    for j in jobs:
        j.status, j.summary = "stopped", "he said no"
        save_job(brain_root, j)
        _stage_end(j, "stopped")
    return bool(jobs)


def start_waiting(brain_root: Path, project: str, now: str, spawn=None,
                  folder: str | None = None) -> Job:
    """He said yes: start the waiting plan through start_job (branch only, $5 cap, all its
    checks). Raises what start_job raises, and then the plan stays waiting."""
    jobs = waiting_jobs(brain_root, project)
    if not jobs:
        raise ValueError(f"no plan is waiting for {project}")
    plan = jobs[-1]
    if spawn is None:
        spawn = lambda *a, **k: subprocess.Popen(*a, **k)  # looked up at call time
    job = start_job(brain_root, project, plan.request, "sonnet", now, spawn=spawn, folder=folder)
    for j in jobs:  # the proposal file is spent, and so is its stage file
        try:
            _path(brain_root, j.project, j.id).unlink()
        except OSError:
            pass
        try:
            (status_root() / f"{_stage_key(j)}.json").unlink()
        except OSError:
            pass
    return job


def live_stage_keys(brain_root: Path) -> set[str]:
    """Stage-file keys of jobs that run now or wait for him (running, needs approval, needs answer,
    waiting plan). The phone's running line uses only these."""
    live = ("running", NEEDS_APPROVAL, NEEDS_ANSWER, WAITING)
    return {_stage_key(j) for j in list_jobs(brain_root) if j.status in live}


def _open_one(brain_root: Path, project: str, status: str) -> Job | None:
    for j in open_jobs(brain_root, project):
        if j.status == status:
            return j
    return None


def stop_job(brain_root: Path, project: str) -> str:
    job = _open_one(brain_root, project, "running")
    if job is None:
        failed = _open_one(brain_root, project, "failed")
        if failed is not None:
            failed.status = "stopped"
            save_job(brain_root, failed)
            return f"{project}: failed build dismissed."
        for st in (NEEDS_APPROVAL, NEEDS_ANSWER):
            waiting = _open_one(brain_root, project, st)
            if waiting is not None:
                waiting.status, waiting.summary = "stopped", "closed by user, branch kept"
                waiting.pending_command = waiting.pending_why = waiting.pending_question = ""
                save_job(brain_root, waiting)
                _stage_end(waiting, "stopped")
                return f"{project}: waiting build closed. The branch is kept."
        return f"no running build for {project}"
    pid = job.pid
    if pid <= 1 or pid == os.getpid() or pid == os.getpgrp():
        return f"build {project}-{job.id} has no safe pid ({pid}); nothing signalled"
    try:
        if os.getpgid(pid) != pid:
            return f"build {project}-{job.id} pid {pid} is not a runner group leader; nothing signalled"
    except ProcessLookupError:
        pass
    else:
        if "agentic_os.builds" not in _command_of(pid):
            job.status = "failed"
            job.summary = "pid no longer our runner"
            save_job(brain_root, job)
            return f"build {project}-{job.id}: pid no longer our runner; nothing signalled"
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    job.status = "stopped"
    job.summary = "stopped by user"
    job.round += 1
    job.commits, job.dirty = _git_stats(job)
    save_job(brain_root, job)
    _stage_end(job, "stopped")
    return f"stopped build {project}-{job.id}"


def mark_ready(brain_root: Path, project: str) -> str:
    jobs = open_jobs(brain_root, project)
    if not jobs:
        return "no build job to mark ready"
    for status, msg in (("running", f"build for {project} is still running; not ready"),
                        (NEEDS_APPROVAL, f"build for {project} waits for your approval; not ready"),
                        (NEEDS_ANSWER, f"build for {project} waits for your answer; not ready"),
                        ("failed", f"build for {project} failed; not ready")):
        if any(j.status == status for j in jobs):
            return msg
    job = next(j for j in jobs if j.status == "finished")
    job.status = "ready"
    save_job(brain_root, job)
    return f"build {project}-{job.id} marked ready"


def _git_run(folder: str, *args: str) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", folder, *args],
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except Exception as e:
        return 1, type(e).__name__
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def merge_job(brain_root: Path, project: str, job_id: str | None = None, folder: str | None = None) -> str:
    """Merge a `ready` job's branch into a clean `main` of the project folder. No fast-forward, never a push.
    On a conflict the merge is aborted and main is left as it was. Status becomes `merged`."""
    jobs = [j for j in list_jobs(brain_root, project) if j.status == "ready" and (job_id is None or j.id == job_id)]
    if not jobs:
        return f"no ready build for {project}"
    job = jobs[-1]
    path = folder or managers.project_paths(brain_root).get(project)
    if not path:
        from . import room_router
        path = room_router.project_folder(brain_root, project)
    if not path or not dispatch.is_allowed_project_path(Path(path)):
        return f"{project}: no allowed folder to merge in"
    if not job.branch:
        return f"{project}: the build has no branch"
    rc, branch = _git_run(path, "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0 or branch != "main":
        return f"{project}: the project folder is not on main; nothing merged"
    rc, dirty = _git_run(path, "status", "--porcelain")
    if rc != 0 or dirty:
        return f"{project}: main has uncommitted changes; nothing merged"
    rc, out = _git_run(path, "merge", "--no-ff", "--no-edit", job.branch)
    if rc != 0:
        _git_run(path, "merge", "--abort")
        return f"{project}: merge conflict; main left as it was. {_one_line(out)[:120]}"
    job.status = "merged"
    _log(job, f"merged {job.branch} into main")
    save_job(brain_root, job)
    return f"{project}: {job.branch} merged into main. Not pushed."


# ---- phone cards (A5): Start or Drop a plan, Ready or Not yet for a finished build ------
CARD_PLAN = "New branch, run tests, never pushed. Sonnet, $5 cap."  # fixed text on every plan card
CARD_TTL_S = 3600  # a card nobody taps within an hour is dead; ask Kai again by voice
_CARD_KEEP_S = 7 * 24 * 3600


def _cards_file(brain_root: Path) -> Path:
    return builds_dir(brain_root) / "cards.json"  # not *.md: list_jobs never reads it


def _load_cards(brain_root: Path) -> dict:
    try:
        data = json.loads(_cards_file(brain_root).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_cards(brain_root: Path, cards: dict) -> None:
    p = _cards_file(brain_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(cards))
    os.replace(tmp, p)


_MD = re.compile(r"[*_`#>]+|:\*\*")


def clean_line(text: str, n: int = 120) -> str:
    """One plain line from a build's summary: no markdown, no stop markers, cut at n."""
    t = re.split(r"\b(?:NEEDS_COMMAND|WHY|DOUBT):", text or "")[0]
    return _one_line(_MD.sub("", t))[:n].rstrip(" ,;:-")


def card_kind(job: Job) -> str | None:
    """Which card this job's current end state needs, or None (no card: running, ready, old or quiet)."""
    if job.status == WAITING:
        return "build_start"
    if job.status == NEEDS_APPROVAL:
        return "build_command" if job.pending_command else None
    if job.status == NEEDS_ANSWER:
        return "build_question" if job.pending_question else None
    if job.status == "finished":  # Ready only when the branch holds a commit; unknown (-1) keeps the old card
        return "build_info" if job.commits == 0 else "build_ready"
    if job.status == "failed":
        return "build_failed" if job.round > 0 else None
    if job.status == "stopped":
        return "build_info" if job.round > 0 and job.summary.startswith("stopped") else None
    return None


def card_text(job: Job, kind: str) -> str:
    if kind == "build_start":
        return f"{job.request.split(' | Plan:')[0][:200]}\n{CARD_PLAN}"
    if kind == "build_command":
        steps = (split_steps(job.pending_command)[0] or [])
        if len(steps) > 1:
            lines = "\n".join(f"{n}. {st}" for n, st in enumerate(steps, 1))[:CMD_LIST_MAX]
            return f"Run in order:\n{lines}\nWhy: {job.pending_why[:120] or 'not given'}\nNo network, this build folder only."
        return f"Run: {job.pending_command[:200]}\nWhy: {job.pending_why[:120] or 'not given'}\nNo network, this build folder only."
    if kind == "build_question":
        return f"{job.pending_question[:250]}\nType your answer below."
    stats = stats_line(job)
    if kind == "build_ready":
        what = clean_line(job.summary) or job.request[:100]
        return f"Build finished: {what}\n{stats}\n{_stage_line(job)}\nMark it ready for review?".replace("\n\n", "\n")
    if kind == "build_failed":
        why = clean_line(job.summary, 140) or "no reason given"
        if "cap" in job.summary.lower()[:40]:
            why = job.summary.split(".")[0][:100]
        return f"Build failed: {why}{f' ({stats})' if stats else ''}\nDismiss it? The branch is kept."
    if kind == "build_merge":
        return f"Merge {job.branch} into main?\n{stats}\nNothing is pushed.".replace("\n\n", "\n")
    # build_info: one line from parsed fields, never the raw summary
    if job.status == "finished":
        q = doubt_of(job.summary)
        line = "Build stopped, nothing committed" + (f". It asked: {q[:150]}" if q else "")
        line += ". Say what to do next." if q else "."
    elif job.status == "stopped":
        line = "Build stopped by you" + (f" ({stats})" if stats else "") + "."
    elif "cap" in job.summary.lower()[:40]:
        line = job.summary.split(".")[0][:100].capitalize() + (f" ({stats})" if stats else "") + "."
    else:
        line = "Build failed: " + (clean_line(job.summary, 140) or "no reason given") + (f" ({stats})" if stats else "")
    stage_line = _stage_line(job)
    return f"{line}\n{stage_line}" if stage_line else line


def card_question(card: dict) -> str:
    """The question Kai speaks with a card. Short, one sentence."""
    from . import hands_spoken
    k, to = card["kind"], card["to"]
    q = {"build_start": f"Start the build for {to}?",
         "build_command": f"{to} build wants to run a command. Approve?",
         "build_question": f"The {to} build has a question.",
         "build_info": f"The {to} build stopped.",
         "build_failed": f"The {to} build failed. Dismiss it?",
         "build_merge": f"Merge the {to} build into main?"}.get(k, f"{to} build is done. Mark it ready?")
    return hands_spoken.for_question(q)


@contextlib.contextmanager
def _cards_lock(brain_root: Path):
    d = builds_dir(brain_root)
    d.mkdir(parents=True, exist_ok=True)
    fd = os.open(d / "cards.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def card_ttl(kind: str) -> int:
    return CARD_TTL_S if kind in ("build_start", "build_ready", "build_command", "build_merge") else 24 * 3600


def issue_merge_card(brain_root: Path, project: str, job_id: str, now: float) -> dict | None:
    """A Merge / Not now card for a `ready` job. None when the job is not ready. Only a tap on it merges."""
    job = next((j for j in list_jobs(brain_root, project) if j.id == job_id and j.status == "ready"), None)
    if job is None:
        return None
    with _cards_lock(brain_root):
        cards = _load_cards(brain_root)
        cid = uuid.uuid4().hex[:8]
        cards[cid] = {"kind": "build_merge", "project": project, "job_id": job_id, "round": job.round,
                      "issued": now, "expires": now + card_ttl("build_merge"), "used": False, "cmd_sha": ""}
        _save_cards(brain_root, cards)
    return {"kind": "build_merge", "to": project, "text": card_text(job, "build_merge"), "id": cid}


def card_job(brain_root: Path, card_id: str) -> tuple[str, str] | None:
    c = _load_cards(brain_root).get(card_id)
    return (c["project"], c["job_id"]) if isinstance(c, dict) and "project" in c and "job_id" in c else None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def issue_cards(brain_root: Path, now: float) -> list[dict]:
    """New cards to send: one per waiting plan and one per job end state (finished, needs approval,
    needs answer, failed, stopped). A job gets one card per kind per round, saved as issued, so a stop
    is never silent and never doubled. Caller sends them and calls forget_card for any it could not send."""
    with _cards_lock(brain_root):
        cards = _load_cards(brain_root)
        cards = {k: v for k, v in cards.items() if now - float(v.get("issued", 0)) < _CARD_KEEP_S}
        have = {(v.get("kind"), v.get("job_id"), v.get("project"), v.get("round", 0)) for v in cards.values()}
        out = []
        for job in list_jobs(brain_root):
            if job.status == "finished" and job.commits < 0:  # old job: look at its branch once
                job.commits, job.dirty = _git_stats(job)
                if job.commits >= 0:
                    save_job(brain_root, job)
            kind = card_kind(job)
            if kind is None or (kind, job.id, job.project, job.round) in have:
                continue
            cid = uuid.uuid4().hex[:8]
            cards[cid] = {"kind": kind, "project": job.project, "job_id": job.id, "round": job.round,
                          "issued": now, "expires": now + card_ttl(kind), "used": False,
                          "cmd_sha": _sha(job.pending_command) if kind == "build_command" else ""}
            out.append({"kind": kind, "to": job.project, "text": card_text(job, kind), "id": cid})
        _save_cards(brain_root, cards)
    try:  # B4 adds Mac Gradle cards; absent until then
        from . import mac_gradle
        out.extend(mac_gradle.pending_cards(brain_root, now))
    except ImportError:
        pass
    return out


def forget_card(brain_root: Path, card_id: str) -> None:
    cards = _load_cards(brain_root)
    if cards.pop(card_id, None) is not None:
        _save_cards(brain_root, cards)


def has_card(brain_root: Path, card_id: str) -> bool:
    return card_id in _load_cards(brain_root)


def open_cards(brain_root: Path, now: float) -> list[dict]:
    """Cards the phone may still tap: not used, not expired, and the job still needs that answer.
    Oldest first. The phone asks for them when the app starts, so a card it dropped comes back."""
    out = []
    with _cards_lock(brain_root):
        cards = _load_cards(brain_root)
    for cid, v in sorted(cards.items(), key=lambda kv: float(kv[1].get("issued", 0))):
        if v.get("used") or float(v.get("expires", 0)) <= now:
            continue
        kind = v.get("kind")
        try:
            job = _find(brain_root, str(v.get("project", "")), str(v.get("job_id", "")))
        except ValueError:  # no such job (a Gradle card, or a deleted job)
            continue
        live = job.status == "ready" if kind == "build_merge" else (
            card_kind(job) == kind and job.round == v.get("round", 0))
        if live:
            out.append({"kind": kind, "to": job.project, "text": card_text(job, kind), "id": cid,
                        "ttl": max(1, int(float(v["expires"]) - now))})
    return out


def answer_card(brain_root: Path, card_id: str, answer: str, now_iso: str, now: float,
                spawn=None) -> tuple[bool, str, str, str]:
    """A signed phone tap on a build card. Returns (ok, line, say, spoken).
    Start, Ready, Approve = yes; Drop, Not yet, Deny = no. Unknown, used, expired or changed cards are refused."""
    from . import hands_spoken
    spk = lambda t: hands_spoken.cap(t, "")
    refuse = lambda t: (False, t, t, hands_spoken.cap(t, "I could not do that."))
    cards = _load_cards(brain_root)
    c = cards.get(card_id)
    if c is None or c.get("used") or now > float(c.get("expires", 0)):
        return refuse("That build card is old.")
    project, job_id, kind = c["project"], c["job_id"], c["kind"]
    if kind.startswith("apk_"):
        try:
            from . import mac_gradle
        except ImportError:
            return refuse("That card kind is not available.")
        return mac_gradle.answer(brain_root, card_id, answer, now_iso, now, spawn=spawn)
    if kind not in ("build_start", "build_command", "build_question", "build_info", "build_ready",
                    "build_failed", "build_merge"):
        return refuse("I do not know that card.")
    if kind == "build_start":
        plans = waiting_jobs(brain_root, project)
        if not plans or plans[-1].id != job_id:
            return refuse("That plan changed. Ask me again.")
        try:
            if answer == "yes":
                kw = {} if spawn is None else {"spawn": spawn}
                start_waiting(brain_root, project, now_iso, **kw)
                msg = f"Build started for {project}."
            else:
                drop_proposal(brain_root, project)
                msg = f"Plan dropped for {project}."
        except (PermissionError, RuntimeError, ValueError) as e:
            return refuse(_one_line(str(e))[:200])  # the plan stays waiting, the card stays live
    elif kind == "build_command":
        job = next((j for j in list_jobs(brain_root, project) if j.id == job_id), None)
        if (job is None or job.status != NEEDS_APPROVAL or not job.pending_command
                or _sha(job.pending_command) != c.get("cmd_sha")):
            return refuse("That command changed. Ask me again.")
        if answer == "yes":
            argv, why = validate_steps(job.pending_command, Path(job.worktree))
            if argv is None:  # refused: the card stays live so he can tap Deny
                return refuse(f"Refused. {why}")
            job.status, job.pid = "running", os.getpid()
            _log(job, f"approved {job.pending_command!r}")
            save_job(brain_root, job)
            try:
                _spawn_runner(brain_root, job, "approve", spawn or subprocess.Popen)
            except Exception as e:
                job.status = NEEDS_APPROVAL
                save_job(brain_root, job)
                return refuse(f"Could not start the command: {type(e).__name__}")
            msg = f"Running it for {project}. I will tell you when it ends."
        else:
            _log(job, f"denied {job.pending_command!r}")
            job.status, job.summary = "stopped", "command denied, branch kept"
            job.pending_command = job.pending_why = ""
            save_job(brain_root, job)
            msg = f"Denied. The {project} branch is kept."
    elif kind in ("build_question", "build_info"):
        return refuse("That card has no buttons.")
    elif kind == "build_failed":
        job = next((j for j in list_jobs(brain_root, project) if j.id == job_id), None)
        if job is None or job.status != "failed":
            return refuse("That build changed. Ask me again.")
        if answer == "yes":
            msg = stop_job(brain_root, project)
        else:
            msg = f"{project} failed build left as it is."
    elif kind == "build_merge":
        job = next((j for j in list_jobs(brain_root, project) if j.id == job_id), None)
        if job is None or job.status != "ready":
            return refuse("That build changed. Ask me again.")
        if answer == "yes":
            msg = merge_job(brain_root, project, job_id)
            if "merged into main" not in msg:
                return refuse(msg)
        else:
            msg = f"Not merging {project} now."
    else:
        job = next((j for j in list_jobs(brain_root, project) if j.id == job_id), None)
        if job is None or job.status != "finished":
            return refuse("That build changed. Ask me again.")
        if answer == "yes":
            msg = mark_ready(brain_root, project)
            if "marked ready" not in msg:
                return refuse(msg)
            msg = f"{project} build is ready for review."
        else:
            msg = f"{project} build left as finished."
    c["used"] = True  # spent after the action, so a refused start can be tapped again
    _save_cards(brain_root, cards)
    return True, msg, msg, spk(msg)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "run":
        from agentic_os.config import brain_root as _brain_root
        from agentic_os.digest import send_notification
        rc = run_job(_brain_root(), sys.argv[2], sys.argv[3], send_notification)
        try:  # never silent: the card goes out now, not at the next drain
            from agentic_os import phone_link
            phone_link.send_build_cards()
        except Exception:
            pass
        sys.exit(rc)
    if len(sys.argv) == 4 and sys.argv[1] in ("approve", "resume"):
        from agentic_os.config import brain_root as _brain_root
        from agentic_os.digest import send_notification
        fn = approve_and_resume if sys.argv[1] == "approve" else resume_after_answer
        rc = fn(_brain_root(), sys.argv[2], sys.argv[3], send_notification)
        try:  # never silent: the card goes out now, not at the next drain
            from agentic_os import phone_link
            phone_link.send_build_cards()
        except Exception:
            pass
        sys.exit(rc)
    print("usage: python -m agentic_os.builds run|approve|resume <project> <job_id>", file=sys.stderr)
    sys.exit(2)
