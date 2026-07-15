# src/agentic_os/distill.py
"""End-of-conversation distillation into Kai's episodic journal.

Best-effort by design: any failure (no provider, network, quota, disk, git)
is swallowed. Never called when no real exchange happened, so capture/board
stay zero-LLM. Journal entries are what lets Kai cite him back ("you said on
Tuesday…"): read by brief._journal_slice and context_pack's recent-journal
section. Every outcome (written/no_exchange/empty/no_bullets/error) is
recorded to state_dir/distill_status.json so a silent no-write is
diagnosable instead of indistinguishable from "never ran"."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .gitops import maybe_commit
from .providers import ChatMessage

_SYSTEM = (
    "You summarize chat transcripts. Distill the transcript between "
    "Suprasidh and Kai into 1-4 short journal bullet lines: what he said, "
    "decided, or committed to; tasks/events touched; open threads. Past "
    "tense, refer to him as 'he'. Output only the bullet lines, each "
    "starting with '- '."
)


def _as_transcript(history: list[ChatMessage]) -> ChatMessage:
    """Serialize the exchange into one user message. Passing the history as
    real user/assistant turns made models continue the conversation instead
    of distilling it (reproduced live on both the gateway and Gemini)."""
    who = {"user": "Suprasidh", "assistant": "Kai"}
    lines = [f"{who.get(m.role, m.role)}: {m.content}" for m in history]
    return ChatMessage(
        role="user", content="TRANSCRIPT:\n" + "\n".join(lines)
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
        raw = chain.complete("cheap", _SYSTEM, [_as_transcript(history)]).strip()
        if not raw:
            _record_outcome(state_dir, today, "empty")
            return
        # The gateway sometimes ignores _SYSTEM and returns generic assistant
        # chatter instead of bullets — keep only lines matching the contract
        # we asked for, so junk never reaches (and later pollutes) the journal.
        bullets = [line for line in raw.splitlines() if line.strip().startswith("- ")]
        if not bullets:
            _record_outcome(state_dir, today, "no_bullets")
            return
        summary = "\n".join(bullets)
        path = brain_root / "kai" / "journal" / f"{today.isoformat()}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        header = f"# {today.isoformat()} ({today:%A})"
        existing = path.read_text() if path.exists() else f"{header}\n"
        path.write_text(existing.rstrip("\n") + "\n" + summary + "\n")
        try:
            maybe_commit(
                brain_root, state_dir / "last_commit", "agentd: kai journal", paths=("kai",)
            )
        except Exception:
            pass  # journal on disk is the deliverable; the commit is a bonus
        _record_outcome(state_dir, today, "written")
    except Exception as exc:
        _record_outcome(state_dir, today, f"error: {exc}")
        return  # best-effort: distillation must never surface an error
