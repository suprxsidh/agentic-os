"""Markdown-lite -> safe HTML for Kai's text. Escape first, then restore
inline emphasis, so ** / * never display literally and raw HTML never
reaches innerHTML. No AppKit/WebKit imports here."""
from __future__ import annotations

import html as html_mod
import re

_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_EM_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def render_md_line(line: str) -> str:
    escaped = html_mod.escape(str(line))
    if escaped.startswith("- "):
        escaped = "• " + escaped[2:]
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    return _EM_RE.sub(r"<em>\1</em>", escaped)


def render_md_block(text: str) -> str:
    return "".join(
        f"<div>{render_md_line(line) or '<br>'}</div>" for line in text.splitlines()
    )
