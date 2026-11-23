"""Evening brief: the one scheduled LLM call of Kai's day (cheap tier,
~$0.01). Persona + roster picks + findings + journal slice in; 5-10
opinionated '- ' lines ending in a recommendation out. Cheap-tier output is
untrusted — bullet-filter before persisting (distill.py pattern). Best-effort
throughout: every outcome leaves a breadcrumb in brief_status.json."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .digest import send_notification
from .gitops import maybe_commit
from .loops import mark_surfaced, pick_for_brief, read_loops
from .persona import DEFAULT_PERSONA, load_persona
from .providers import ChatMessage

_SYSTEM_TAIL = (
    "\n\nWrite Suprasidh's evening brief from the material below: 5-10 short "
    "opinionated bullet lines, each starting with '- ', grounded ONLY in the "
    "findings/loops/journal given (never invent projects). Argue when the "
    "journal contradicts him. End with one line starting '- Recommendation:'. "
    "Output only the bullet lines."
)
_JOURNAL_DAYS = 2
_NOTIFY_LIMIT = 120


def _journal_slice(brain_root: Path) -> str:
    journal = brain_root / "kai" / "journal"
    if not journal.exists():
        return ""
    files = sorted(journal.glob("*.md"))[-_JOURNAL_DAYS:]
    return "\n".join(f.read_text().strip() for f in files)


def _record(state_dir: Path, today: date, outcome: str) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / "brief_status.json").write_text(
            json.dumps({"date": today.isoformat(), "outcome": outcome})
        )
    except Exception:
        pass


def run_brief(chain, brain_root: Path, state_dir: Path, findings, today: date) -> str | None:
    try:
        scores = {f.key: f.score for f in findings}
        picked = pick_for_brief(read_loops(brain_root), scores)
        parts = []
        if findings:
            parts.append("Today's findings:\n" + "\n".join(f"- {f.text}" for f in findings))
        if picked:
            parts.append("Open loops on the roster:\n" + "\n".join(f"- {l.text}" for l in picked))
        journal = _journal_slice(brain_root)
        if journal:
            parts.append("Recent journal:\n" + journal)
        if not parts:
            _record(state_dir, today, "nothing_to_say")
            return None

        system = (load_persona(brain_root) or DEFAULT_PERSONA) + _SYSTEM_TAIL
        raw = chain.complete(
            "cheap", system, [ChatMessage(role="user", content="\n\n".join(parts))]
        ).strip()
        if not raw:
            _record(state_dir, today, "empty")
            return None
        bullets = [line for line in raw.splitlines() if line.strip().startswith("- ")]
        if not bullets:
            _record(state_dir, today, "no_bullets")
            return None
        text = "\n".join(bullets)

        (state_dir / "latest_brief.json").write_text(
            json.dumps({"date": today.isoformat(), "text": text})
        )
        if picked:
            mark_surfaced(brain_root, [l.key for l in picked], today)
            if (brain_root / "kai" / "loops.md").is_file():
                # only the file mark_surfaced wrote: the logs and pending files in kai/ stay out of git
                maybe_commit(
                    brain_root, state_dir / "last_commit", "agentd: kai brief", paths=("kai/loops.md",)
                )
        send_notification("Kai", bullets[0][2:][:_NOTIFY_LIMIT])
        _record(state_dir, today, "written")
        return text
    except Exception as exc:  # ambient path: never crash agentd over a brief
        _record(state_dir, today, f"error: {exc}")
        return None
