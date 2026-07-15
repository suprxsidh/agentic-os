# src/agentic_os/distill.py
"""End-of-conversation distillation into Kai's episodic journal.

Best-effort by design: any failure (no provider, network, quota, disk, git)
is swallowed. Never called when no real exchange happened, so capture/board
stay zero-LLM. Journal entries are what lets Kai cite him back ("you said on
Tuesday…"): read by brief._journal_slice and context_pack's recent-journal
section. Every outcome (written/no_exchange/empty/skipped/no_bullets/error)
is recorded to state_dir/distill_status.json so a silent no-write is
diagnosable instead of indistinguishable from "never ran". `skipped` is an
intentional no-op (model judged the exchange too trivial to log); a
residual `no_bullets` means the model ignored the bullet/sentinel contract
entirely and is worth investigating."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .gitops import maybe_commit
from .providers import ChatMessage

_SKIP_SENTINEL = "SKIP: nothing substantive"

_SYSTEM = (
    "You summarize chat transcripts. Distill the transcript between "
    "Suprasidh and Kai into 1-4 short journal bullet lines: what he said, "
    "decided, or committed to; tasks/events touched; open threads. Past "
    "tense, refer to him as 'he'. Output only the bullet lines, each "
    "starting with '- '. If the exchange is trivial (e.g. a greeting or a "
    f"bare acknowledgement) and there is nothing substantive to log, output "
    f"exactly this line and nothing else: {_SKIP_SENTINEL}"
)

# The cheap tier (haiku) sometimes ignores _SYSTEM on thin exchanges and
# asks for "the real transcript" instead of following the bullet/sentinel
# contract — reproduced live 2026-07-15. A corrective follow-up turn fixes
# it reliably (confirmed live, 3/3 runs); bounded to one retry so a still-
# noncompliant model doesn't get hammered.
_RETRY_NUDGE = (
    "That transcript IS the complete, entire exchange — there is nothing "
    "else to provide. Reply with ONLY bullet lines starting with '- ', or "
    f"the exact text '{_SKIP_SENTINEL}'. No questions, no requests for more "
    "context."
)


def _is_compliant(raw: str) -> bool:
    return raw == _SKIP_SENTINEL or any(
        line.strip().startswith("- ") for line in raw.splitlines()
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
        transcript_msg = _as_transcript(history)
        raw = chain.complete("cheap", _SYSTEM, [transcript_msg]).strip()
        if not raw:
            _record_outcome(state_dir, today, "empty")
            return
        if not _is_compliant(raw):
            retry_messages = [
                transcript_msg,
                ChatMessage(role="assistant", content=raw),
                ChatMessage(role="user", content=_RETRY_NUDGE),
            ]
            raw = chain.complete("cheap", _SYSTEM, retry_messages).strip()
            if not raw:
                _record_outcome(state_dir, today, "empty")
                return
        if raw == _SKIP_SENTINEL:
            _record_outcome(state_dir, today, "skipped")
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
