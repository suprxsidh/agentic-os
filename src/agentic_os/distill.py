# src/agentic_os/distill.py
"""End-of-conversation distillation into the brain's chat log.

Best-effort by design: any failure (no provider, network, quota, disk) is
swallowed. Never called when no real exchange happened, so capture/board
stay zero-LLM. The context pack's existing brain grep covers retrieval —
there is no new read path."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from .providers import ChatMessage

_SYSTEM = (
    "Summarize this chat between Suprasidh and his assistant into 1-3 short "
    "bullet lines: decisions made, tasks/events touched, open threads. Output "
    "only the bullet lines, each starting with '- '."
)


def distill_conversation(
    chain, brain_root: Path, history: list[ChatMessage], today: date
) -> None:
    try:
        roles = {m.role for m in history}
        if not {"user", "assistant"} <= roles:
            return  # no real exchange — make no LLM call at all
        raw = chain.complete("cheap", _SYSTEM, list(history)).strip()
        if not raw:
            return
        # The gateway sometimes ignores _SYSTEM and returns generic assistant
        # chatter instead of bullets — keep only lines matching the contract
        # we asked for, so junk never reaches (and later pollutes) chat_log.md.
        bullets = [line for line in raw.splitlines() if line.strip().startswith("- ")]
        if not bullets:
            return
        summary = "\n".join(bullets)
        path = brain_root / "memories" / "chat_log.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text() if path.exists() else "# Chat log\n"
        header = f"## {today.isoformat()}"
        if header not in existing:
            existing = existing.rstrip("\n") + f"\n\n{header}\n"
        path.write_text(existing.rstrip("\n") + "\n" + summary + "\n")
    except Exception:
        return  # best-effort: distillation must never surface an error
