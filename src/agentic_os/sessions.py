# src/agentic_os/sessions.py
"""Kai's raw-tier memory: one plain-markdown file per calendar day at
``~/brain/kai/sessions/YYYY-MM-DD.md``, appended to as each panel exchange
happens. This is separate from (and does not replace) the existing
journal/distill summary tier — it exists so the panel can resume today's
conversation on reopen instead of amnesia-ing on every hide/show.

Local-only, human-readable, never git-committed (see the repo's
``~/brain/.gitignore`` entry for ``kai/sessions/``) and auto-purged after 7
days by the heartbeat tick (see heartbeat.py). Loading a session file is a
plain local file read — zero LLM calls, so it never breaks the
"greeting is not an LLM call" rule.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

from .providers import ChatMessage

SESSIONS_DIRNAME = "sessions"
DEFAULT_MAX_EXCHANGES = 20
DEFAULT_KEEP_DAYS = 7

_EXCHANGE_RE = re.compile(
    r"^--- (\S+)( \[late\])?( \[late-seen\])?\nUSER: (.*?)\nASSISTANT: (.*?)(?=\n--- |\Z)",
    re.DOTALL | re.MULTILINE,
)


def _sessions_dir(brain_root: Path) -> Path:
    return brain_root / "kai" / SESSIONS_DIRNAME


def _session_path(brain_root: Path, day: date) -> Path:
    return _sessions_dir(brain_root) / f"{day.isoformat()}.md"


def append_exchange(
    brain_root: Path,
    day: date,
    question: str,
    answer: str,
    *,
    when: datetime | None = None,
    late: bool = False,
) -> None:
    """Append one exchange to today's session file, creating it (and its
    parent dir) if needed. ``late=True`` marks an exchange that finished
    after the panel closed / a newer message superseded it — surfaced once
    on the next panel open via ``consume_late_reply``."""
    path = _session_path(brain_root, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    ts = (when or datetime.now()).isoformat(timespec="seconds")
    tag = " [late]" if late else ""
    block = f"--- {ts}{tag}\nUSER: {question}\nASSISTANT: {answer}\n\n"
    with path.open("a") as f:
        f.write(block)


def read_exchanges(brain_root: Path, day: date) -> list[dict]:
    """Parse today's session file into a list of
    {"ts", "late", "question", "answer"} dicts, oldest first. Missing file
    or unreadable file -> []; never raises."""
    path = _session_path(brain_root, day)
    if not path.exists():
        return []
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return []
    out = []
    for m in _EXCHANGE_RE.finditer(text):
        ts, late_tag, _late_seen_tag, question, answer = m.groups()
        out.append(
            {
                "ts": ts,
                "late": bool(late_tag),
                "question": question.strip(),
                "answer": answer.strip(),
            }
        )
    return out


def has_content(brain_root: Path, day: date) -> bool:
    return bool(read_exchanges(brain_root, day))


def load_today_tail(
    brain_root: Path, day: date, max_exchanges: int = DEFAULT_MAX_EXCHANGES
) -> list[ChatMessage]:
    """Bounded resume load: the last ``max_exchanges`` exchanges from today's
    session file, as alternating user/assistant ChatMessages ready to seed
    chat_history. [] if there's nothing to resume."""
    exchanges = read_exchanges(brain_root, day)[-max_exchanges:]
    history: list[ChatMessage] = []
    for ex in exchanges:
        history.append(ChatMessage(role="user", content=ex["question"]))
        history.append(ChatMessage(role="assistant", content=ex["answer"]))
    return history


def consume_late_reply(brain_root: Path, day: date) -> str | None:
    """Return the most recent [late] exchange's answer (a reply that
    finished after the panel closed or was superseded), and mark it consumed
    in the file so it doesn't resurface on the next open too. None if there
    is no unconsumed late reply."""
    path = _session_path(brain_root, day)
    if not path.exists():
        return None
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    if " [late]" not in text:
        return None
    reply = None
    for ex in reversed(read_exchanges(brain_root, day)):
        if ex["late"]:
            reply = ex["answer"]
            break
    try:
        path.write_text(text.replace(" [late]", " [late-seen]"))
    except OSError:
        pass
    return reply


def purge_old_sessions(
    brain_root: Path, today: date, keep_days: int = DEFAULT_KEEP_DAYS
) -> int:
    """Delete session files older than ``keep_days``. Best-effort: any
    per-file or directory-level error is swallowed, never raised — this is
    housekeeping, not something that should ever break the heartbeat tick.
    Returns the number of files actually deleted."""
    sessions_dir = _sessions_dir(brain_root)
    deleted = 0
    try:
        if not sessions_dir.exists():
            return 0
        for f in sessions_dir.glob("*.md"):
            try:
                day = date.fromisoformat(f.stem)
            except ValueError:
                continue
            if (today - day).days > keep_days:
                try:
                    f.unlink()
                    deleted += 1
                except OSError:
                    pass
    except OSError:
        pass
    return deleted
