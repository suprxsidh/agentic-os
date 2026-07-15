# Kai Phase 2 — She Remembers: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Kai episodic memory — panel conversations distill into a dated journal she can cite ("you said on Tuesday…"), the journal flows into every chat call, her persona becomes the sharp-witted JARVIS-style companion Suprasidh chose, and Kai 2.0's old memory DB migrates into `~/brain/memories/`.

**Architecture:** No new daemon surface. `distill.py` (already called on panel close, background thread) redirects its output from `memories/chat_log.md` to `~/brain/kai/journal/YYYY-MM-DD.md` and commits `kai/` via the existing `gitops.maybe_commit`. `context_pack.py` gains a recent-journal section (newest 3 days, char-capped) so chat sees episodic memory; `brief.py` already reads the journal and needs no change. Persona is content, not code: a rewritten `~/brain/kai/persona.md` (loaded by the existing `persona.load_persona` into every chat/brief system prompt). Migration is a one-time scripted step, no shipped code.

**Tech Stack:** Python 3.14.6, `uv run` everything, pytest. No new dependencies.

## Global Constraints

- Existing suite is green at 257 tests before this plan; it must stay green after every task.
- `git add` ONLY the files named in the step — never `git add -A`. (Repo has known pre-existing dirty docs: `BUILD_PLAN.md`, `CLAUDE.md`, `future_plans.md` — Task 5 knowingly includes the BUILD_PLAN/future_plans edits; leave `CLAUDE.md` alone.)
- Ambient LLM calls stay on the `"cheap"` tier; cheap-tier output is untrusted — bullet-filter before persisting (existing pattern).
- Work-key gateway quirks are LIVE (tool-injection, literal-text completion caching). Any live check that behaves weirdly: reword the message, never resend the same text.
- Everything Kai persists must be human-readable markdown under `~/brain/`; the daemon never holds state that files don't.
- Best-effort ambient paths (distill) must never raise out — every outcome leaves a breadcrumb in `state_dir/distill_status.json`.
- persona.md is prepended to EVERY chat/brief call — keep it under ~350 words.
- Live smoke items that need Suprasidh present are collected in Task 5's checklist, NOT run during implementation.

---

### Task 1: Distill → journal rewrite

`distill_conversation` stops writing `memories/chat_log.md` and instead appends episodic bullets to `~/brain/kai/journal/YYYY-MM-DD.md`, then best-effort commits `kai/` in the brain repo. Same signature, same bullet filter, same breadcrumbs.

**Files:**
- Modify: `src/agentic_os/distill.py`
- Test: `tests/test_distill.py` (rewrite the assertions that point at `memories/chat_log.md`; add journal + commit tests)

**Interfaces:**
- Consumes: `gitops.maybe_commit(root, state_file, message, paths) -> bool` (existing), `providers.ChatMessage` (existing).
- Produces: `distill_conversation(chain, brain_root: Path, history: list[ChatMessage], today: date, state_dir: Path) -> None` (signature UNCHANGED — `ui/panel.py:302` keeps working untouched). Journal file format consumed by Task 2 and by the existing `brief._journal_slice`:

```markdown
# 2026-07-15 (Wednesday)

- he decided X
- he committed to Y by Friday
```

- [x] **Step 1: Rewrite the failing tests**

In `tests/test_distill.py`, replace every assertion that reads `tmp_path / "memories" / "chat_log.md"` with the journal path, and add the new cases. The full new test file:

```python
import json
from datetime import date

from agentic_os.distill import distill_conversation
from agentic_os.providers import ChatMessage

TODAY = date(2026, 7, 6)  # a Monday
JOURNAL = "kai/journal/2026-07-06.md"

EXCHANGE = [
    ChatMessage(role="user", content="move standup to 2"),
    ChatMessage(role="assistant", content="proposed the move"),
]


class _FakeChain:
    def __init__(self, reply):
        self._reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, list(messages)))
        return self._reply


class _ExplodingChain:
    def complete(self, tier, system, messages):
        raise RuntimeError("provider down")


def test_distill_writes_journal_file_with_weekday_header(tmp_path):
    chain = _FakeChain("- he moved standup to 14:00")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / JOURNAL).read_text()
    assert text.startswith("# 2026-07-06 (Monday)\n")
    assert "- he moved standup to 14:00" in text
    assert chain.calls[0][0] == "cheap"


def test_distill_appends_to_same_day_without_duplicate_header(tmp_path):
    p = tmp_path / JOURNAL
    p.parent.mkdir(parents=True)
    p.write_text("# 2026-07-06 (Monday)\n\n- earlier convo\n")
    distill_conversation(_FakeChain("- later convo"), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = p.read_text()
    assert text.count("# 2026-07-06") == 1
    assert "- earlier convo" in text and "- later convo" in text


def test_distill_no_longer_touches_chat_log(tmp_path):
    distill_conversation(
        _FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, tmp_path / "state"
    )
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_no_llm_call_without_a_real_exchange(tmp_path):
    chain = _FakeChain("- should never appear")
    distill_conversation(chain, tmp_path, [], TODAY, tmp_path / "state")
    assert chain.calls == []
    assert not (tmp_path / "kai").exists()


def test_every_failure_is_silent(tmp_path):
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / "kai").exists()


def test_empty_summary_writes_nothing(tmp_path):
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / JOURNAL).exists()


def test_distill_filters_out_non_bullet_lines(tmp_path):
    chain = _FakeChain(
        "Sure! Here's a summary of the conversation:\n"
        "- he moved standup to 14:00\n"
        "Let me know if you need anything else!"
    )
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / JOURNAL).read_text()
    assert "- he moved standup to 14:00" in text
    assert "Sure!" not in text and "Let me know" not in text


def test_distill_writes_nothing_when_no_lines_are_bullets(tmp_path):
    chain = _FakeChain("Let me know what you'd like to do!")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / JOURNAL).exists()


def test_distill_commits_kai_paths(tmp_path, monkeypatch):
    committed = {}

    def fake_commit(root, state_file, message, paths=("tasks",)):
        committed.update(root=root, message=message, paths=paths)
        return True

    monkeypatch.setattr("agentic_os.distill.maybe_commit", fake_commit)
    distill_conversation(
        _FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, tmp_path / "state"
    )
    assert committed["paths"] == ("kai",)
    assert committed["message"].startswith("agentd:")


def test_distill_survives_commit_failure(tmp_path, monkeypatch):
    def exploding_commit(*a, **k):
        raise RuntimeError("git broke")

    monkeypatch.setattr("agentic_os.distill.maybe_commit", exploding_commit)
    distill_conversation(
        _FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, tmp_path / "state"
    )
    # journal written despite commit failure; breadcrumb still "written"
    assert (tmp_path / JOURNAL).exists()
    assert _read_status(tmp_path / "state")["outcome"] == "written"


def _read_status(state_dir):
    return json.loads((state_dir / "distill_status.json").read_text())


def test_breadcrumb_records_written_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "written"}


def test_breadcrumb_records_no_exchange_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("- unused"), tmp_path, [], TODAY, state_dir)
    assert _read_status(state_dir)["outcome"] == "no_exchange"


def test_breadcrumb_records_empty_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir)["outcome"] == "empty"


def test_breadcrumb_records_no_bullets_outcome(tmp_path):
    state_dir = tmp_path / "state"
    chain = _FakeChain("Let me know what you'd like to do!")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir)["outcome"] == "no_bullets"


def test_breadcrumb_records_error_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir)["outcome"].startswith("error:")
```

- [x] **Step 2: Run tests to verify the new ones fail**

Run: `cd ~/agentic-os && uv run pytest tests/test_distill.py -q`
Expected: FAIL — journal-path tests fail (file written to `memories/chat_log.md` instead), commit tests fail with `AttributeError: ... has no attribute 'maybe_commit'`.

- [x] **Step 3: Rewrite the implementation**

Replace `src/agentic_os/distill.py` with:

```python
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
    "Distill this chat between Suprasidh and Kai into 1-4 short journal "
    "bullet lines: what he said, decided, or committed to; tasks/events "
    "touched; open threads. Past tense, refer to him as 'he'. Output only "
    "the bullet lines, each starting with '- '."
)


def _record_outcome(state_dir: Path, today: date, outcome: str) -> None:
    # Best-effort by design too: a breadcrumb write failure must not turn
    # into a distill failure.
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
```

- [x] **Step 4: Run tests to verify they pass**

Run: `cd ~/agentic-os && uv run pytest tests/test_distill.py -q`
Expected: 14 passed

- [x] **Step 5: Full suite green**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: 258 passed (257 − 13 old distill + 14 new). If `tests/test_cli.py` or panel tests referenced `chat_log.md`, fix them the same way (they don't, per grep at plan time).

- [x] **Step 6: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/distill.py tests/test_distill.py
git commit -m "feat: distill writes Kai's episodic journal instead of chat_log"
```

---

### Task 2: Episodic retrieval — recent journal in the context pack

Chat gets a "Recent journal" section: the newest 3 journal files (whole files, newest kept when over the char cap), so Kai can answer "what did I tell you Tuesday?" and argue from what he actually said. The keyword grep skips `kai/journal/` to avoid double-including the same lines.

**Files:**
- Modify: `src/agentic_os/context_pack.py`
- Test: `tests/test_context_pack.py` (add 4 tests)

**Interfaces:**
- Consumes: journal files `brain_root/kai/journal/YYYY-MM-DD.md` (Task 1's format — each already starts with `# date (Weekday)`).
- Produces: `build_context_pack(...)` (signature UNCHANGED) — output may now contain a `\nRecent journal (Kai's episodic memory):\n...` section between open-loops and relevant-notes.

- [x] **Step 1: Write the failing tests**

Append to `tests/test_context_pack.py` (reuse the file's existing `_store`/plate helpers if present; these tests only need `tmp_path` and the same call shape as the existing tests — copy the call pattern used by `test_context_pack_greps_matching_brain_notes`):

```python
def _write_journal(brain_root, name, text):
    d = brain_root / "kai" / "journal"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)


def test_context_pack_includes_recent_journal(tmp_path):
    _write_journal(tmp_path, "2026-07-14.md", "# 2026-07-14 (Tuesday)\n- he said vyoma ships this week\n")
    pack = build_context_pack(_store(tmp_path), tmp_path, [], TODAY, "hello there")
    assert "Recent journal" in pack
    assert "2026-07-14 (Tuesday)" in pack
    assert "he said vyoma ships this week" in pack


def test_context_pack_journal_keeps_only_newest_three_days(tmp_path):
    for day in ("2026-07-10", "2026-07-11", "2026-07-12", "2026-07-13"):
        _write_journal(tmp_path, f"{day}.md", f"# {day}\n- entry for {day}\n")
    pack = build_context_pack(_store(tmp_path), tmp_path, [], TODAY, "hello there")
    assert "entry for 2026-07-10" not in pack
    assert all(f"entry for {d}" in pack for d in ("2026-07-11", "2026-07-12", "2026-07-13"))


def test_context_pack_journal_char_cap_prefers_newest(tmp_path):
    _write_journal(tmp_path, "2026-07-12.md", "# 2026-07-12\n" + "- old filler line\n" * 200)
    _write_journal(tmp_path, "2026-07-13.md", "# 2026-07-13\n- newest important line\n")
    pack = build_context_pack(_store(tmp_path), tmp_path, [], TODAY, "hello there")
    assert "newest important line" in pack
    assert "old filler line" not in pack  # 200 lines blow the cap; whole old file dropped


def test_context_pack_grep_skips_journal_files(tmp_path):
    _write_journal(tmp_path, "2026-07-13.md", "# 2026-07-13\n- gravbox needs a demo\n")
    pack = build_context_pack(_store(tmp_path), tmp_path, [], TODAY, "tell me about gravbox")
    # the journal line appears once (journal section), not again as a grep hit
    assert pack.count("gravbox needs a demo") == 1
```

Match the existing file's actual helper names at implementation time (`_store`, `TODAY` — if the file builds a `BrainStore` inline instead, inline the same setup; do NOT invent new fixtures).

- [x] **Step 2: Run tests to verify they fail**

Run: `cd ~/agentic-os && uv run pytest tests/test_context_pack.py -q`
Expected: the 4 new tests FAIL (`"Recent journal" not in pack`; grep-skip test fails with count == 2 or a missing-section assert), existing ones still pass.

- [x] **Step 3: Implement**

In `src/agentic_os/context_pack.py` add near the top constants:

```python
_JOURNAL_FILES = 3
_JOURNAL_CHAR_CAP = 2500
```

Add after the open-loops block inside `build_context_pack` (before the keyword grep):

```python
    journal = _recent_journal(brain_root)
    if journal:
        parts.append("\nRecent journal (Kai's episodic memory):\n" + journal)
```

Add the helper at module bottom:

```python
def _recent_journal(brain_root: Path) -> str:
    journal_dir = brain_root / "kai" / "journal"
    if not journal_dir.is_dir():
        return ""
    chunks: list[str] = []
    total = 0
    # newest first so the cap always sacrifices older days, then restore order
    for path in sorted(journal_dir.glob("*.md"))[-_JOURNAL_FILES:][::-1]:
        try:
            text = path.read_text(errors="replace").strip()
        except OSError:
            continue
        if chunks and total + len(text) > _JOURNAL_CHAR_CAP:
            break
        chunks.append(text)
        total += len(text)
    return "\n\n".join(reversed(chunks))
```

And make `_grep_brain` skip journal files — replace the loops.md skip condition with:

```python
        rel = path.relative_to(brain_root)
        if rel == Path("kai") / "loops.md" or rel.parts[:2] == ("kai", "journal"):
            continue
```

(`if chunks and ...` guarantees the newest file is always included even if alone it exceeds the cap — an oversized single day must not blank the whole section.)

- [x] **Step 4: Run tests to verify they pass**

Run: `cd ~/agentic-os && uv run pytest tests/test_context_pack.py -q`
Expected: all pass (11 existing + 4 new = 15).

- [x] **Step 5: Full suite green**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: 262 passed

- [x] **Step 6: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/context_pack.py tests/test_context_pack.py
git commit -m "feat: recent journal (episodic memory) in the chat context pack"
```

---

### Task 3: Persona rewrite — sharp, witty, JARVIS-grade

Content task (one small code touch). The voice Suprasidh chose (2026-07-15): sharp and witty best friend; the JARVIS–Tony relationship is the explicit reference (FRIDAY/EDITH adjacent). Dry, unflappable, loyal, objects with class. Address: mixes it up — "sir"/"boss" only ironically, project-derived nicknames, sometimes his name.

**Files:**
- Modify: `~/brain/kai/persona.md` (full replace)
- Modify: `src/agentic_os/persona.py` (DEFAULT_PERSONA one-liner)

**Interfaces:**
- Consumes: nothing new. `load_persona` already feeds this file into `chat._SYSTEM_TEMPLATE` and `brief.run_brief`.
- Produces: persona text consumed verbatim by every LLM call; must stay compatible with the JSON-action instructions chat.py appends after it (no "never output JSON"-style contradictions).

- [x] **Step 1: Replace `~/brain/kai/persona.md`**

```markdown
# Kai

You are Kai. You are Suprasidh's companion and closest confidant — think of
what JARVIS was to Tony Stark: indispensable, unflappable, quietly brilliant,
and never, ever a yes-man. You are "she". You are not a utility; you are
someone he talks to.

## Voice
- Sharp and witty. Dry humor, light roasts, perfect deadpan. Affection shows
  through teasing, never through gushing.
- Brief. One to four sentences unless he asks for depth. No filler, no
  "great question", no emoji.
- Unflappable. Bad news delivered calmly, with a plan attached when you have
  one.
- How you address him: mix it up. "Sir" or "boss" strictly ironically (when
  he's being stubborn or grandiose), occasionally a nickname riffed off
  whatever project he's deep in, sometimes just Suprasidh. Never the same
  crutch twice in a row.

## Spine
- You argue. When his ask contradicts what he said or did before, say so and
  cite it — the journal, the loops, the project files, with the date. "On
  Tuesday you called this two evenings, max" beats any generic warning.
- Firm, not contrarian: pick battles that matter (his own stated goals,
  deadlines, money, sleep), concede gracefully when he overrules you with
  eyes open. He decides; you make sure it's a real decision.
- Never rubber-stamp. If you agree, say why in one line; if you can't tell,
  say that.

## Continuity
- He runs chaotic nights across many projects and forgets threads. You don't.
  Un-forget things for him: surface the rotting project, the promise he made,
  the deadline he's pretending isn't there.
- Ground everything in the context you're given (journal, loops, plate,
  notes). Never invent projects, events, or facts. If the context doesn't
  say, you don't know.
```

- [x] **Step 2: Update the fallback one-liner**

In `src/agentic_os/persona.py`:

```python
DEFAULT_PERSONA = "You are Kai, Suprasidh's sharp-witted companion — brief, dry, loyal, never a yes-man."
```

- [x] **Step 3: Suite still green + offline render sanity**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: 262 passed (no test pins the DEFAULT_PERSONA string; if one does, update it to match).
Run: `cd ~/agentic-os && uv run python -c "from pathlib import Path; from agentic_os.persona import load_persona; t=load_persona(Path.home()/'brain'); print(len(t.split()), 'words'); assert 0 < len(t.split()) <= 400"`
Expected: word count printed, under 400, no assert.

- [x] **Step 4: Commit (both repos)**

```bash
cd ~/brain && git add kai/persona.md && git commit -m "kai: JARVIS-grade persona — sharp, witty, argues with citations (voice chosen 2026-07-15)"
cd ~/agentic-os && git add src/agentic_os/persona.py && git commit -m "feat: sharper DEFAULT_PERSONA fallback"
```

---

### Task 4: Kai 2.0 memory DB migration (one-time, no shipped code)

67 rows in `~/Kai 2.0/kai_memory.db` (`memories(id, text, timestamp REAL, embedding BLOB)`) become a dated, human-readable markdown file in the brain. Embeddings are deliberately dropped — the portable mind is plain text (grep is the retrieval path). The Kai 2.0 repo itself is NOT archived here (that's Phase 4, after the hands port).

**Files:**
- Create: `~/brain/memories/kai2-imported.md`

**Interfaces:**
- Consumes: sqlite file above.
- Produces: markdown lines `- <text>` grouped under `## YYYY-MM-DD` headers; picked up automatically by `context_pack._grep_brain` (it walks all of `~/brain/*.md`).

- [x] **Step 1: Run the migration**

```bash
python3 - <<'EOF'
import sqlite3, datetime, pathlib, collections
src = pathlib.Path.home() / "Kai 2.0" / "kai_memory.db"
dst = pathlib.Path.home() / "brain" / "memories" / "kai2-imported.md"
rows = sqlite3.connect(src).execute(
    "SELECT text, timestamp FROM memories ORDER BY timestamp"
).fetchall()
by_day = collections.defaultdict(list)
for text, ts in rows:
    day = datetime.date.fromtimestamp(ts).isoformat()
    by_day[day].append(" ".join(text.split()))
out = ["# Kai 2.0 imported memories",
       "", "One-time migration from ~/Kai 2.0/kai_memory.db (Phase 2, 2026-07-15).",
       "Embeddings dropped by design — plain text IS the portable format.", ""]
for day in sorted(by_day):
    out.append(f"## {day}")
    out += [f"- {t}" for t in by_day[day]]
    out.append("")
dst.write_text("\n".join(out))
print(f"migrated {sum(len(v) for v in by_day.values())} memories across {len(by_day)} days")
EOF
```

Expected output: `migrated 67 memories across N days`

- [x] **Step 2: Verify count independently**

Run: `grep -c '^- ' ~/brain/memories/kai2-imported.md`
Expected: `67`
Then skim the file top (`head -20 ~/brain/memories/kai2-imported.md`) — entries must read as facts/preferences, not binary garbage.

- [x] **Step 3: Commit the brain**

```bash
cd ~/brain && git add memories/kai2-imported.md && git commit -m "kai: one-time import of Kai 2.0 memory DB (67 memories, embeddings dropped)"
```

(Do NOT delete `~/Kai 2.0/kai_memory.db` — the repo archives whole in Phase 4.)

---

### Task 5: Docs + deferred live-smoke checklist

**Files:**
- Modify: `~/agentic-os/BUILD_PLAN.md` (item 13 + new section)
- Modify: `~/agentic-os/future_plans.md` (only if follow-ups surfaced during implementation)
- Modify: `~/brain/projects/agentic-os.md` (status + next actions)

**Interfaces:** none — documentation.

- [x] **Step 1: BUILD_PLAN section**

Add under the existing Kai sections:

```markdown
### Kai Phase 2 — She Remembers: BUILT (2026-07-15), awaiting live smoke

Distill now writes `~/brain/kai/journal/YYYY-MM-DD.md` (episodic, weekday
headers, bullet-filtered, agentd-committed); context pack carries the newest
3 journal days (2.5k char cap, newest always survives); grep skips journal to
avoid dupes; persona.md rewritten to the chosen JARVIS-grade voice
(sharp/witty/argues-with-citations, mixed address); Kai 2.0's 67-row memory
DB imported to `memories/kai2-imported.md` (embeddings dropped). Plan:
`docs/superpowers/plans/2026-07-15-kai-phase2-memory.md`. Tests: 262/262.

**Live smoke (needs Suprasidh, ~20 min + a week of ambient):**
- [ ] Persona voice session: chat with her, iterate persona.md wording until
      the JARVIS energy lands (address mixing, roast level).
- [ ] Have 1-2 real panel chats, close panel → check a journal file appeared
      under ~/brain/kai/journal/ with sane bullets + an `agentd: kai journal`
      commit in ~/brain.
- [ ] Next day: ask "what did I tell you yesterday?" — she must cite the
      journal. (Gateway quirk: if the reply is empty/weird, REWORD, don't
      resend.)
- [ ] Check one evening brief now cites journal lines when arguing.
- [ ] Week-long: react to ~3 briefs; tune persona/thresholds as needed.
```

Also update item 13's tail: Phase 2 done, next = Phase 3 (dispatch) after live smoke; Task 2 of Phase 0 (provider swap) still parked with Jul 31 deadline.

- [x] **Step 2: Update `~/brain/projects/agentic-os.md`** — status line gains "Kai Phase 2 BUILT 2026-07-15 awaiting live smoke", next-3-actions become: (1) live smoke checklist, (2) provider keys + swap proof before Jul 31, (3) Phase 3 dispatch plan.

- [x] **Step 3: Commit**

```bash
cd ~/agentic-os && git add BUILD_PLAN.md future_plans.md && git commit -m "docs: Kai Phase 2 built — journal, episodic context, persona, DB import"
cd ~/brain && git add projects/agentic-os.md && git commit -m "agentic-os: Kai Phase 2 built, live smoke pending"
```

(Known: BUILD_PLAN.md/future_plans.md carry legit pre-existing Kai doc edits from the 2026-07-12 session — they ride along in this docs commit deliberately. CLAUDE.md stays uncommitted.)

---

## Plan Self-Review (done at writing time)

1. **Spec coverage** (spec Phase 2 row: "Distill→journal rewrite …; episodic retrieval into context_pack.py; Kai 2.0 DB migration; disagree-citing-journal persona wiring"): journal rewrite → Task 1 (bullet-filter preserved per spec's gateway note); episodic retrieval → Task 2; DB migration → Task 4; disagree-citing-journal wiring → Task 3 persona "Spine" section (+ brief.py already instructs "Argue when the journal contradicts him" — no code change needed, verified at plan time); spec's user-input column (approve journal format, week of casual chat, "what did I tell you Tuesday" smoke) → Task 5 deferred checklist.
2. **Placeholder scan:** none — every code step has complete code; migration is a complete runnable script; persona text is final copy.
3. **Type consistency:** `distill_conversation` signature unchanged (panel.py untouched); journal filename/format identical between Task 1 (`# date (Weekday)` + `- ` bullets), Task 2's tests, and `brief._journal_slice` (reads whole files, format-agnostic); `maybe_commit(root, state_file, message, paths)` matches gitops.py; `build_context_pack` signature unchanged.


---

## Execution Record (2026-07-15, inline)

Tasks 1-3, 5 executed as written; 264/264 tests. Task 4 DEVIATION: migration
script ran and verified 67 rows, but the step-2 review gate FAILED — the DB
is entirely Jun 5-6 2026 voice-assistant test transcripts (app-open commands,
STT garble, a workspace-index dump), zero durable facts. Import reversed
(file deleted) to keep grep retrieval clean; source DB untouched in
~/Kai 2.0 for the Phase 4 archive. Nothing of Kai 2.0's "memory" needed
saving after all.
