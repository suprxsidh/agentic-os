"""Live Claude Code sessions in WezTerm panes (phone block 4, step 1), and in Antigravity
terminals through the Kai Terminal Bridge extension (antigravity-ext/, antigravity_link.py).

list_sessions() and tail() read. say() types, and holds all the guards:
only panes running `claude`, only at a Claude prompt, and a stricter filter
for work panes. Every call writes one line to the phone log. Pane text is
data: nothing here runs a shell (argv lists only).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import os
import subprocess
import time
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import antigravity_link as ag
from . import phone_link as pl

KEYS = {"1": "1", "2": "2", "3": "3", "Enter": "\r", "Esc": "\x1b",
        "Up": "\x1b[A", "Down": "\x1b[B"}
WORK_MAX_CHARS = 500
LOG_LINE_CHARS = 200
WEZTERM_TIMEOUT_S = 10

_WORK_ROOTS = ("Intern Projects", "Eagle Eye Networks")
_WORK_WORDS = re.compile(r"videosearch|eagle[\s-]?eye", re.I)

_SECRET = re.compile(
    r"sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?:password|passwd|pwd|secret|api[_-]?key|token)\s*[=:]\s*\S{4,}"
    r"|(?:password|passwd|pwd)\s+(?:is|was)\s+\S{4,}",
    re.I,
)
_PERSONAL = re.compile(
    r"suprxsidh|gh\s+auth\s+switch|gh\s+repo\s+(?:create|edit)"
    r"|(?:git\s+push|git\s+remote\s+add)\b.*(?:github\.com[:/](?!suprasidh-een)|gitlab|bitbucket)"
    r"|\b(?:cp|mv|rsync|scp)\b.*(?:coding-projects|opencode-projects|Dropbox|iCloud|Google\s?Drive|gmail)",
    re.I,
)
_PIPE_SH = re.compile(r"(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", re.I)
_CMD_END = r"[^;&|\n]*"          # the rest of one command: stops at ; & | or a newline
_RM = re.compile(r"\brm\b(" + _CMD_END + ")", re.I)
_FIND_DELETE = re.compile(r"\bfind\b" + _CMD_END + r"(?:\s-delete\b|\s-exec\s+rm\b)", re.I)
_FORCE_PUSH = re.compile(
    r"\bgit\b" + _CMD_END + r"\bpush\b" + _CMD_END
    + r"(?:\s--force(?:-with-lease|-if-includes)?\b|\s-[a-z]*f[a-z]*\b|\s\+\S)", re.I)
_REMOTE_COPY = re.compile(r"\b(?:scp|rsync)\b(" + _CMD_END + ")", re.I)
_REMOTE_ARG = re.compile(r"^(?:[^\s:/@]+@)?[^\s:/@]+:|://")   # host:path, user@host:path, scheme://


def _normalise(text: str) -> str:
    """NFKC (fullwidth and lookalike forms become plain), invisible format characters dropped."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def _rm_recursive_force(text: str) -> bool:
    """rm with both r and f: -rf, -fr, -r -f, -Rf, --recursive --force, in any order."""
    for m in _RM.finditer(text):
        flags = set()
        for tok in m.group(1).split():
            if tok == "--recursive":
                flags.add("r")
            elif tok == "--force":
                flags.add("f")
            elif tok.startswith("-") and not tok.startswith("--"):
                flags.update(tok[1:].lower())
        if {"r", "f"} <= flags:
            return True
    return False


def _remote_copy(text: str) -> bool:
    return any(_REMOTE_ARG.search(tok) for m in _REMOTE_COPY.finditer(text)
               for tok in m.group(1).split() if not tok.startswith("-"))


class SessionError(Exception):
    pass


# ---------- wezterm calls (one place, so tests can stub them) ----------

_WEZTERM_PATHS = ("/opt/homebrew/bin/wezterm", "/usr/local/bin/wezterm",
                  "/Applications/WezTerm.app/Contents/MacOS/wezterm")


def _wezterm_bin() -> str:
    """agentd runs under launchd with a short PATH, so look in the usual install places."""
    return shutil.which("wezterm") or next((p for p in _WEZTERM_PATHS if os.access(p, os.X_OK)), "wezterm")


def _wezterm(*args: str, input_text: str | None = None) -> str:
    try:
        r = subprocess.run([_wezterm_bin(), "cli", *args], capture_output=True, text=True,
                           timeout=WEZTERM_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SessionError(f"wezterm: {e}") from e
    if r.returncode != 0:
        raise SessionError(f"wezterm {args[0]} failed: {r.stderr.strip()[:200]}")
    return r.stdout


def _foreground_commands(tty: str) -> list[str]:
    """Names of foreground processes on a tty (stat has '+')."""
    try:
        r = subprocess.run(["ps", "-t", tty.removeprefix("/dev/"), "-o", "stat=,comm="],
                           capture_output=True, text=True, timeout=WEZTERM_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in r.stdout.splitlines():
        stat, _, comm = line.strip().partition(" ")
        if "+" in stat:
            out.append(Path(comm.strip()).name)
    return out


# ---------- listing ----------

def _cwd_path(cwd_url: str) -> str:
    return unquote(urlparse(cwd_url).path) if cwd_url else ""


def is_work_cwd(cwd: str) -> bool:
    if not cwd:
        return True       # unknown folder: take the strict side
    home = str(Path.home())
    for root in _WORK_ROOTS:
        if cwd == f"{home}/{root}" or cwd.startswith(f"{home}/{root}/"):
            return True
    return bool(_WORK_WORDS.search(cwd))


def _panes() -> list[dict]:
    try:
        return json.loads(_wezterm("list", "--format", "json"))
    except json.JSONDecodeError as e:
        raise SessionError("wezterm list gave bad JSON") from e


def _pane_info(p: dict) -> dict:
    cwd = _cwd_path(p.get("cwd", ""))
    return {"pane_id": p["pane_id"], "title": p.get("title", ""), "cwd": cwd,
            "is_work": is_work_cwd(cwd)}


def _is_claude(p: dict) -> bool:
    tty = p.get("tty_name")
    return bool(tty) and "claude" in _foreground_commands(tty)


def _process_table() -> list[dict]:
    """All processes: pid, ppid, tty, program path. [] when ps fails."""
    try:
        r = subprocess.run(["ps", "-axo", "pid=,ppid=,tty=,comm="], capture_output=True, text=True,
                           timeout=WEZTERM_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4 and parts[0].isdigit() and parts[1].isdigit():
            rows.append({"pid": int(parts[0]), "ppid": int(parts[1]), "tty": parts[2], "comm": parts[3]})
    return rows


def _proc_cwd(pid: int) -> str:
    try:
        r = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True,
                           text=True, timeout=WEZTERM_TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return next((ln[1:] for ln in r.stdout.splitlines() if ln.startswith("n")), "")


def _terminal_app(pid: int, table: dict[int, dict]) -> str:
    """Name of the app (from the nearest ancestor inside an .app bundle) that hosts a process."""
    seen = set()
    while pid in table and pid not in seen:
        seen.add(pid)
        head, sep, _ = table[pid]["comm"].partition(".app/")
        if sep:
            return head.rsplit("/", 1)[-1]
        pid = table[pid]["ppid"]
    return "unknown terminal"


def _ancestors(pid: int, table: dict[int, dict]) -> list[int]:
    out, seen = [], set()
    while pid in table and pid not in seen:
        seen.add(pid)
        out.append(pid)
        pid = table[pid]["ppid"]
    return out


def _ext_matches(claude: list[dict], table: dict[int, dict]) -> tuple[dict[int, dict], str]:
    """Match Claude processes to Antigravity extension terminals by process ancestry.
    Returns ({claude pid: {"ep", "pid"}}, reason when nothing can be matched). A process is matched only when
    exactly one terminal shell is its ancestor and that terminal holds Claude on one tty. Never guessed."""
    try:
        terms = ag.terminals()
    except ag.AntigravityError as e:
        return {}, str(e)
    by_shell = {(t["ep"], t["pid"]): t for t in terms}
    hit: dict[int, list[tuple[str, int]]] = {}
    ttys: dict[tuple[str, int], set[str]] = {}
    for p in claude:
        keys = [k for k in by_shell if k[1] in _ancestors(p["pid"], table)]
        hit[p["pid"]] = keys
        for k in keys:
            ttys.setdefault(k, set()).add(p["tty"])
    out: dict[int, dict] = {}
    why = "no Antigravity terminal matches this Claude process"
    for p in claude:
        keys = hit[p["pid"]]
        if len(keys) > 1:
            why = "more than one Antigravity terminal matches this Claude process"
        elif len(keys) == 1 and len(ttys[keys[0]]) > 1:
            why = "one Antigravity terminal holds Claude on two ttys"
        elif len(keys) == 1:
            out[p["pid"]] = {"ep": keys[0][0], "pid": keys[0][1]}
    return out, why


def other_terminal_sessions(covered_ttys: set[str]) -> list[dict]:
    """Claude processes on a tty that WezTerm does not drive (Terminal, iTerm, Ghostty, an IDE
    terminal). One entry per tty. Read-only, except a Claude in an Antigravity terminal that the
    Kai Terminal Bridge extension maps to exactly one shell: that one can be typed into."""
    procs = _process_table()
    table = {p["pid"]: p for p in procs}
    claude = [p for p in sorted(procs, key=lambda x: x["pid"])
              if Path(p["comm"]).name == "claude" and p["tty"] not in ("??", "?", "")
              and p["tty"].removeprefix("/dev/") not in covered_ttys]
    apps = {p["pid"]: _terminal_app(p["pid"], table) for p in claude}
    ext: dict[int, dict] = {}
    ext_why = ""
    if any(a.startswith("Antigravity") for a in apps.values()):
        ext, ext_why = _ext_matches([p for p in claude if apps[p["pid"]].startswith("Antigravity")], table)
    out, seen_tty = [], set()
    for p in claude:
        if p["tty"] in seen_tty:
            continue
        seen_tty.add(p["tty"])
        cwd = _proc_cwd(p["pid"])
        row = {"pane_id": -p["pid"], "title": "", "cwd": cwd, "is_work": is_work_cwd(cwd),
               "read_only": True, "terminal": apps[p["pid"]]}
        if p["pid"] in ext:
            row["read_only"] = False
            row["ext"] = ext[p["pid"]]
        elif apps[p["pid"]].startswith("Antigravity"):
            row["read_only_reason"] = ext_why
        out.append(row)
    return out


def list_sessions() -> list[dict]:
    """Claude sessions: WezTerm panes whose foreground process is `claude` (one entry per pane and
    per tty), then Claude in other terminal apps, marked read_only."""
    try:
        panes = _panes()
    except SessionError:
        panes = []                       # WezTerm not running: other terminals still count
    rows, seen_pane, seen_tty = [], set(), set()
    for p in panes:
        tty = (p.get("tty_name") or "").removeprefix("/dev/")
        if p["pane_id"] in seen_pane or (tty and tty in seen_tty) or not _is_claude(p):
            continue
        seen_pane.add(p["pane_id"])
        seen_tty.add(tty)
        rows.append({**_pane_info(p), "read_only": False, "terminal": "WezTerm"})
    covered = {(p.get("tty_name") or "").removeprefix("/dev/") for p in panes} - {""}
    rows += other_terminal_sessions(covered)
    pl.log_event("claude_list", ok=True, count=len(rows))
    return rows


def _find_claude_pane(pane_id: int) -> dict:
    if pane_id < 0:
        raise SessionError("that session runs in another terminal app: read-only, Kai cannot read or type there")
    for p in _panes():
        if p["pane_id"] == pane_id:
            if not _is_claude(p):
                raise SessionError(f"pane {pane_id} is not running claude")
            return p
    raise SessionError(f"pane {pane_id} not found")


def _cut(text: str) -> list[str]:
    """Screen lines for the log: cut short, a line that looks like a secret hidden."""
    return [_shown(ln) for ln in text.splitlines()]


# ---------- terminal escapes ----------
# The pane text is fetched WITH escapes so the phone can draw colours. Everything else (secret masking, the
# 200-char log cut, the screen hash, state detection, approval checks) works on the PLAIN text, with every
# escape removed, so a colour code can never split a secret or change a hash. The phone gets only SGR codes.

PHONE_COLOURS = True   # False: the phone gets plain lines, as before

_ESC_ANY = re.compile(
    r"\x1b\][^\x07\x1b\n]*(?:\x07|\x1b\\)?"       # OSC (hyperlinks, titles): up to BEL or ST
    r"|\x1b[PX^_][^\x1b\n]*(?:\x1b\\)?"             # DCS, SOS, PM, APC strings: up to ST
    r"|\x1b\[([0-?]*)([ -/]*)([@-~])"                # CSI: groups are params, intermediates, final byte
    r"|\x1b[ -/]*[0-~]"                              # other escapes, e.g. ESC ( B
    r"|[\x00-\x08\x0b-\x1f\x7f]"                       # stray control characters (\n and \t stay)
)


def strip_escapes(text: str) -> str:
    """Plain text: every escape sequence and control character gone, except newline and tab."""
    return _ESC_ANY.sub("", text.replace("\r\n", "\n"))


def _sgr(params: str) -> str:
    """One SGR parameter string rewritten in the plain semicolon form the phone parses: 38:2::R:G:B becomes
    38;2;R;G;B. Underline colours and unknown shapes are dropped. Returns "" for an unusable string."""
    out = []
    for group in params.split(";"):
        parts = group.split(":")
        if not all(x == "" or x.isdigit() for x in parts):
            return ""
        head = parts[0]
        if head in ("38", "48") and len(parts) > 1:
            if parts[1] == "2":
                nums = [x for x in parts[2:]]
                if len(nums) == 4:           # colour-space id in front
                    nums = nums[1:]
                if len(nums) != 3 or "" in nums:
                    return ""
                out.append(";".join([head, "2", *nums]))
            elif parts[1] == "5" and len(parts) == 3 and parts[2]:
                out.append(f"{head};5;{parts[2]}")
            else:
                return ""
        elif head == "58":
            continue
        else:
            out.append(head)             # "4:3" (curly underline) keeps only "4"
    text = ";".join(out)
    return text if len(text) <= 80 else ""


def _tokens(raw_line: str):
    """Yield ("text", s) and ("sgr", "\x1b[...m") for one raw line. Every other escape is dropped."""
    pos = 0
    for m in _ESC_ANY.finditer(raw_line):
        if m.start() > pos:
            yield "text", raw_line[pos:m.start()]
        pos = m.end()
        if m.group(3) == "m" and not m.group(2):
            params = _sgr(m.group(1))
            if params or m.group(1) == "":
                yield "sgr", f"\x1b[{params}m"
    if pos < len(raw_line):
        yield "text", raw_line[pos:]


def phone_line(raw_line: str, limit: int | None = None) -> str:
    """One screen line for the phone: only SGR colour codes plus phone-safe text, cut to [limit] visible
    characters (escapes do not count, and none is ever cut in half). Plain when PHONE_COLOURS is off."""
    limit = REPLY_LINE_CHARS if limit is None else limit
    if not PHONE_COLOURS:
        return phone_safe(strip_escapes(raw_line))[:limit]
    out, seen, coloured = [], 0, False
    for kind, piece in _tokens(raw_line.replace("\r", "")):
        if kind == "sgr":
            out.append(piece)
            coloured = True
            continue
        piece = phone_safe(piece)
        if seen + len(piece) >= limit:
            out.append(piece[:limit - seen])
            seen = limit
            break
        out.append(piece)
        seen += len(piece)
    if coloured:
        out.append("\x1b[0m")
    return "".join(out)


def _get_raw(pane_id: int, n: int) -> str:
    return _wezterm("get-text", "--pane-id", str(pane_id), "--start-line", str(-n), "--escapes")


def _get_text(pane_id: int, n: int) -> str:
    """The pane text with every escape removed. All logic uses this."""
    return strip_escapes(_get_raw(pane_id, n))


def _tail_raw(pane_id: int, n: int) -> list[str]:
    """Last n raw lines (escapes still in) of a Claude pane. Raises SessionError."""
    n = max(1, min(int(n), 500))
    try:
        _find_claude_pane(pane_id)
        raw = _get_raw(pane_id, n)
    except SessionError as e:
        pl.log_event("claude_tail", ok=False, pane=pane_id, why=str(e))
        raise
    lines = raw.replace("\r\n", "\n").rstrip("\n").split("\n")[-n:]
    pl.log_event("claude_tail", ok=True, pane=pane_id, n=n, lines=len(lines))   # the count, never the text
    return lines


def tail(pane_id: int, n: int = 60) -> str:
    """Last n lines of a Claude pane (screen plus scrollback), plain text."""
    plain = (strip_escapes(ln) for ln in _tail_raw(pane_id, n))
    return "\n".join("[redacted]" if _SECRET.search(ln) else ln for ln in plain)


def tail_phone_lines(pane_id: int, n: int = 60) -> list[str]:
    """Last n lines for the phone: SGR colour codes kept, every other escape gone, each line cut to
    REPLY_LINE_CHARS visible characters."""
    return [
        "[redacted]" if _SECRET.search(strip_escapes(ln)) else phone_line(ln)
        for ln in _tail_raw(pane_id, n)
    ]


VIEW_FOOTER_LINES = 12      # the same bottom lines the tap hash covers: what a tap acts on
VIEW_SEPARATOR = "\x1b[2m---- screen now ----\x1b[0m"


def pane_view_lines(pane_id: int, n: int = 60) -> list[str]:
    """What the phone shows for a pane. A TUI redraws in place, so its screen can keep old text in the
    top rows. When the pane has a transcript, show that (clean, in order), then the live bottom of the
    screen so menus and the input box stay visible. No transcript: the screen, as before."""
    screen = tail_phone_lines(pane_id, n)            # also checks the pane is a Claude pane
    try:
        from . import claude_transcripts as ct
        sid = ct.pane_sessions().get(str(pane_id))
        body = ct.tail_text(sid, n, REPLY_LINE_CHARS) if sid else []
    except (LookupError, OSError):
        body = []
    if not body:
        return screen
    footer = [ln for ln in screen if strip_escapes(ln).strip()][-VIEW_FOOTER_LINES:]
    keep = max(1, n - len(footer) - 1)
    return [phone_safe(ln)[:REPLY_LINE_CHARS] for ln in body[-keep:]] + [VIEW_SEPARATOR] + footer


# ---------- say ----------

_APPROVAL = re.compile(r"Do you want|Esc to cancel|\(y/n\)|❯\s*1\.\s|^\s*1\.\s+Yes", re.I | re.M)


def _tail_lines(screen: str) -> list[str]:
    return [ln for ln in screen.rstrip().splitlines() if ln.strip()][-12:]


# Parts of a screen that change every second without changing the question: digits (timers, token
# counts), bar and shade blocks (progress bars) and spinner glyphs. Live test 2026-11-22: the status
# line ticked between the phone's read and the tap, so every tap was refused.
_VOLATILE = re.compile(r"[0-9▀-▟⠀-⣿✢-✽·•⏵]+")


def screen_hash(screen: str) -> str:
    """Short hash of what the bottom of the pane shows, without the ticking parts. The phone sends
    it back with a tap."""
    block = "\n".join(_VOLATILE.sub("#", ln).rstrip() for ln in _tail_lines(screen))
    return hashlib.sha256(block.encode()).hexdigest()[:12]


class ScreenChanged(SessionError):
    """The pane no longer shows the screen the tap answered. Carries the new screen."""

    def __init__(self, screen: str):
        super().__init__("the screen changed: look at it again, then tap")
        self.lines = [phone_safe(ln)[:REPLY_LINE_CHARS] for ln in screen.rstrip("\n").splitlines()[-TAIL_MAX_LINES:]]
        self.hash = screen_hash(screen)


def shows_approval(screen: str) -> bool:
    """True when the bottom of the pane shows a permission or choice menu."""
    return bool(_APPROVAL.search("\n".join(_tail_lines(screen))))


def looks_like_claude_prompt(screen: str) -> bool:
    """True when the bottom of the pane shows Claude's input box or a permission menu."""
    tail_lines = _tail_lines(screen)
    if shows_approval(screen):
        return True
    has_rule = any(ln.strip().startswith("─") or ln.strip().startswith("╭") for ln in tail_lines)
    has_input = any(re.match(r"\s*(❯|>|│\s*>)", ln) for ln in tail_lines)
    return has_rule and has_input


def work_filter(text: str) -> str | None:
    """Return a refusal reason for text sent to a work pane, or None when allowed."""
    if len(text) > WORK_MAX_CHARS:
        return f"work pane: text over {WORK_MAX_CHARS} characters"
    text = _normalise(text)
    if _SECRET.search(text):
        return "work pane: text looks like a secret"
    if _PERSONAL.search(text):
        return "work pane: push or copy to a personal account"
    if _rm_recursive_force(text) or _FIND_DELETE.search(text) or _PIPE_SH.search(text):
        return "work pane: rm -rf, find -delete or curl | sh shape"
    if _FORCE_PUSH.search(text):
        return "work pane: force push"
    if _remote_copy(text):
        return "work pane: scp or rsync to a remote host"
    return None


def _check_text(text: str) -> None:
    if not text:
        raise SessionError("nothing to send")
    if any(ord(c) < 32 or 127 <= ord(c) <= 159 or c in _BIDI for c in text):  # C0, DEL, C1, bidi
        raise SessionError("text has control characters")


_BIDI = set("‎‏‪‫‬‭‮⁦⁧⁨⁩")


def _shown(text: str) -> str:
    """Text for the log: hidden when it looks like a secret, else cut to one log line."""
    return "[redacted]" if _SECRET.search(text) else text[:LOG_LINE_CHARS]


# ---------- Antigravity terminals (typing goes through the extension, guards read the transcript) ----------

class ExtScreenChanged(ScreenChanged):
    """Like ScreenChanged, for a session with no screen: the session state or transcript moved on."""

    def __init__(self, info: dict):
        SessionError.__init__(self, "the session changed: look at it again, then tap")
        try:
            from . import claude_transcripts as ct
            raw = ct.tail(info["sid"], TAIL_MAX_LINES)
        except Exception:
            raw = []
        self.lines = [phone_safe(ln)[:REPLY_LINE_CHARS] for ln in raw]
        self.hash = _ext_hash(info)


def _ext_hash(info: dict) -> str:
    return hashlib.sha256(f"{info['sid']}|{info['state']}|{info['mtime']}".encode()).hexdigest()[:12]


def _ext_session(pane_id: int) -> dict:
    """The writable Antigravity session behind a negative pane id, with its transcript state.
    Raises SessionError (a plain reason) when it is read-only or cannot be told apart."""
    rows = list_sessions()
    row = next((r for r in rows if r["pane_id"] == pane_id), None)
    if row is None:
        raise SessionError("session not found: it may have closed")
    if row.get("read_only") or not row.get("ext"):
        raise SessionError("read-only: " + (row.get("read_only_reason") or "this terminal app is not driven by Kai"))
    if sum(1 for r in rows if r["cwd"] == row["cwd"]) > 1:
        raise SessionError("read-only: two Claude sessions run in this folder, Kai cannot tell which is which")
    t = next((t for t in _transcripts() if t["cwd"] and t["cwd"] == row["cwd"]), None)   # newest first
    if t is None:
        raise SessionError("no transcript for this session: Kai cannot tell whether it waits for approval")
    return {"row": row, "state": t["state"], "sid": t["session_id"], "mtime": t["mtime"], "work": row["is_work"]}


def _ext_send(info: dict, text_or_key: str, is_key: bool) -> None:
    e = info["row"]["ext"]
    try:
        if is_key:
            ag.key(e["ep"], e["pid"], text_or_key)
        else:
            ag.send(e["ep"], e["pid"], text_or_key, True)
    except ag.AntigravityError as err:
        raise SessionError(str(err)) from err


def _say_ext(pane_id: int, text_or_key: str, expect_hash: str | None) -> str:
    is_key = text_or_key in KEYS
    work, snap = False, []
    try:
        info = _ext_session(pane_id)
        work, snap = info["work"], [f"transcript state: {info['state']}"]
        if expect_hash and _ext_hash(info) != expect_hash:
            raise ExtScreenChanged(info)
        if is_key:
            if text_or_key in APPROVAL_KEYS and info["state"] != "waiting":
                raise SessionError("no approval menu is open (by the transcript): Kai sends no menu key")
        else:
            if info["state"] != "idle":
                raise SessionError(f"the session is {info['state']}: Kai types only when it is idle")
            _check_text(text_or_key)
            if work and (why := work_filter(text_or_key)):
                raise SessionError(why)
        if expect_hash:
            again = _ext_session(pane_id)
            if _ext_hash(again) != expect_hash:
                raise ExtScreenChanged(again)
        _ext_send(info, text_or_key, is_key)
    except SessionError as e:
        pl.log_event("claude_say", ok=False, pane=pane_id, work=work, text=_shown(text_or_key), why=str(e), screen=snap)
        raise
    pl.log_event("claude_say", ok=True, pane=pane_id, work=work, text=_shown(text_or_key), screen=snap)
    return "sent"


def _press_key_ext(pane_id: int, name: str) -> str:
    work = False
    try:
        if name not in PHONE_KEYS:
            raise SessionError("unknown key")
        info = _ext_session(pane_id)
        work = info["work"]
        if work:
            raise SessionError("work pane: Kai does not type there")
        if name in SUBMIT_KEYS and info["state"] != "idle":
            raise SessionError(f"the session is {info['state']}: Enter keys only when idle, use the approval buttons for a menu")
        _ext_send(info, name, True)
    except SessionError as e:
        pl.log_event("claude_key", ok=False, pane=pane_id, work=work, key=str(name)[:30], why=str(e))
        raise
    pl.log_event("claude_key", ok=True, pane=pane_id, work=work, key=name)
    return "sent"


def say(pane_id: int, text_or_key: str, expect_hash: str | None = None) -> str:
    """Type text (then Enter) or one key into a Claude pane. Raises SessionError when refused.
    With expect_hash, acts only if the pane still shows the screen with that hash."""
    if pane_id < 0:
        return _say_ext(pane_id, text_or_key, expect_hash)
    is_key = text_or_key in KEYS
    work = False
    snap: list[str] = []
    try:
        pane = _find_claude_pane(pane_id)
        work = is_work_cwd(_cwd_path(pane.get("cwd", "")))
        screen = _get_text(pane_id, TAIL_MAX_LINES if expect_hash else 15)
        snap = _cut(screen.rstrip("\n"))[-8:]
        if expect_hash and screen_hash(screen) != expect_hash:
            raise ScreenChanged(screen)
        if not looks_like_claude_prompt(screen):
            raise SessionError(f"pane {pane_id} does not show a Claude prompt")
        if not is_key:
            # Text ends with Enter, and Enter picks the highlighted menu option: no text on a menu.
            if shows_approval(screen):
                raise SessionError("an approval menu is open: answer it with the keys and a tap")
            _check_text(text_or_key)
            if work and (why := work_filter(text_or_key)):
                raise SessionError(why)
        if expect_hash:  # read again just before sending: the screen may change during the checks
            again = _get_text(pane_id, TAIL_MAX_LINES)
            if screen_hash(again) != expect_hash:
                raise ScreenChanged(again)
    except SessionError as e:
        pl.log_event("claude_say", ok=False, pane=pane_id, work=work, text=_shown(text_or_key), why=str(e), screen=snap)
        raise
    try:
        if is_key:
            _wezterm("send-text", "--pane-id", str(pane_id), "--no-paste", KEYS[text_or_key])
        else:
            _wezterm("send-text", "--pane-id", str(pane_id), "--", text_or_key)  # "-x" text is not a flag
            _wezterm("send-text", "--pane-id", str(pane_id), "--no-paste", "\r")
    except SessionError as e:
        pl.log_event("claude_say", ok=False, pane=pane_id, work=work, text=_shown(text_or_key),
                     why=str(e), screen=snap)
        raise
    pl.log_event("claude_say", ok=True, pane=pane_id, work=work, text=_shown(text_or_key), screen=snap)
    return "sent"


# ---------- phone key bar (named Claude Code shortcuts) ----------

# Name -> raw chunks, each sent with `send-text --no-paste`. Source: code.claude.com interactive-mode docs.
# ctrl+enter ("send queued messages now") needs a terminal that reports extended keys; its twin
# Ctrl+X Ctrl+S (bytes 0x18 0x13) works in any terminal, so `send_now` sends that.
# Alt keys need Option as Meta: they arrive as ESC then the letter.
PHONE_KEYS: dict[str, tuple[str, ...]] = {
    "enter": ("\r",), "esc": ("\x1b",), "esc_esc": ("\x1b", "\x1b"), "tab": ("\t",),
    "shift_tab": ("\x1b[Z",), "up": ("\x1b[A",), "down": ("\x1b[B",),
    "right": ("\x1b[C",), "left": ("\x1b[D",),
    "ctrl_c": ("\x03",), "ctrl_d": ("\x04",), "ctrl_l": ("\x0c",), "ctrl_r": ("\x12",),
    "ctrl_o": ("\x0f",), "ctrl_b": ("\x02",), "ctrl_t": ("\x14",), "ctrl_g": ("\x07",),
    "ctrl_j": ("\n",), "send_now": ("\x18\x13",), "alt_p": ("\x1bp",), "alt_t": ("\x1bt",),
}
SUBMIT_KEYS = {"enter", "ctrl_j", "send_now"}   # would pick the highlighted option on an approval menu
KEY_GAP_S = 0.12                                # between the two Esc of esc_esc


def press_key(pane_id: int, name: str) -> str:
    """Send one named shortcut to a Claude pane. Raises SessionError when refused.
    Unlike say(), no Claude prompt is needed: the transcript view (ctrl+o) hides it, and Esc must leave it."""
    if pane_id < 0:
        return _press_key_ext(pane_id, name)
    work = False
    try:
        if name not in PHONE_KEYS:
            raise SessionError("unknown key")
        pane = _find_claude_pane(pane_id)       # a pane below 0 is read-only: refused here
        work = is_work_cwd(_cwd_path(pane.get("cwd", "")))
        if work:
            raise SessionError("work pane: Kai does not type there")
        if name in SUBMIT_KEYS and shows_approval(_get_text(pane_id, 15)):
            raise SessionError("an approval menu is open: answer it with the approval buttons")
        for i, chunk in enumerate(PHONE_KEYS[name]):
            if i:
                time.sleep(KEY_GAP_S)
            _wezterm("send-text", "--pane-id", str(pane_id), "--no-paste", chunk)
    except SessionError as e:
        pl.log_event("claude_key", ok=False, pane=pane_id, work=work, key=str(name)[:30], why=str(e))
        raise
    pl.log_event("claude_key", ok=True, pane=pane_id, work=work, key=name)
    return "sent"


# ---------- phone messages (block 4, step 2) ----------

TAIL_MAX_LINES = 60
REPLY_LINE_CHARS = 400
REPLY_MAX_CHARS = 20000          # the relay refuses ciphertext over 40000 characters
READ_REPLY_TTL_S = 3600          # pane text lives 1 hour on the relay, not 7 days
APPROVAL_KEYS = {"1", "2", "3", "Enter", "Up", "Down"}   # Enter picks the highlighted option; arrows move it; all need a tap


_RULE = re.compile(r"^\s*[─━╭╌┄]{3,}")
_BOXONLY = re.compile(r"^[\s─━│┃╭╮╰╯┌┐└┘├┤┬┴┼╌┄]*$")
_INPUT = re.compile(r"\s*(❯|>|│\s*>)")


# Footer, status, logo, version, model and welcome-banner lines: never a reply.
_NOT_REPLY = re.compile(
    r"/effort|auto mode|shift\+tab|tokens|caveman:|rolling:|Transcript saving|accept edits|"
    r"bypass permissions|\? for shortcuts|esc to interrupt|ctrl\+|Claude Code v?\d|Welcome back|"
    r"Tips for getting started|/help|Claude (Max|Pro|Team|Enterprise|API)|"
    r"\b(Opus|Sonnet|Haiku|Fable)\b[^.]{0,20}(\d|·)|^\s*[*✻✳✢✶]?\s*(low|medium|high|xhigh|max)\s*·|"
    r"[▐▛▜▌▝▘█▙▟▖▗]{2,}", re.I)
_FOLDER_LINE = re.compile(r"^\s*(~|/)[^\s]*\s*$")


def _last_above_input(screen: str) -> str:
    """Last non-empty conversation line above the rule over Claude's input box.
    The status and footer lines sit below the box, so they never count. No box: empty."""
    lines = screen.rstrip().splitlines()
    divider = None
    for i in range(len(lines) - 1, -1, -1):
        if _RULE.match(lines[i]):
            nxt = next((ln for ln in lines[i + 1:] if ln.strip()), "")
            if _INPUT.match(nxt):
                divider = i
                break
    if divider is None:
        return ""
    for ln in reversed(lines[:divider]):
        if ln.strip() and not _BOXONLY.match(ln) and not _NOT_REPLY.search(ln) \
                and not _FOLDER_LINE.match(ln):
            return ln.strip()[:LOG_LINE_CHARS]
    return ""


_ARROW_RIGHT = set("\u23f5\u25b6\u25b8\u25b7\u25ba\u276f\u276d\u2794\u279c\u27a4\u2023")
_KEEP = set("\u2713\u2714\u2022\u00b7\u2026\u2010\u2011\u2012\u2013\u2014\u2018\u2019\u201c\u201d")


def phone_safe(text: str) -> str:
    """Swap characters the phone's monospace font draws as empty boxes. Kept: ASCII, letters
    and digits of any script, box-drawing lines (U+2500-257F), common punctuation, check
    mark and bullet. Arrows become '>', Claude's block glyphs '#', shape and spinner
    symbols '*', emoji and private-use characters are dropped, other symbols become '?'."""
    out = []
    for c in text:
        o = ord(c)
        if c in "\n\t" or 32 <= o < 127 or c in _KEEP or 0x2500 <= o <= 0x257F:
            out.append(c)
        elif c in _ARROW_RIGHT:
            out.append(">")
        elif 0x2580 <= o <= 0x259F:
            out.append("#")
        elif 0x23E9 <= o <= 0x23FF or 0x25A0 <= o <= 0x25FF or 0x2600 <= o <= 0x27BF \
                or 0x2B00 <= o <= 0x2BFF:
            out.append("*")
        elif o == 0x2190 or c == "\u25c0":
            out.append("<")
        elif o in (0x2191, 0x2193):
            out.append("|")
        elif o == 0x2192:
            out.append(">")
        elif o >= 0x1F000 or 0xFE00 <= o <= 0xFE0F or o in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF):
            continue
        else:
            cat = unicodedata.category(c)
            if cat[0] in "LMNPZ" and cat != "Zl" and cat != "Zp":
                out.append(c if cat[0] != "Z" else " ")
            elif cat in ("Co", "Cn", "Cs", "Cc", "Cf"):
                continue
            else:
                out.append("?")
    return "".join(out)


def _state_and_last(screen: str) -> tuple[str, str]:
    block = "\n".join([ln for ln in screen.rstrip().splitlines() if ln.strip()][-12:])
    if _APPROVAL.search(block):
        state = "waiting"
    elif looks_like_claude_prompt(screen):
        state = "idle"
    else:
        state = "working"
    last = _last_above_input(screen)
    return state, last


_BG = re.compile(r"(\d+) background (agent|task)s?", re.I)


def screen_status(screen: str) -> dict:
    """{"state", "note"} for the chat chip. State is the same as _state_and_last; note names
    background agents or tasks shown at the bottom of the screen."""
    state, _ = _state_and_last(screen)
    bottom = "\n".join([ln for ln in screen.rstrip().splitlines() if ln.strip()][-6:])
    m = None
    for m in _BG.finditer(bottom):
        pass
    note = ""
    if m:
        n = int(m.group(1))
        note = f"running {n} {m.group(2).lower()}{'' if n == 1 else 's'}"
    return {"state": state, "note": note}


_OPTION = re.compile(r"^[\s\u2502\u2503|]*(?P<sel>[\u276f>])?\s*(?P<num>[1-9])[.)]\s+(?P<label>.+?)\s*[\u2502\u2503|]?\s*$")
_BORDER_CHARS = "\u2500\u2501\u2502\u2503\u256d\u256e\u2570\u256f\u250c\u2510\u2514\u2518\u251c\u2524\u254c\u2504|"


def parse_prompt(screen: str) -> dict | None:
    """The choice menu at the bottom of the pane as {"question", "options"}, or None when the pane
    shows no approval text. The last run of options numbered 1, 2, 3... counts."""
    if not shows_approval(screen):
        return None
    lines = [ln for ln in strip_escapes(screen).rstrip().splitlines() if ln.strip()][-20:]
    run: list[tuple[int, dict]] = []     # (line index, option) of the current run
    best: list[tuple[int, dict]] = []
    for i, ln in enumerate(lines):
        m = _OPTION.match(ln)
        if m:
            num = int(m.group("num"))
            opt = {"key": str(num), "label": phone_safe(m.group("label"))[:120], "selected": bool(m.group("sel"))}
            if num == 1:
                run = [(i, opt)]
            elif run and num == len(run) + 1:
                run.append((i, opt))
            else:
                run = []
            if run:
                best = list(run)
        # other lines (descriptions, borders) neither extend nor break the run
    if not best:
        return None
    first = best[0][0]
    question = ""
    for ln in reversed(lines[:first]):
        text = ln.strip(" \t" + _BORDER_CHARS).strip()
        if text:
            question = phone_safe(text)[:200]
            break
    return {"question": question, "options": [o for _, o in best]}


def _home_short(cwd: str) -> str:
    home = str(Path.home())
    return "~" + cwd[len(home):] if cwd.startswith(home) else cwd


def _transcripts() -> list[dict]:
    """Recent transcripts, newest first. A read failure leaves the pane list as it was."""
    try:
        from . import claude_transcripts as ct
        return ct.list_recent()
    except Exception:
        return []


def phone_sessions() -> list[dict]:
    unclaimed = _transcripts()
    try:
        from . import claude_transcripts as ct
        by_pane = ct.pane_sessions()
    except Exception:
        by_pane = {}
    panes = []
    for s in sorted(list_sessions(), key=lambda x: x["pane_id"]):
        try:
            if s.get("read_only") or s.get("ext"):
                raise SessionError("no screen to read")
            state, last = _state_and_last(_get_text(s["pane_id"], 15))
        except SessionError:
            state, last = "unknown", ""
        row = {"pane_id": s["pane_id"], "title": s["title"], "folder": _home_short(s["cwd"]),
               "state": state, "last": last, "is_work": s["is_work"], "kind": "pane"}
        if s.get("read_only"):
            row["read_only"] = True
            row["terminal"] = s.get("terminal", "")
            if s.get("read_only_reason"):
                row["read_only_reason"] = s["read_only_reason"]
        elif s.get("ext"):
            row["terminal"] = s.get("terminal", "")
        panes.append((s, row))

    def take(s: dict, row: dict, t: dict) -> None:
        unclaimed.remove(t)
        row["session_id"] = t["session_id"]
        row["state"] = t["state"]
        row["title"] = t["title"] or row["title"]
        row["last"] = t["last_assistant"] or row["last"]

    # 1. hook events: newest event of the pane names its session
    rest = []
    for s, row in panes:
        sid = by_pane.get(str(s["pane_id"]))
        t = next((t for t in unclaimed if sid and t["session_id"] == sid), None)
        if t is not None:
            take(s, row, t)
        else:
            rest.append((s, row))
    # 2. fallback: newest transcript with the same cwd that no other pane took (list is newest first)
    for s, row in rest:
        t = next((t for t in unclaimed if t["cwd"] and t["cwd"] == s["cwd"]), None)
        if t is not None:
            take(s, row, t)
    # Open = a live pane or a live claude process (list_sessions). A transcript no open pane
    # claimed is a finished or closed session: never listed (phone showed 24 h of old ones).
    rows = [row for _, row in panes]
    for r in rows:
        r["last"] = phone_safe(r["last"])
        r["title"] = phone_safe(r["title"])
    return rows


def _session_arg(msg: dict) -> str:
    sid = msg.get("session")
    if not isinstance(sid, str) or not sid:
        raise SessionError("bad session id")
    return sid


def _transcript_tail(sid: str, n: int) -> list[str]:
    from . import claude_transcripts as ct
    try:
        lines = ct.tail(sid, n)
    except LookupError as e:
        pl.log_event("claude_tail", ok=False, session=sid[:64], why=str(e))
        raise SessionError(str(e)) from e
    pl.log_event("claude_tail", ok=True, session=sid, n=n, lines=len(lines))
    return lines


def _pane_arg(msg: dict) -> int:
    pane = msg.get("pane")
    if not isinstance(pane, int) or isinstance(pane, bool):
        raise SessionError("bad pane id")
    return pane


CHAT_ITEMS = 40
CHAT_ITEM_CHARS = 4000


def _chat_items(sid: str) -> list[dict]:
    from . import claude_transcripts as ct
    try:
        items = ct.tail_items(sid, CHAT_ITEMS, CHAT_ITEM_CHARS)
    except LookupError as e:
        pl.log_event("claude_tail", ok=False, session=sid[:64], why=str(e))
        raise SessionError(str(e)) from e
    pl.log_event("claude_tail", ok=True, session=sid, n=CHAT_ITEMS, lines=len(items))
    return [{"role": it["role"], "text": phone_safe(it["text"])} for it in items]


def _chat_reply(reply_type: str, msg: dict, pane: int | None, sid: str, n: int) -> dict:
    """The tail reply for the phone's chat view (msg has chat: true)."""
    reply: dict = {"type": reply_type, "ok": True}
    items: list[dict] | None = None
    if pane is None:                                   # transcript-only session
        items = _chat_items(sid)
        state = "unknown"
        try:
            from . import claude_transcripts as ct
            state = next((t["state"] for t in ct.list_recent() if t["session_id"] == sid), "unknown")
        except Exception:
            pass
        reply.update(session_id=sid, lines=[], status={"state": state, "note": ""})
    elif pane < 0:                                     # Antigravity
        info = _ext_session(pane)
        items = _chat_items(info["sid"])
        reply.update(pane_id=pane, lines=[], status={"state": info["state"], "note": ""},
                     screen_hash=_ext_hash(info))
    else:
        screen = _get_text(pane, TAIL_MAX_LINES)
        _find_claude_pane(pane)
        sid_p = None
        try:
            from . import claude_transcripts as ct
            sid_p = ct.pane_sessions().get(str(pane))
            if sid_p:
                items = _chat_items(sid_p)
        except SessionError:
            items = None
        except Exception:
            items = None
        reply["pane_id"] = pane
        if not items:          # no transcript yet, or nothing readable in it: show the screen
            items = None
        if items is not None:
            reply["lines"] = []
        else:
            reply["lines"] = tail_phone_lines(pane, min(n, TAIL_MAX_LINES))
        reply["screen_hash"] = screen_hash(screen)
        reply["status"] = screen_status(screen)
        prompt = parse_prompt(screen)
        if prompt is not None:
            reply["prompt"] = prompt
    if items is not None:
        reply["items"] = items
        while reply["items"] and len(json.dumps(reply)) > REPLY_MAX_CHARS:
            reply["items"].pop(0)
    else:
        while reply.get("lines") and len(json.dumps(reply)) > REPLY_MAX_CHARS:
            reply["lines"].pop(0)
    return reply


def handle_phone_message(msg: dict) -> dict | None:
    """Answer a signed `sessions`, `tail` or `say` message. Returns the reply body
    (the drain adds `ack` and `ts`), or None for another type. Never raises."""
    kind = msg.get("type")
    if kind not in ("sessions", "tail", "say", "key"):
        return None
    reply_type = f"{kind}_reply"
    try:
        if kind == "key":
            if "pane" not in msg and "session" in msg:
                raise SessionError("read-only: this session has no WezTerm pane")
            pane = _pane_arg(msg)
            name = msg.get("key")
            if "text" in msg or not isinstance(name, str):
                raise SessionError("send a key name only")
            return {"type": reply_type, "ok": True, "pane_id": pane, "text": press_key(pane, name)}
        if kind == "sessions":
            return {"type": reply_type, "ok": True, "sessions": phone_sessions()}
        if kind == "tail":
            if "session" in msg and "pane" in msg:
                raise SessionError("send exactly one of pane or session")
            by_session = "session" in msg
            pane = None if by_session else _pane_arg(msg)
            sid = _session_arg(msg) if by_session else ""
            n = msg.get("n", TAIL_MAX_LINES)
            if not isinstance(n, int) or isinstance(n, bool) or n < 1:
                raise SessionError("bad n")
            if msg.get("chat") is True:
                return _chat_reply(reply_type, msg, pane, sid, n)
            if by_session:
                lines = [phone_safe(ln)[:REPLY_LINE_CHARS] for ln in _transcript_tail(sid, min(n, TAIL_MAX_LINES))]
                while lines and sum(len(x) + 1 for x in lines) > REPLY_MAX_CHARS:
                    lines.pop(0)
                return {"type": reply_type, "ok": True, "session_id": sid, "lines": lines}
            if pane < 0:
                info = _ext_session(pane)
                lines = [phone_safe(ln)[:REPLY_LINE_CHARS] for ln in _transcript_tail(info["sid"], min(n, TAIL_MAX_LINES))]
                while lines and sum(len(x) + 1 for x in lines) > REPLY_MAX_CHARS:
                    lines.pop(0)
                return {"type": reply_type, "ok": True, "pane_id": pane, "lines": lines, "screen_hash": _ext_hash(info)}
            lines = pane_view_lines(pane, min(n, TAIL_MAX_LINES))
            while lines and sum(len(x) + 1 for x in lines) > REPLY_MAX_CHARS:
                lines.pop(0)
            return {"type": reply_type, "ok": True, "pane_id": pane, "lines": lines,
                    "screen_hash": screen_hash(_get_text(pane, TAIL_MAX_LINES))}
        # say
        if "pane" not in msg and "session" in msg:
            shown = msg.get("text") if isinstance(msg.get("text"), str) else str(msg.get("key", ""))
            sid = msg["session"] if isinstance(msg["session"], str) else ""
            pl.log_event("claude_say", ok=False, session=sid[:64], text=_shown(shown),
                         why="read-only: transcript session")
            raise SessionError("read-only: this session has no WezTerm pane")
        pane = _pane_arg(msg)
        text, key = msg.get("text"), msg.get("key")
        if (text is None) == (key is None):
            raise SessionError("send exactly one of text or key")
        value = text if text is not None else key
        if not isinstance(value, str):
            raise SessionError("bad text")
        if key is not None and value not in KEYS:
            raise SessionError("unknown key")
        want = None
        if value in APPROVAL_KEYS:   # text "1" counts as the key
            if msg.get("tap") is not True:
                pl.log_event("claude_say", ok=False, pane=pane, text=value, why="approval key needs a tap")
                raise SessionError("approval key needs a tap")
            want = msg.get("screen_hash")
            if not isinstance(want, str) or not want:
                # No hash: the phone tapped before its first screen read arrived (live 2026-11-22),
                # or an old app. Refuse, and send the screen and hash so the next tap can go through.
                pl.log_event("claude_say", ok=False, pane=pane, text=value, why="tap without screen hash")
                fresh = ExtScreenChanged(_ext_session(pane)) if pane < 0 else ScreenChanged(_get_text(pane, TAIL_MAX_LINES))
                return {"type": reply_type, "ok": False, "pane_id": pane, "lines": fresh.lines,
                        "screen_hash": fresh.hash,
                        "text": "the screen was not loaded yet: look at it, then tap"}
        return {"type": reply_type, "ok": True, "pane_id": pane, "text": say(pane, value, want)}
    except ScreenChanged as e:
        pl.log_event("claude_say", ok=False, pane=pane, text=value, why="screen changed since the tap")
        return {"type": reply_type, "ok": False, "text": str(e)[:300], "pane_id": pane,
                "lines": e.lines, "screen_hash": e.hash}
    except SessionError as e:
        return {"type": reply_type, "ok": False, "text": str(e)[:300]}
    except Exception as e:  # the drain must never die on a pane
        return {"type": reply_type, "ok": False, "text": f"error: {type(e).__name__}"}
