"""K11 guard: his text is routed by the model, never by regex or word lists.

Any function in a routing module that calls `re.` (or uses a module-level compiled pattern)
fails unless the (file, function) pair is on ALLOWED below, with a one-line reason.
Module-level `re.compile` alone is fine: only use inside a function counts.
"""
from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "agentic_os"

# Modules that route or read his text. Add a module here when it starts to.
ROUTING = ("hands*.py", "meeting.py", "room*.py", "record.py", "capture.py", "chat.py",
           "inbox.py", "parser.py", "apps.py", "routing.py", "directives.py", "actions.py",
           "claude_sessions.py")

ALLOWED: dict[tuple[str, str], str] = {
    # meeting.py
    # hands_create.py (2026-11-26)
    ("hands_create.py", "make_slug"): "safety: reduces a project name to a safe folder name, picks no tool",
    ("hands_create.py", "_sentences"): "trims the idea text to its first sentences for README and kai.md length, picks no tool",
    ("meeting.py", "scrub"): "filters model reply text for banned wording, not his text",
    ("meeting.py", "has_banned"): "filters model reply text, not his text",
    ("meeting.py", "honest"): "filters false claims in a model reply",
    ("meeting.py", "_cap_reply"): "splits a model reply into sentences to cap its length",
    ("meeting.py", "chip_text"): "shortens manager note text for a chip, not his text",
    ("meeting.py", "_parse_many"): "parses the JSON-like model reply",
    ("meeting.py", "_een_named"): "safety: keeps work project names away from models",
    ("meeting.py", "een_route"): "safety: work project block, picks no tool or project",
    ("meeting.py", "date_passed"): "reads dates in a project note, not his message",
    # record.py: file edits on brain notes and name checks
    ("record.py", "_key_re"): "builds the pattern for a field line in a brain note",
    ("record.py", "set_line_field"): "edits a field line in a brain note",
    ("record.py", "_sec_bounds"): "finds a section in a brain note",
    ("record.py", "_touch"): "reads the date line in a brain note",
    ("record.py", "_slug"): "makes a safe file name",
    ("record.py", "_short"): "formats a file path for a receipt",
    ("record.py", "check"): "reads brain note lines for the stale check",
    # room_index.py
    ("room_index.py", "redact"): "safety: strips work project words from notes before a model sees them",
    ("room_index.py", "fallback_summary"): "summarizes a project note, not his text",
    ("room_index.py", "_section_first"): "reads a project note section",
    ("room_index.py", "_inline_field"): "reads a field in a project note",
    ("room_index.py", "_latest_entry"): "reads an ISO date in a project note",
    # room_router.py
    ("room_router.py", "validate"): "checks the model's output: slug shape and inbox id shape",
    # hands
    ("hands_mac.py", "_volume"): "checks the model's volume argument is a number",
    ("hands_media.py", "audio_playing"): "parses a system probe, not his text",
    ("hands_tools.py", "home_url"): "URL check: reads the account number from a site path",
    ("hands_tools.py", "_norm_title"): "normalizes a window title for matching",
    ("hands_whatsapp.py", "_read_contacts"): "cleans contact names read from the app",
    ("hands_whatsapp.py", "_squash"): "normalizes names and digits for matching",
    ("hands_whatsapp.py", "_send_in_front"): "cleans text typed into the app",
    ("apps.py", "_team_id"): "parses codesign command output for the signer id, not his text",
    ("claude_sessions.py", "tail"): "safety: redacts secret-looking lines of terminal output, not his text",
    ("claude_sessions.py", "tail_phone_lines"): "safety: redacts secret-looking lines of terminal output, not his text",
    # other routing-adjacent modules
    ("chat.py", "handle_chat_message"): "parses the actions block in the model reply",
    ("inbox.py", "parse_reply"): "parses the explicit '<id> answer' syntax, not wording",
    ("parser.py", "parse_capture"): "parses explicit capture grammar (!date @client #tag)",
    ("parser.py", "looks_like_capture"): "detects the explicit capture grammar only",
    ("apps.py", "_vtuple"): "parses version numbers from brew output",
    ("apps.py", "brew_latest"): "parses brew output",
    ("apps.py", "add_app"): "URL and repo name shape check",
    # claude_sessions.py: safety filters on terminal text and commands
    ("claude_sessions.py", "_rm_recursive_force"): "safety: danger check on a command",
    ("claude_sessions.py", "_remote_copy"): "safety: danger check on a command",
    ("claude_sessions.py", "is_work_cwd"): "safety: work folder check",
    ("claude_sessions.py", "screen_hash"): "hashes terminal screen text, not his text",
    ("claude_sessions.py", "shows_approval"): "reads the terminal screen, not his text",
    ("claude_sessions.py", "looks_like_claude_prompt"): "reads the terminal screen",
    ("claude_sessions.py", "parse_prompt"): "reads Claude's own menu on the terminal screen, not his text",
    ("claude_sessions.py", "screen_status"): "reads Claude's own status line on the terminal screen, not his text",
    ("claude_sessions.py", "work_filter"): "safety: danger and secret filter",
    ("claude_sessions.py", "_shown"): "safety: secret redaction",
    ("claude_sessions.py", "_last_above_input"): "reads the terminal screen",
    ("claude_sessions.py", "_state_and_last"): "reads the terminal screen",
    ("claude_sessions.py", "strip_escapes"): "safety: strips escape and control codes from terminal text, not his text",
    ("claude_sessions.py", "_tokens"): "splits one terminal line into text and colour codes, not his text",
}


def _files() -> list[Path]:
    seen: dict[str, Path] = {}
    for pat in ROUTING:
        for p in SRC.glob(pat):
            seen[p.name] = p
    return [seen[k] for k in sorted(seen)]


def _re_uses(path: Path) -> set[str]:
    """Outermost function names that call `re.*` or use a module-level compiled pattern."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    pats: set[str] = set()
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(
                isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                and isinstance(c.func.value, ast.Name) and c.func.value.id == "re"
                for c in ast.walk(n.value)):
            pats.update(t.id for t in n.targets if isinstance(t, ast.Name))
    hits: set[str] = set()

    def visit(node: ast.AST, fn: str | None) -> None:
        for c in ast.iter_child_nodes(node):
            nf = fn
            if fn is None and isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)):
                nf = c.name
            if fn is not None:
                if isinstance(c, ast.Attribute) and isinstance(c.value, ast.Name) and c.value.id == "re":
                    hits.add(fn)
                elif isinstance(c, ast.Name) and c.id in pats:
                    hits.add(fn)
            visit(c, nf)

    visit(tree, None)
    return hits


def test_routing_modules_found():
    names = {p.name for p in _files()}
    assert {"hands.py", "meeting.py", "room_router.py", "hands_tools.py"} <= names


def test_no_regex_on_his_text_outside_allowlist():
    bad = []
    for p in _files():
        for fn in sorted(_re_uses(p)):
            if (p.name, fn) not in ALLOWED:
                bad.append(f"{p.name}:{fn}")
    assert not bad, ("regex in a routing module. Let the model fill a field instead, or add a "
                     "safety filter to ALLOWED with a reason: " + ", ".join(bad))


def test_allowlist_has_no_stale_entries():
    live = {(p.name, fn) for p in _files() for fn in _re_uses(p)}
    stale = sorted(set(ALLOWED) - live)
    assert not stale, f"remove from ALLOWED, no longer uses re: {stale}"
