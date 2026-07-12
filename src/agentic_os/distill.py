# src/agentic_os/distill.py
"""End-of-conversation distillation into the brain's chat log.

Best-effort by design: any failure (no provider, network, quota, disk) is
swallowed. Never called when no real exchange happened, so capture/board
stay zero-LLM. The context pack's existing brain grep covers retrieval —
there is no new read path. Every outcome (written/no_exchange/empty/
no_bullets/error) is recorded to state_dir/distill_status.json so a silent
no-write is diagnosable instead of indistinguishable from "never ran"."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .providers import ChatMessage

_SYSTEM = (
    "Summarize this chat between Suprasidh and his assistant into 1-3 short "
    "bullet lines: decisions made, tasks/events touched, open threads. Output "
    "only the bullet lines, each starting with '- '."
)


def _record_outcome(state_dir: Path, today: date, outcome: str) -> None:
    # Best-effort by design too: a breadcrumb write failure must not turn
    # into a distill failure. Silent-no-write was previously indistinguishable
    # from "never ran" — this makes the two diagnosable from the state dir.
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        path = state_dir / "distill_status.json"
        path.write_text(json.dumps({"date": today.isoformat(), "outcome": outcome}))
    except Exception:
        pass


def distill_conversation(
    chain, brain_root: Path, history: list[ChatMessage], today: date, state_dir: Path
) -> None:
    try:
        roles = {m.role for m in history}
        if not {"user", "assistant"} <= roles:
            _record_outcome(state_dir, today, "no_exchange")
            return  # no real exchange — make no LLM call at all
        raw = chain.complete("cheap", _SYSTEM, list(history)).strip()
        if not raw:
            _record_outcome(state_dir, today, "empty")
            return
        # The gateway sometimes ignores _SYSTEM and returns generic assistant
        # chatter instead of bullets — keep only lines matching the contract
        # we asked for, so junk never reaches (and later pollutes) chat_log.md.
        bullets = [line for line in raw.splitlines() if line.strip().startswith("- ")]
        if not bullets:
            _record_outcome(state_dir, today, "no_bullets")
            return
        summary = "\n".join(bullets)
        path = brain_root / "memories" / "chat_log.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text() if path.exists() else "# Chat log\n"
        header = f"## {today.isoformat()}"
        if header not in existing:
            existing = existing.rstrip("\n") + f"\n\n{header}\n"
        path.write_text(existing.rstrip("\n") + "\n" + summary + "\n")
        _record_outcome(state_dir, today, "written")
    except Exception as exc:
        _record_outcome(state_dir, today, f"error: {exc}")
        return  # best-effort: distillation must never surface an error
