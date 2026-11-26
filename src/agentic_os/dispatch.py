"""Kai Dispatch v2: propose, start, supervise autonomous coding
session via Anthropic's Managed Agents API (self-hosted sandbox).

See docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md for
full design reasoning behind every constraint enforced here.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from typing import TYPE_CHECKING

from . import config

if TYPE_CHECKING:  # lazy: the anthropic SDK costs about 0.2 s to import and hands never needs it
    import anthropic

SYSTEM_PROMPT = (
    "You are a coding agent dispatched by Kai to work autonomously on one "
    "task in one git worktree. You cannot see or affect anything outside "
    "the worktree you started in — `bash` tool is disabled; use "
    "`read`/`write`/`edit`/`glob`/`grep` for file work and custom "
    "`run_command` tool for anything that needs shell (tests, linters, "
    "git). If you hit a genuine product design decision you should not "
    "guess at, call `ask_user` tool with a clear, specific question "
    "and wait for an answer — do not guess, do not stall silently."
)

def _dispatch_config_path() -> Path:
    """Return path to dispatch config, respecting AGENTIC_BRAIN override."""
    return config.brain_root() / "kai" / "dispatch_config.json"


def ensure_agent_and_environment(client: anthropic.Anthropic) -> tuple[str, str]:
    """Ensure agent and environment exist, creating them if needed.

    Returns (agent_id, environment_id) tuple.
    Persists configuration to ~/brain/kai/dispatch_config.json for reuse.
    """
    config_path = _dispatch_config_path()
    if config_path.exists():
        saved = json.loads(config_path.read_text())
        return saved["agent_id"], saved["environment_id"]

    agent = client.beta.agents.create(
        name="Kai Dispatch v2",
        model="claude-opus-5",
        system=SYSTEM_PROMPT,
        tools=[
            {
                "type": "custom",
                "name": "run_command",
                "description": (
                    "Run a shell command. Confined to the dispatch's worktree — "
                    "attempting a path outside it fails with an error."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            },
            {
                "type": "custom",
                "name": "read",
                "description": (
                    "Read a file's contents. Confined to the dispatch's worktree — "
                    "attempting a path outside it fails with an error."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
            },
            {
                "type": "custom",
                "name": "write",
                "description": (
                    "Write content to a file, creating parent directories as "
                    "needed. Confined to the dispatch's worktree."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
            },
            {
                "type": "custom",
                "name": "edit",
                "description": (
                    "Replace exactly one occurrence of old_string with new_string "
                    "in a file. Fails if old_string is missing or not unique. "
                    "Confined to the dispatch's worktree."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                    },
                    "required": ["path", "old_string", "new_string"],
                },
            },
            {
                "type": "custom",
                "name": "glob",
                "description": (
                    "List files whose name matches pattern (e.g. '*.py'), "
                    "searched recursively from the worktree root."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"pattern": {"type": "string"}},
                    "required": ["pattern"],
                },
            },
            {
                "type": "custom",
                "name": "grep",
                "description": (
                    "Search for a text pattern inside files under path "
                    "(default: the whole worktree)."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    "required": ["pattern"],
                },
            },
            {
                "type": "custom",
                "name": "ask_user",
                "description": (
                    "Ask the human a question if you hit a genuine decision you "
                    "should not guess at. Pauses the session until answered."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"question": {"type": "string"}},
                    "required": ["question"],
                },
            },
        ],
    )

    environment = client.beta.environments.create(
        name="kai-dispatch-self-hosted", config={"type": "self_hosted"}
    )

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"agent_id": agent.id, "environment_id": environment.id}))
    return agent.id, environment.id


ALLOWED_PROJECT_ROOTS = (
    "opencode-projects",
    "claudecode-projects",
    "coding-projects",
    "agentic-os",
)


def is_allowed_project_path(path: Path) -> bool:
    """True only if `path` is the allowlisted root itself or genuinely
    nested under one — never a substring/prefix match, and never anything
    under a work directory, unconditionally."""
    home = Path.home()
    resolved = path.expanduser().resolve()
    for root_name in ALLOWED_PROJECT_ROOTS:
        root = (home / root_name).resolve()
        if resolved == root or root in resolved.parents:
            return True
    return False


def create_dispatch_worktree(project_path: Path, dispatch_id: str,
                             branch: str | None = None) -> Path:
    if not is_allowed_project_path(project_path):
        raise PermissionError(f"{project_path} is not in the dispatch allowlist")
    worktree_path = project_path / ".claude" / "worktrees" / f"dispatch-{dispatch_id}"
    branch = branch or f"dispatch-{dispatch_id}"
    subprocess.run(
        ["git", "-C", str(project_path), "worktree", "add", str(worktree_path), "-b", branch],
        check=True, capture_output=True, text=True,
    )
    return worktree_path


ACTIVE_STATUSES = {"running", "paused_needs_input", "paused_budget"}


@dataclass
class DispatchRecord:
    id: str
    project: str
    task_description: str
    session_id: str
    worktree_path: str
    status: str  # proposed | running | paused_needs_input | paused_budget | done | failed | cancelled
    started_at: str
    pending_question: str | None
    pending_question_event_id: str | None


def _dispatches_registry_path() -> Path:
    return config.brain_root() / "kai" / "dispatches.json"


def _load_all_records() -> dict[str, dict]:
    path = _dispatches_registry_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"dispatch registry at {path} is corrupt JSON ({exc}); manual repair is "
            "required before starting, resuming, or cancelling any dispatch"
        ) from exc


def save_dispatch_record(record: DispatchRecord) -> None:
    path = _dispatches_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    all_records = _load_all_records()
    all_records[record.id] = asdict(record)
    tmp_path = path.with_name(f"{path.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}")
    tmp_path.write_text(json.dumps(all_records, indent=2))
    os.replace(tmp_path, path)


def load_dispatch_record(dispatch_id: str) -> DispatchRecord | None:
    raw = _load_all_records().get(dispatch_id)
    return DispatchRecord(**raw) if raw else None


def active_dispatch() -> DispatchRecord | None:
    for raw in _load_all_records().values():
        if raw["status"] in ACTIVE_STATUSES:
            return DispatchRecord(**raw)
    return None


_CD_PATTERN = re.compile(r"\bcd\s+(\S+)")


SANDBOX_EXEC = "/usr/bin/sandbox-exec"

# Hard read-denies, resolved against Path.home() at call time. The home-wide
# deny below already covers all of these; they are stated explicitly as
# defense-in-depth and as an executable record of what must never be readable.
SENSITIVE_HOME_SUBPATHS = (
    ".ssh",
    ".aws",
    ".gnupg",
    "brain",
    ".claude",
    "Masters 27",
    "coding-projects/CREDS-PENDING-ROTATION",
)

# Temp roots are read-denied: they hold other processes' scratch data, and the
# sandboxed command gets its own TMPDIR inside the worktree instead.
_TEMP_ROOTS = (
    "/tmp",
    "/private/tmp",
    "/var/tmp",
    "/private/var/tmp",
    # The per-user temp/cache hierarchy behind $TMPDIR on macOS.
    "/var/folders",
    "/private/var/folders",
)

# The narrow set of paths under $HOME that ordinary dev tooling must read.
# Scoped to specific children rather than whole roots: `~/.cache`, `~/.local`,
# `~/Library/Caches` and `~/.npm` all hold live credentials in practice (a
# HuggingFace token, opencode's OAuth refresh/access tokens), so allowing those
# roots wholesale handed them to a dispatch that has open network egress.
_HOME_READ_ALLOW_LITERALS = (".gitconfig", ".gitignore_global")
_HOME_READ_ALLOW_SUBPATHS = (
    ".config/git",
    # `.npm/_cacache` is deliberately absent: npm's cache is redirected into
    # the sandbox tmpdir (see sandboxed_env), so npm never consults the host
    # one, and there is no reason to leave a read channel open into it.
    ".cache/pip",
    ".cache/uv",
    ".cache/node",
    ".cache/go-build",
    "Library/Caches/Homebrew",
    "Library/Caches/pip",
    "Library/Caches/uv",
    "Library/Caches/ms-playwright",
    ".local/bin",
    ".local/lib",
    ".local/share/uv",
    ".nvm",
    ".pyenv",
    ".cargo/bin",
    ".cargo/registry",
    ".rustup",
    "go/bin",
    "go/pkg",
    ".bun/bin",
)

# Credential-shaped paths inside the roots above. The allowlist no longer
# reaches them, but they are denied explicitly (emitted after the allows, which
# is what makes it stick) so widening an entry above cannot silently re-expose
# them. Not exhaustive — a denylist here is a backstop, not the mechanism.
_CREDENTIAL_DENY_SUBPATHS = (
    ".cache/huggingface",
    ".local/share/opencode",
    ".local/share/gh",
    ".config/gh",
    ".config/gcloud",
    ".config/op",
    "Library/Caches/JetBrains",
)

# Environment handed to the sandboxed command, as an ALLOWLIST. Confining file
# reads is pointless if the same secrets arrive in the env — this process really
# does hold ANTHROPIC_API_KEY etc. A marker denylist was tried first and decays
# silently: `config.load_env` imports whatever the user later adds to `.env`,
# and `DATABASE_URL=postgres://user:pw@host` matches no secret-shaped marker.
# SSH_AUTH_SOCK is deliberately absent — an agent socket would let a dispatch
# authenticate as the user (push to any remote) without reading ~/.ssh.
_ENV_ALLOW_NAMES = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TZ", "TMPDIR",
    "LANG", "LANGUAGE", "PWD", "SHLVL", "MallocNanoZone",
    # Toolchain roots — locations, not credentials.
    "NVM_DIR", "PYENV_ROOT", "RUSTUP_HOME", "CARGO_HOME", "GOPATH", "GOROOT",
    "HOMEBREW_PREFIX", "HOMEBREW_CELLAR", "HOMEBREW_REPOSITORY",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "VIRTUAL_ENV", "CONDA_PREFIX",
})
_ENV_ALLOW_PREFIXES = ("LC_",)

# Device nodes that must stay writable or git/python/npm break outright.
_WRITABLE_DEVICES = (
    "/dev/null",
    "/dev/zero",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/ptmx",
    "/dev/dtracehelper",
    "/dev/stdin",
    "/dev/stdout",
    "/dev/stderr",
)

# Home paths that must be writable for package managers and build tools.
#
# Deliberately empty. `~/.npm/_cacache` used to be here so `npm install` would
# work inside the sandbox, but that same directory is read back by the user's
# own UNSANDBOXED `npm install` later — a dispatch (or anything it fetches,
# since outbound network is allowed) could plant cache entries the host would
# then trust and execute. npm's cache is redirected into the sandbox tmpdir
# via `npm_config_cache` in sandboxed_env() instead, so no host write of the
# npm cache is needed at all. Kept as an extension point, but anything added
# here must survive the same question the git hooks/config denies answer:
# "would the human's unsandboxed tooling later execute what a dispatch wrote
# here?" If yes, redirect it into the sandbox instead of allowing the write.
_HOME_WRITE_ALLOW_SUBPATHS: tuple[str, ...] = ()


def _sbpl_string(value: object) -> str:
    """Escape a value for use inside a Seatbelt profile string literal.

    An unescaped backslash does not raise — it silently makes the rule match
    nothing, so escaping here is load-bearing, not cosmetic.
    """
    text = str(value)
    if "\n" in text or "\x00" in text:
        raise ValueError(f"path unsafe to embed in a sandbox profile: {text!r}")
    return text.replace("\\", "\\\\").replace('"', '\\"')


_GIT_DIRS_CACHE: dict[Path, list[Path]] = {}


def _is_legitimate_git_dir(candidate: Path, worktree_resolved: Path) -> bool:
    """True only if `candidate` belongs to the repo the worktree actually lives in.

    `<worktree>/.git` is writable by the dispatch (it is inside the worktree), and
    in a linked worktree it is just a text file containing `gitdir: <path>`. Git
    will happily follow that pointer to *any* directory that looks like a git dir,
    so `git rev-parse` output is attacker-controlled input, not a fact. Requiring
    the git dir to be `<A>/.git` (or nested under it) for some ancestor `A` of the
    worktree pins it to the real repo: a pointer aimed at an unrelated repository
    fails this check.
    """
    for ancestor in (worktree_resolved, *worktree_resolved.parents):
        root = ancestor / ".git"
        if candidate == root or root in candidate.parents:
            return True
    return False


def _git_dirs(worktree_resolved: Path) -> list[Path]:
    """Return the worktree's own git dir and the repo's common git dir.

    A dispatch works in a *linked* worktree, whose git metadata lives outside
    the worktree; without write access to these, `git add`/`git commit` fail.

    Resolved once per worktree and cached: a dispatch that repoints
    `<worktree>/.git` mid-session must not be able to change the profile it runs
    under on the next call. Any candidate outside the worktree's own repo is
    discarded outright.
    """
    if worktree_resolved in _GIT_DIRS_CACHE:
        return list(_GIT_DIRS_CACHE[worktree_resolved])

    dirs: list[Path] = []
    for flag in ("--absolute-git-dir", "--git-common-dir"):
        try:
            proc = subprocess.run(
                ["git", "-C", str(worktree_resolved), "rev-parse", flag],
                capture_output=True, text=True, timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            break
        if proc.returncode != 0 or not proc.stdout.strip():
            continue
        candidate = Path(proc.stdout.strip())
        if not candidate.is_absolute():
            candidate = worktree_resolved / candidate
        resolved = candidate.resolve()
        if resolved not in dirs and _is_legitimate_git_dir(resolved, worktree_resolved):
            dirs.append(resolved)

    _GIT_DIRS_CACHE[worktree_resolved] = list(dirs)
    return dirs


def _sandbox_tmpdir(worktree_resolved: Path, git_dirs: list[Path]) -> Path:
    """Private TMPDIR for the sandboxed command.

    Preferred location is inside the git dir so it never shows up as untracked
    noise in `git status`; falls back to the worktree when there is no repo.
    """
    if git_dirs:
        return git_dirs[0] / "kai-sandbox-tmp"
    return worktree_resolved / ".kai-sandbox-tmp"


def sandboxed_env(sandbox_tmp: Path) -> dict[str, str]:
    """The environment handed to a confined command: allowlisted names only,
    TMPDIR redirected into the worktree so no host temp write access is needed."""
    env = {
        name: value
        for name, value in os.environ.items()
        if name in _ENV_ALLOW_NAMES or name.startswith(_ENV_ALLOW_PREFIXES)
    }
    env["TMPDIR"] = str(sandbox_tmp)
    # npm's cache is redirected into the sandbox's own scratch dir rather than
    # granting a write-allow for ~/.npm/_cacache. That host directory is read
    # back by the user's OWN UNSANDBOXED `npm install` later, so a dispatch
    # able to write there (or anything it fetches — outbound network is
    # allowed) could plant cache entries the host would then trust and
    # execute. Same category as the git hooks/config denies below, which exist
    # precisely because the human's unsandboxed git would later run them.
    env["npm_config_cache"] = str(sandbox_tmp / "npm-cache")
    return env


# Network modes for the profile. "open" is the dispatch default (git fetch,
# pip/npm install). "web" is for jobs that only need HTTPS to an API: outbound
# 80/443, DNS and loopback, so ssh (git push over ssh), raw sockets and odd
# ports are refused by the kernel.
NETWORK_OPEN = "open"
NETWORK_WEB = "web"
NETWORK_NONE = "none"  # nothing at all: approved phone commands run with this


def _network_rules(mode: str) -> list[str]:
    if mode == NETWORK_OPEN:
        # Dispatches legitimately run git fetch / pip install / npm install.
        return ["(allow network*)"]
    if mode == NETWORK_WEB:
        return [
            '(allow network-outbound (remote tcp "*:443"))',
            '(allow network-outbound (remote tcp "*:80"))',
            '(allow network-outbound (remote udp "*:53"))',
            '(allow network-outbound (remote tcp "*:53"))',
            '(allow network* (remote ip "localhost:*"))',
            '(allow network-bind (local ip "localhost:*"))',
            '(allow network-inbound (local ip "localhost:*"))',
            '(allow network-outbound (literal "/private/var/run/mDNSResponder"))',
            "(allow system-socket)",
        ]
    if mode == NETWORK_NONE:
        return []  # profile is (deny default): no rule means no network
    raise ValueError(f"unknown network mode {mode!r}")


def _seatbelt_profile(worktree_path: Path, git_dirs: list[Path] | None = None,
                      extra_rules: tuple[str, ...] | list[str] = (),
                      network: str = NETWORK_OPEN) -> str:
    """Build the kernel-enforced confinement profile for one command.

    **Rule precedence is LAST MATCH WINS.** Specificity is not a tiebreaker at
    all: a narrow `allow` written before a broader `deny` is overridden by that
    later deny. The one exception is an *unfiltered* rule (e.g. a bare
    `(allow file-read*)` with no path filter), which acts as a baseline and does
    not override later filtered rules. So this profile is emitted strictly
    broadest-first, and every exception must come after the rule it carves out
    of. Getting this backwards silently breaks git, or silently grants access.

    Seatbelt evaluates the final resolved vnode, so symlink traversal cannot
    escape, and the sandbox is inherited across fork/exec and cannot be widened.
    """
    worktree = worktree_path.resolve()
    home = Path.home().resolve()
    git_dirs = _git_dirs(worktree) if git_dirs is None else git_dirs
    # _git_dirs() returns [own_git_dir, common_git_dir]; they are identical (and
    # so collapse to one entry) in a plain non-worktree repo.
    own_git_dir = git_dirs[0] if git_dirs else None
    common_git_dir = git_dirs[-1] if git_dirs else None
    sandbox_tmp = _sandbox_tmpdir(worktree, git_dirs)

    lines = [
        "(version 1)",
        "(deny default)",
        "(allow process-exec)",
        "(allow process-fork)",
        "(allow sysctl-read)",
        "(allow mach-lookup)",
        "(allow iokit-get-properties)",
        *_network_rules(network),
    ]

    # ---- reads: unfiltered baseline, then clawed back over everything user-owned
    lines.append("(allow file-read*)")
    lines.append(f'(deny file-read* (subpath "{_sbpl_string(home)}"))')
    lines += [
        f'(deny file-read* (subpath "{_sbpl_string(root)}"))' for root in _TEMP_ROOTS
    ]
    # Traversal needs metadata on every component en route to the worktree, and
    # bash's `cd` builtin canonicalises via stat() on each one — without this it
    # fails with a misleading ENOTDIR. Metadata only; contents stay denied.
    for root in (home, *(Path(root) for root in _TEMP_ROOTS)):
        lines.append(f'(allow file-read-metadata (subpath "{_sbpl_string(root)}"))')
    # Dev-tool allowlist, then the credential backstop *after* it so the denies win.
    lines += [
        f'(allow file-read* (literal "{_sbpl_string(home / name)}"))'
        for name in _HOME_READ_ALLOW_LITERALS
    ]
    lines += [
        f'(allow file-read* (subpath "{_sbpl_string(home / relative)}"))'
        for relative in _HOME_READ_ALLOW_SUBPATHS
    ]
    lines += [
        f'(deny file-read* (subpath "{_sbpl_string(home / relative)}"))'
        for relative in _CREDENTIAL_DENY_SUBPATHS
    ]
    lines += [
        f'(deny file-read* (subpath "{_sbpl_string(home / relative)}"))'
        for relative in SENSITIVE_HOME_SUBPATHS
    ]
    # Covers .env, .env.local, .env.production, ... anywhere outside the worktree.
    lines.append(r'(deny file-read* (regex #"/\.env(\.|$)"))')
    # Last read rules: the dispatch can always read its own worktree and the git
    # metadata of its own repo, even nested under a denied ancestor.
    lines.append(f'(allow file-read* (subpath "{_sbpl_string(worktree)}"))')
    lines += [
        f'(allow file-read* (subpath "{_sbpl_string(git_dir)}"))'
        for git_dir in git_dirs
    ]

    # ---- writes: worktree, then the repo's git metadata, then the carve-outs
    lines.append(f'(allow file-write* (subpath "{_sbpl_string(worktree)}"))')
    if common_git_dir is not None:
        lines.append(f'(allow file-write* (subpath "{_sbpl_string(common_git_dir)}"))')
        # Sibling worktrees (other dispatches) are off limits...
        lines.append(
            f'(deny file-write* (subpath "{_sbpl_string(common_git_dir / "worktrees")}"))'
        )
    if own_git_dir is not None:
        # ...but this worktree's own git dir lives under that path, so its allow
        # must be re-stated AFTER the deny above or `git add` cannot take an
        # index.lock. This ordering is the whole reason precedence matters here.
        lines.append(f'(allow file-write* (subpath "{_sbpl_string(own_git_dir)}"))')
    lines.append(f'(allow file-write* (subpath "{_sbpl_string(sandbox_tmp)}"))')
    lines += [
        f'(allow file-write* (literal "{_sbpl_string(device)}"))'
        for device in _WRITABLE_DEVICES
    ]
    lines += [
        f'(allow file-write* (subpath "{_sbpl_string(home / relative)}"))'
        for relative in _HOME_WRITE_ALLOW_SUBPATHS
    ]
    lines.append('(allow file-write* (subpath "/dev/fd"))')

    # Caller-supplied SBPL rules (e.g. the claude CLI's own state dirs for build
    # jobs). They come after the home-wide deny so they can carve out of it, and
    # before the hook/config denies so those still win.
    lines.extend(extra_rules)

    # Git hooks and git config are command-execution vectors that the *human's*
    # unsandboxed git would later run, so they stay unwritable even though the
    # surrounding worktree and git dir are writable. Emitted last, after every
    # write allow they carve out of.
    # Ordered dedupe (not set): set literal here made emission order
    # depend on iteration order, unnecessary given just paths to deny-write.
    # Hygiene fix, not fix intermittent test flake once wrongly attributed it
    # — flake's real cause uv-managed-Python PATH gap fixed above.
    for git_dir in list(dict.fromkeys([*git_dirs, worktree / ".git"])):
        lines.append(f'(deny file-write* (subpath "{_sbpl_string(git_dir / "hooks")}"))')
        lines.append(f'(deny file-write* (literal "{_sbpl_string(git_dir / "config")}"))')
        lines.append(
            f'(deny file-write* (literal "{_sbpl_string(git_dir / "config.worktree")}"))'
        )
    # In a linked worktree `<worktree>/.git` is a *file* holding `gitdir: <path>`.
    # Left writable, a dispatch could repoint it at any other repository on disk
    # and gain read+write to that repo's object store. Denying the path itself
    # does not affect children, so a plain in-worktree `.git` directory still works.
    lines.append(f'(deny file-write* (literal "{_sbpl_string(worktree / ".git")}"))')
    return "\n".join(lines) + "\n"


def run_confined_command(command: str, worktree_path: Path) -> str:
    """Run `command` confined to `worktree_path`, enforced by macOS Seatbelt.

    The `cd`-target regex below is a cheap, friendly first-line check only; it
    is trivially bypassable (bare absolute paths, quote splicing, `$VAR`
    expansion, `pushd`, same-command symlinks) and is NOT the guarantee. The
    guarantee is `sandbox-exec`: writes outside the worktree, and reads of
    anything user-owned outside it, are refused by the kernel.

    Sandbox-level refusals are not raised as Python errors — the command's own
    "Operation not permitted" stderr is returned so the dispatched agent can
    see what it did wrong and adapt, exactly as for any failed shell command.
    Only the regex pre-check raises `PermissionError`.
    """
    worktree_resolved = worktree_path.resolve()
    for cd_target in _CD_PATTERN.findall(command):
        candidate = (worktree_resolved / cd_target).resolve() if not Path(cd_target).is_absolute() \
            else Path(cd_target).resolve()
        if worktree_resolved != candidate and worktree_resolved not in candidate.parents:
            raise PermissionError(f"command escapes the worktree: cd target {cd_target!r}")

    if not Path(SANDBOX_EXEC).exists():
        # Fail closed: without the kernel boundary there is no confinement.
        raise RuntimeError(
            f"{SANDBOX_EXEC} not available; refusing to run a dispatch command unconfined"
        )

    argv, sandbox_tmp = confined_argv(["/bin/sh", "-c", command], worktree_resolved)
    result = subprocess.run(
        argv,
        cwd=worktree_resolved,
        env=sandboxed_env(sandbox_tmp),
        capture_output=True, text=True, timeout=300,
    )
    return (result.stdout or "") + (result.stderr or "")


def confined_argv(argv: list[str], worktree_path: Path,
                  extra_rules: tuple[str, ...] | list[str] = (),
                  network: str = NETWORK_OPEN) -> tuple[list[str], Path]:
    """Wrap `argv` in the worktree sandbox. Returns (wrapped argv, sandbox tmpdir).

    Shared by dispatch commands and build jobs. Fails closed when
    `sandbox-exec` is missing. The caller sets TMPDIR to the returned dir.
    """
    if not Path(SANDBOX_EXEC).exists():
        raise RuntimeError(
            f"{SANDBOX_EXEC} not available; refusing to run a dispatch command unconfined"
        )
    worktree_resolved = worktree_path.resolve()
    git_dirs = _git_dirs(worktree_resolved)
    sandbox_tmp = _sandbox_tmpdir(worktree_resolved, git_dirs)
    sandbox_tmp.mkdir(parents=True, exist_ok=True)
    profile = _seatbelt_profile(worktree_resolved, git_dirs, extra_rules, network)
    return [SANDBOX_EXEC, "-p", profile, *argv], sandbox_tmp


def _resolve_in_worktree(path_str: str, worktree_path: Path) -> Path:
    """Resolve a tool-supplied path against the worktree. This is a cheap,
    friendly precheck only — exactly like the `cd`-target regex in
    run_confined_command, it exists to fail fast with a clear message before
    even reaching the kernel. The Seatbelt profile inside run_confined_command
    is what actually enforces the boundary if this check is somehow bypassed."""
    worktree_resolved = worktree_path.resolve()
    candidate = Path(path_str)
    resolved = (
        (worktree_resolved / candidate).resolve()
        if not candidate.is_absolute()
        else candidate.resolve()
    )
    if worktree_resolved != resolved and worktree_resolved not in resolved.parents:
        raise PermissionError(f"path escapes the worktree: {path_str!r}")
    return resolved


def read_file(path: str, worktree_path: Path) -> str:
    """Read a file's contents, confined to worktree_path via the same
    Seatbelt profile run_confined_command uses for run_command."""
    target = _resolve_in_worktree(path, worktree_path)
    return run_confined_command(f"cat -- {shlex.quote(str(target))}", worktree_path)


def write_file(path: str, content: str, worktree_path: Path) -> str:
    """Write content to a file, creating parent directories as needed,
    confined to worktree_path. Content is base64-encoded before it enters
    the shell command string so no amount of quoting/newlines in it can
    break out of the command — only the base64 alphabet reaches the shell."""
    target = _resolve_in_worktree(path, worktree_path)
    encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
    command = (
        f"mkdir -p -- {shlex.quote(str(target.parent))} && "
        f"printf '%s' {shlex.quote(encoded)} | base64 -d > {shlex.quote(str(target))}"
    )
    output = run_confined_command(command, worktree_path)
    return output or f"wrote {len(content)} bytes to {path}"


def edit_file(path: str, old_string: str, new_string: str, worktree_path: Path) -> str:
    """Replace exactly one occurrence of old_string with new_string in a
    file. Reads and writes both go through run_confined_command; the string
    substitution itself happens in this process on plain text, touching no
    filesystem path outside what read_file/write_file already confined.

    run_confined_command concatenates stdout+stderr with no exit-code check,
    so a failed read (target missing) must be caught here, before its stderr
    text ever gets treated as file content — otherwise a coincidental
    substring match on old_string would splice that stderr into a newly
    written file."""
    target = _resolve_in_worktree(path, worktree_path)
    if not target.is_file():
        return f"error: {path} not found"
    current = run_confined_command(f"cat -- {shlex.quote(str(target))}", worktree_path)
    count = current.count(old_string)
    if count == 0:
        return f"error: old_string not found in {path}"
    if count > 1:
        return f"error: old_string appears {count} times in {path}; must be unique"
    updated = current.replace(old_string, new_string, 1)
    encoded = base64.b64encode(updated.encode("utf-8")).decode("ascii")
    command = f"printf '%s' {shlex.quote(encoded)} | base64 -d > {shlex.quote(str(target))}"
    output = run_confined_command(command, worktree_path)
    return output or f"edited {path}"


def glob_files(pattern: str, worktree_path: Path) -> str:
    """List files whose name matches pattern's final path component,
    searched recursively from the worktree root (recursive search already
    covers any leading **/ in pattern, so only the basename glob is passed
    to find)."""
    name_pattern = pattern.rsplit("/", 1)[-1]
    command = f"find . -type f -name {shlex.quote(name_pattern)} -not -path './.git/*' | sort"
    output = run_confined_command(command, worktree_path)
    return output or "no files matched"


def grep_files(pattern: str, worktree_path: Path, path: str | None = None) -> str:
    """Search for pattern (a plain grep pattern, not a shell glob) inside
    path (default: the whole worktree), confined via run_confined_command.
    Searches the *resolved* path (same pattern as read_file/write_file/
    edit_file) rather than the raw string, so the escape check it runs
    actually governs what gets searched."""
    target = str(_resolve_in_worktree(path, worktree_path)) if path is not None else "."
    command = f"grep -rn --exclude-dir=.git -- {shlex.quote(pattern)} {shlex.quote(target)}"
    output = run_confined_command(command, worktree_path)
    return output or "no matches"


_CONFINED_TOOL_NAMES = {"run_command", "read", "write", "edit", "glob", "grep"}


def _run_confined_tool(name: str, tool_input: dict, worktree_path: Path) -> str:
    """Dispatch one confined custom-tool call to its implementation. Every
    name here executes through run_confined_command()'s Seatbelt profile —
    there is no other confinement mechanism and no built-in file toolset.

    Recoverable model mistakes are caught here and turned into a plain error
    string — the same shape run_command's own shell failures and edit_file's
    own validation errors already return, which _handle_stream sends back as
    an is_error tool result so the model can see the mistake and retry:

      - KeyError: the model omitted a schema-required field.
      - UnicodeDecodeError: a tool targeted a file that isn't text
        (subprocess's text=True mode raises this itself).
      - TypeError / AttributeError: the model supplied a schema-typed field
        with the wrong type ({"path": 123}, {"path": ["a.txt"]}), which blows
        up deep inside pathlib/shlex/str. Crashing the entire dispatch over
        one bad argument defeats the point of the is_error mechanism.

    Only a worktree escape (PermissionError) is a hard boundary violation, and
    it is deliberately left to propagate — _handle_stream treats that
    differently.
    """
    try:
        if name == "run_command":
            return run_confined_command(tool_input["command"], worktree_path)
        if name == "read":
            return read_file(tool_input["path"], worktree_path)
        if name == "write":
            return write_file(tool_input["path"], tool_input["content"], worktree_path)
        if name == "edit":
            return edit_file(
                tool_input["path"], tool_input["old_string"], tool_input["new_string"], worktree_path
            )
        if name == "glob":
            return glob_files(tool_input["pattern"], worktree_path)
        if name == "grep":
            return grep_files(tool_input["pattern"], worktree_path, tool_input.get("path"))
    except KeyError as exc:
        return f"error: {name} call is missing required field {exc}"
    except UnicodeDecodeError as exc:
        return f"error: {name} could not decode file contents as text: {exc}"
    except (TypeError, AttributeError) as exc:
        return f"error: {name} call has a wrongly-typed argument: {exc}"
    raise AssertionError(f"unreachable: unhandled confined tool {name!r}")


def _teardown_dispatch_worktree(
    worktree_path: Path, project_path: Path, dispatch_id: str, delete_branch: bool
) -> None:
    """Best-effort cleanup of a finished dispatch's worktree and (as part of
    the worktree's own private git-dir, which `git worktree remove` deletes as
    a unit) the kai-sandbox-tmp scratch dir run_confined_command planted
    inside it. Never raises — a teardown failure must not mask the dispatch's
    real status or crash the caller.

    The worktree always goes: that is what reclaims disk space and keeps
    `git worktree list` honest. The *branch* is a different matter and is
    deleted only when `delete_branch=True`.

    `git branch -D` force-deletes regardless of merge status, so deleting the
    branch of a dispatch that did real work destroys every commit the agent
    made — which is the entire deliverable. The whole model is that dispatched
    work stays on its own branch for the user to review, and "done" means
    "branch ready for review". So:

      - delete_branch=True  — an explicit user cancel, or a pre-record orphan
        from start_dispatch's first except block. Nothing meaningful ever
        happened on the branch; no commits exist to preserve.
      - delete_branch=False — every terminal state reached with a live
        session behind it ("done", "failed", or a _handle_stream that raised
        mid-flight). Real agent work may exist on the branch; keep it.

    Takes the worktree path, project path, and dispatch id directly (rather
    than a DispatchRecord) so it can also be called from start_dispatch's
    first try block, before any DispatchRecord has been written — e.g. when
    create_dispatch_worktree succeeds but the immediately-following
    sessions.create call then fails, which would otherwise leave an orphaned
    worktree/branch on disk with no record anywhere to find it later."""
    branch = f"dispatch-{dispatch_id}"
    try:
        subprocess.run(
            ["git", "-C", str(project_path), "worktree", "remove", "--force", str(worktree_path)],
            check=True, capture_output=True, text=True,
        )
    except (subprocess.CalledProcessError, OSError):
        pass
    if not delete_branch:
        return
    try:
        subprocess.run(
            ["git", "-C", str(project_path), "branch", "-D", branch],
            check=True, capture_output=True, text=True,
        )
    except (subprocess.CalledProcessError, OSError):
        pass


def _handle_stream(client, session_id: str, worktree_path: Path, record: DispatchRecord) -> DispatchRecord:
    with client.beta.sessions.events.stream(session_id=session_id) as stream:
        for event in stream:
            if event.type == "agent.custom_tool_use" and event.name == "ask_user":
                record.status = "paused_needs_input"
                record.pending_question = event.input["question"]
                record.pending_question_event_id = event.id
                save_dispatch_record(record)
                return record
            if event.type == "agent.custom_tool_use" and event.name in _CONFINED_TOOL_NAMES:
                try:
                    output = _run_confined_tool(event.name, event.input, worktree_path)
                    is_error = False
                except (PermissionError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    output = str(exc)
                    is_error = True
                client.beta.sessions.events.send(
                    session_id=session_id,
                    events=[{
                        "type": "user.custom_tool_result",
                        "custom_tool_use_id": event.id,
                        "content": [{"type": "text", "text": output}],
                        **({"is_error": True} if is_error else {}),
                    }],
                )
            if event.type == "session.status_idle":
                reason = event.stop_reason.type
                if reason == "requires_action":
                    continue
                elif reason == "end_turn":
                    record.status = "done"
                elif reason == "budget_reached":
                    record.status = "paused_budget"
                else:
                    record.status = "failed"
                if record.status in ("done", "failed"):
                    # delete_branch=False: "done" means the branch is ready for
                    # review, and even "failed" can sit on top of real commits.
                    _teardown_dispatch_worktree(
                        Path(record.worktree_path), Path(record.project), record.id,
                        delete_branch=False,
                    )
                save_dispatch_record(record)
                return record
    record.status = "failed"
    _teardown_dispatch_worktree(
        Path(record.worktree_path), Path(record.project), record.id, delete_branch=False
    )
    save_dispatch_record(record)
    return record


def start_dispatch(client, project_path: Path, task_description: str) -> DispatchRecord:
    if active_dispatch() is not None:
        raise RuntimeError("a dispatch is already active — only one at a time")

    dispatch_id = str(uuid.uuid4())[:8]
    worktree_path = None
    try:
        agent_id, environment_id = ensure_agent_and_environment(client)
        worktree_path = create_dispatch_worktree(project_path, dispatch_id)
        session = client.beta.sessions.create(
            agent=agent_id,
            environment_id=environment_id,
            budget={"type": "limit", "max_list_cost": {"amount": "500", "currency": "USD"}},
        )
    except Exception as exc:
        # Nothing has been written to the registry yet, so the one-dispatch
        # lock was never taken — there is nothing to unwind. This catches
        # git-worktree-add failures, the missing-sandbox-exec fail-closed
        # RuntimeError, and any Anthropic API error uniformly, since the
        # caller only needs one guarantee here: never a wedged lock.
        #
        # But if create_dispatch_worktree already succeeded before this
        # failure (e.g. the immediately-following sessions.create call
        # raised), a real worktree/branch was left on disk with no
        # DispatchRecord ever written to find it later — tear it down
        # best-effort here, before re-raising. delete_branch=True: no session
        # ever existed, so nothing was ever committed on that branch; it is
        # pure orphan garbage, not a deliverable.
        if worktree_path is not None:
            _teardown_dispatch_worktree(
                worktree_path, project_path, dispatch_id, delete_branch=True
            )
        raise RuntimeError(f"failed to start dispatch: {exc}") from exc

    record = DispatchRecord(
        id=dispatch_id, project=str(project_path), task_description=task_description,
        session_id=session.id, worktree_path=str(worktree_path), status="running",
        started_at=datetime.now().isoformat(), pending_question=None, pending_question_event_id=None,
    )
    save_dispatch_record(record)

    try:
        client.beta.sessions.events.send(
            session_id=session.id,
            events=[{"type": "user.message", "content": [{"type": "text", "text": task_description}]}],
        )
        return _handle_stream(client, session.id, worktree_path, record)
    except Exception as exc:
        # The registry already holds this record as "running" — leaving it
        # there on any failure here would wedge every future dispatch
        # forever (C2). Mark it failed so active_dispatch() stops seeing it.
        #
        # If _handle_stream itself raised (rather than returning normally
        # with a terminal status), its own terminal-state teardown wiring
        # never ran — the function never reached its return. This is the
        # one remaining path that sets a terminal status without tearing
        # down the worktree, so it is done here, best-effort, same as
        # everywhere else. delete_branch=False: the session was live and the
        # agent may already have committed before the stream blew up.
        record.status = "failed"
        _teardown_dispatch_worktree(
            Path(record.worktree_path), Path(record.project), record.id, delete_branch=False
        )
        save_dispatch_record(record)
        raise RuntimeError(f"dispatch {dispatch_id} failed after starting: {exc}") from exc


def answer_dispatch(client, dispatch_id: str, answer: str) -> None:
    """Resume a paused dispatch by answering its ask_user question.

    Both remote calls below are wrapped in the same shape start_dispatch's
    second except block uses. Without it this is C2 all over again at a
    different call site: the record sits in an ACTIVE_STATUS ('running', or
    'paused_needs_input' if events.send is what raised), active_dispatch()
    keeps seeing it, and the one-dispatch lock is wedged forever.
    """
    record = load_dispatch_record(dispatch_id)
    if record is None or record.status != "paused_needs_input":
        raise ValueError(f"dispatch {dispatch_id} is not waiting on a question")
    try:
        client.beta.sessions.events.send(
            session_id=record.session_id,
            events=[{
                "type": "user.custom_tool_result",
                "custom_tool_use_id": record.pending_question_event_id,
                "content": [{"type": "text", "text": answer}],
            }],
        )
        record.status = "running"
        record.pending_question = None
        # cancel_dispatch already clears both fields; the question has now been
        # answered, so the event id it was waiting on is stale too.
        record.pending_question_event_id = None
        save_dispatch_record(record)
        _handle_stream(client, record.session_id, Path(record.worktree_path), record)
    except Exception as exc:
        # delete_branch=False: this dispatch has been running for a while and
        # very likely has real commits on its branch (Finding 1).
        record.status = "failed"
        _teardown_dispatch_worktree(
            Path(record.worktree_path), Path(record.project), record.id, delete_branch=False
        )
        save_dispatch_record(record)
        raise RuntimeError(f"dispatch {dispatch_id} failed while answering: {exc}") from exc


def cancel_dispatch(dispatch_id: str) -> DispatchRecord:
    """Cancel the given dispatch: tear down its worktree/branch and mark it
    'cancelled', freeing the one-dispatch lock ('cancelled' is not in
    ACTIVE_STATUSES). Does not contact the Anthropic API — the session is
    simply abandoned; nothing else in this module polls it once the record
    leaves ACTIVE_STATUSES."""
    record = load_dispatch_record(dispatch_id)
    if record is None:
        raise ValueError(f"no dispatch record for id {dispatch_id!r}")
    if record.status not in ACTIVE_STATUSES:
        raise ValueError(f"dispatch {dispatch_id} is not active (status={record.status!r})")
    # delete_branch=True: an explicit user cancel says the work is unwanted,
    # so unlike the terminal-state paths there is nothing to preserve.
    _teardown_dispatch_worktree(
        Path(record.worktree_path), Path(record.project), record.id, delete_branch=True
    )
    record.status = "cancelled"
    record.pending_question = None
    record.pending_question_event_id = None
    save_dispatch_record(record)
    return record
