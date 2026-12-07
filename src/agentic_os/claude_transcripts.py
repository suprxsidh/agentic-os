"""Claude Code transcripts as a read-only session source (phone block 4, step 3).

Claude Code writes every session to ~/.claude/projects/<mangled-cwd>/<session-id>.jsonl.
Reading those works for any terminal (WezTerm, Antigravity). Nothing here types anywhere.
Files are read from the end in bounded chunks, never whole.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .claude_sessions import LOG_LINE_CHARS, _SECRET, is_work_cwd

PROJECTS_DIR = Path.home() / ".claude" / "projects"
EVENTS_PATH = Path.home() / ".config" / "agentic-os" / "claude_events.jsonl"

RECENT_S = 24 * 3600
WORKING_S = 15
TEXT_CHARS = 200
TAIL_MAX_LINES = 60
_CHUNKS = (256 * 1024, 1024 * 1024, 4 * 1024 * 1024)   # read sizes tried in turn; 4 MB is the cap
_HEAD_BYTES = 64 * 1024
_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_SKIP_USER = ("<local-command", "<command-name>", "<command-message>", "<system-reminder>")


# ---------- low-level reading ----------

def _tail_entries(path: Path, chunk: int) -> list[dict]:
    """Parsed JSON entries from the last `chunk` bytes. A cut first line is dropped."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - chunk)
            f.seek(start)
            data = f.read(chunk)
    except OSError:
        return []
    lines = data.split(b"\n")
    if start > 0:
        lines = lines[1:]
    return _parse(lines)


def _head_entries(path: Path) -> list[dict]:
    try:
        with open(path, "rb") as f:
            data = f.read(_HEAD_BYTES)
    except OSError:
        return []
    lines = data.split(b"\n")[:-1]   # the last line may be cut
    return _parse(lines)


def _parse(lines: list[bytes]) -> list[dict]:
    out = []
    for ln in lines:
        ln = ln.strip()
        if not ln.startswith(b"{"):
            continue
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def _clean(text: str, limit: int = TEXT_CHARS) -> str:
    """Hide secrets, collapse whitespace, cut. Secrets go first so a cut never leaves half of one."""
    text = _SECRET.sub("[redacted]", text)
    return " ".join(text.split())[:limit]


def _blocks(entry: dict) -> list[dict]:
    msg = entry.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [b for b in content if isinstance(b, dict)]
    return []


def _text_of(entry: dict) -> str:
    return " ".join(str(b.get("text", "")) for b in _blocks(entry) if b.get("type") == "text").strip()


def _is_user_text(e: dict) -> bool:
    if e.get("type") != "user" or e.get("isMeta"):
        return False
    t = _text_of(e)
    return bool(t) and not t.lstrip().startswith(_SKIP_USER)


def _is_conv(e: dict) -> bool:
    return e.get("type") in ("user", "assistant") and not e.get("isMeta")


# ---------- listing ----------

def _files() -> list[Path]:
    """Top-level transcripts only: the subagents/ folders sit one level deeper."""
    try:
        return list(PROJECTS_DIR.glob("*/*.jsonl"))
    except OSError:
        return []


def _find(session_id: str) -> Path | None:
    if not _ID.match(session_id or ""):
        return None
    for p in PROJECTS_DIR.glob(f"*/{session_id}.jsonl"):
        return p
    return None


def _last_event(session_id: str) -> dict | None:
    """Newest hook event for this session (reads the end of the events file only)."""
    for e in reversed(_tail_entries(EVENTS_PATH, 256 * 1024)):
        if e.get("session_id") == session_id:
            return e
    return None


def pane_sessions() -> dict[str, str]:
    """pane_id (text) -> session_id from the newest hook event of each pane."""
    out: dict[str, str] = {}
    for e in _tail_entries(EVENTS_PATH, 256 * 1024):
        pane, sid = e.get("pane_id"), e.get("session_id")
        if pane not in (None, "") and isinstance(sid, str) and sid:
            out[str(pane)] = sid       # file order is time order, so the last one wins
    return out


def _summarise(path: Path, now: float) -> dict | None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if now - mtime > RECENT_S or path.name.startswith("agent-"):
        return None
    sid = path.stem
    cwd = title = custom = last_user = last_asst = ""
    last_conv: dict | None = None
    for chunk in _CHUNKS:
        entries = _tail_entries(path, chunk)
        if any(e.get("isSidechain") is True for e in entries):
            return None
        if last_conv is None:
            conv = [e for e in entries if _is_conv(e)]
            last_conv = conv[-1] if conv else None
        for e in reversed(entries):
            if not cwd and isinstance(e.get("cwd"), str):
                cwd = e["cwd"]
            if not title and e.get("type") == "ai-title" and isinstance(e.get("aiTitle"), str):
                title = e["aiTitle"]
            if not custom and e.get("type") == "custom-title" and isinstance(e.get("customTitle"), str):
                custom = e["customTitle"]
            if not last_user and _is_user_text(e):
                last_user = _text_of(e)
            if not last_asst and e.get("type") == "assistant" and _text_of(e):
                last_asst = _text_of(e)
        if cwd and last_user and last_asst:
            break
        if path.stat().st_size <= chunk:
            break
    if not cwd or not title:
        for e in _head_entries(path):
            if not cwd and isinstance(e.get("cwd"), str):
                cwd = e["cwd"]
            if not title and e.get("type") == "ai-title" and isinstance(e.get("aiTitle"), str):
                title = e["aiTitle"]
            if not custom and e.get("type") == "custom-title" and isinstance(e.get("customTitle"), str):
                custom = e["customTitle"]
    return {
        "session_id": sid, "cwd": cwd, "folder": cwd, "title": _clean(custom or title, 80),
        "state": _state(sid, mtime, last_conv, now),
        "last_user": _clean(last_user), "last_assistant": _clean(last_asst),
        "mtime": int(mtime), "is_work": is_work_cwd(cwd),
    }


def _state(sid: str, mtime: float, last_conv: dict | None, now: float) -> str:
    ev = _last_event(sid)
    if ev and ev.get("event") == "Notification" and isinstance(ev.get("ts"), (int, float)) \
            and ev["ts"] > mtime and "waiting for your input" not in str(ev.get("text", "")).lower():
        return "waiting"
    if now - mtime <= WORKING_S:
        return "working"
    if last_conv and last_conv.get("type") == "assistant" and \
            any(b.get("type") == "tool_use" for b in _blocks(last_conv)):
        return "waiting"
    return "idle"


def list_recent(now: float | None = None) -> list[dict]:
    """Sessions whose transcript changed in the last 24 h, newest first."""
    now = time.time() if now is None else now
    rows = [r for p in _files() if (r := _summarise(p, now))]
    rows.sort(key=lambda r: r["mtime"], reverse=True)
    return rows


# ---------- tail ----------

def _lines_of(e: dict) -> list[str]:
    out = []
    for b in _blocks(e):
        t = b.get("type")
        if t == "text" and e.get("type") in ("user", "assistant"):
            if e["type"] == "user" and not _is_user_text({**e, "message": {"content": [b]}}):
                continue
            txt = _clean(str(b.get("text", "")), LOG_LINE_CHARS - 8)
            if txt:
                out.append(("you: " if e["type"] == "user" else "claude: ") + txt)
        elif t == "tool_use" and e.get("type") == "assistant":
            out.append(f"[tool {_clean(str(b.get('name', '?')), 40)}]"[:LOG_LINE_CHARS])
    return out


def _text_lines(e: dict, width: int) -> list[str]:
    """Like _lines_of, but a message keeps its own line breaks (lists stay lists)."""
    out = []
    for b in _blocks(e):
        t = b.get("type")
        if t == "text" and e.get("type") in ("user", "assistant"):
            if e["type"] == "user" and not _is_user_text({**e, "message": {"content": [b]}}):
                continue
            who = "you: " if e["type"] == "user" else "claude: "
            first = True
            for ln in _SECRET.sub("[redacted]", str(b.get("text", ""))).splitlines():
                ln = ln.rstrip()
                if not ln.strip():
                    continue
                out.append(((who if first else "  ") + ln)[:width])
                first = False
        elif t == "tool_use" and e.get("type") == "assistant":
            out.append(f"[tool {_clean(str(b.get('name', '?')), 40)}]"[:width])
    return out


def tail_text(session_id: str, n: int = TAIL_MAX_LINES, width: int = 400) -> list[str]:
    """Last n lines of a transcript, message line breaks kept. The clean source for the phone view:
    a TUI redraws in place, so its screen can mix old and new text. Raises LookupError."""
    n = max(1, min(int(n), TAIL_MAX_LINES))
    path = _find(session_id)
    if path is None:
        raise LookupError("session not found")
    lines: list[str] = []
    for chunk in _CHUNKS:
        lines = []
        for e in _tail_entries(path, chunk):
            if e.get("isSidechain") is True:
                raise LookupError("session not found")
            if _is_conv(e):
                lines.extend(_text_lines(e, width))
        if len(lines) >= n or path.stat().st_size <= chunk:
            break
    return lines[-n:]


def _cut_item(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[:cap] + "\n\u2026(cut)"


def _items_of(e: dict, cap: int) -> list[dict]:
    out = []
    for b in _blocks(e):
        t = b.get("type")
        if t == "text" and e.get("type") in ("user", "assistant"):
            if e["type"] == "user" and not _is_user_text({**e, "message": {"content": [b]}}):
                continue
            txt = _SECRET.sub("[redacted]", str(b.get("text", ""))).strip()
            if txt:
                out.append({"role": e["type"], "text": _cut_item(txt, cap)})
        elif t == "tool_use" and e.get("type") == "assistant":
            out.append({"role": "tool", "text": _clean(str(b.get("name", "?")), 40)})
    return out


def tail_items(session_id: str, n: int = 40, cap: int = 4000) -> list[dict]:
    """Last n conversation items of a transcript: {"role": user|assistant|tool, "text": str}. Message
    line breaks kept, secrets redacted before the cut. Raises LookupError."""
    n = max(1, int(n))
    path = _find(session_id)
    if path is None:
        raise LookupError("session not found")
    items: list[dict] = []
    for chunk in _CHUNKS:
        items = []
        for e in _tail_entries(path, chunk):
            if e.get("isSidechain") is True:
                raise LookupError("session not found")
            if _is_conv(e):
                items.extend(_items_of(e, cap))
        if len(items) >= n or path.stat().st_size <= chunk:
            break
    return items[-n:]


def tail(session_id: str, n: int = TAIL_MAX_LINES) -> list[str]:
    """Last n readable conversation lines of one transcript. Raises LookupError when none matches."""
    n = max(1, min(int(n), TAIL_MAX_LINES))
    path = _find(session_id)
    if path is None:
        raise LookupError("session not found")
    lines: list[str] = []
    for chunk in _CHUNKS:
        lines = []
        for e in _tail_entries(path, chunk):
            if e.get("isSidechain") is True:
                raise LookupError("session not found")
            if _is_conv(e):
                lines.extend(_lines_of(e))
        if len(lines) >= n or path.stat().st_size <= chunk:
            break
    return [ln[:LOG_LINE_CHARS] for ln in lines[-n:]]
