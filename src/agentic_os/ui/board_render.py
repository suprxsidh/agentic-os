# src/agentic_os/ui/board_render.py
"""BoardModel -> self-contained HTML document. No AppKit/WebKit imports here."""
from __future__ import annotations

import html as html_mod
import re
from datetime import date

from ..board import BoardModel
from ..task_model import Task

_CSS = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body {
  font: 13px/1.45 -apple-system, sans-serif;
  margin: 0; display: grid; height: 100vh; overflow: hidden;
  grid-template-columns: 44% 56%; grid-template-rows: minmax(0, 1fr) auto;
  background: Canvas; color: CanvasText;
}
.col { padding: 10px 12px; overflow-y: auto; min-height: 0; }
#schedule { display: flex; flex-direction: column; }
#tasks { border-left: 1px solid color-mix(in srgb, CanvasText 12%, transparent); }
.entry { border-radius: 8px; padding: 5px 9px; margin: 2px 0; min-height: 22px;
         display: flex; flex-direction: column; justify-content: center; }
.event { background: color-mix(in srgb, #4a90d9 22%, Canvas);
         border-left: 3px solid #4a90d9; }
.free  { background: color-mix(in srgb, CanvasText 4%, Canvas);
         color: color-mix(in srgb, CanvasText 45%, Canvas); font-size: 11px; }
.time { font-size: 10px; opacity: .7; }
h2 { font-size: 11px; text-transform: uppercase; letter-spacing: .06em;
     opacity: .6; margin: 14px 0 4px; }
h2:first-child { margin-top: 0; }
.task { display: flex; gap: 7px; align-items: baseline; padding: 3px 0; }
.task input { margin: 0; }
.cat { font-size: 10px; opacity: .55; }
.overdue h2 { color: #d9534a; opacity: 1; }
.note { font-size: 11px; opacity: .55; font-style: italic; }
#overlay { position: fixed; left: 10px; right: 10px; bottom: 10px;
  background: color-mix(in srgb, #4a90d9 14%, Canvas);
  border: 1px solid #4a90d9; border-radius: 10px; padding: 9px 34px 9px 12px;
  white-space: pre-wrap; box-shadow: 0 4px 14px rgba(0,0,0,.18); }
#overlay .close { position: absolute; top: 6px; right: 8px; border: none;
  background: none; color: inherit; font-size: 13px; cursor: pointer; }
.pending { display: flex; align-items: center; gap: 10px; margin-top: 7px;
  padding-top: 7px; border-top: 1px solid color-mix(in srgb, CanvasText 15%, transparent); }
.pending button { border: 1px solid #4a90d9; background: #4a90d9; color: white;
  border-radius: 6px; padding: 2px 12px; font-size: 12px; cursor: pointer; }
.pending button:disabled { opacity: .5; cursor: default; }
#kai { grid-column: 1 / -1; margin: 8px; padding: 8px 10px; border-radius: 8px;
       background: rgba(120, 90, 200, 0.12); font-size: 12px; }
#kai .kai-label { font-weight: 600; margin-right: 6px; }
"""

_JS = """
function completeTask(el) {
  window.webkit.messageHandlers.board.postMessage({
    action: "complete_task",
    category: el.dataset.category,
    index: parseInt(el.dataset.index, 10)
  });
  el.disabled = true;
}
function dismissOverlay() {
  var o = document.getElementById("overlay");
  if (o) o.remove();
}
function confirmPending(el) {
  window.webkit.messageHandlers.board.postMessage({
    action: "confirm_pending",
    id: parseInt(el.dataset.id, 10)
  });
  el.disabled = true;
}
"""


def _esc(text: str) -> str:
    return html_mod.escape(str(text))


_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_EM_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")


def _brief_line(line: str) -> str:
    # brief text arrives as markdown bullets; escape first, then restore
    # inline emphasis so ** / * never display literally
    escaped = _esc(line)
    if escaped.startswith("- "):
        escaped = "• " + escaped[2:]
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    return _EM_RE.sub(r"<em>\1</em>", escaped)


def _minutes(entry) -> int:
    return max(1, int((entry.end - entry.start).total_seconds() // 60))


def _render_timeline(model: BoardModel) -> str:
    if model.calendar_error:
        return '<div class="note">calendar unavailable</div>'
    parts = []
    for e in model.timeline:
        time_str = f"{e.start:%H:%M}&ndash;{e.end:%H:%M}"
        if e.kind == "event":
            parts.append(
                f'<div class="entry event" style="flex-grow: {_minutes(e)}">'
                f'<span class="time">{time_str} &middot; {_esc(e.calendar_name)}</span>'
                f"<span>{_esc(e.title)}</span></div>"
            )
        else:
            parts.append(
                f'<div class="entry free" style="flex-grow: {_minutes(e)}">'
                f'<span class="time">{time_str}</span><span>(free)</span></div>'
            )
    return "".join(parts) or '<div class="note">no events today</div>'


def _render_task_row(cat: str, idx: int, task: Task) -> str:
    return (
        f'<div class="task"><input type="checkbox" data-category="{_esc(cat)}" '
        f'data-index="{idx}" onchange="completeTask(this)">'
        f"<span>{_esc(task.text)} <span class=\"cat\">{_esc(cat)}</span></span></div>"
    )


def _render_tasks(model: BoardModel) -> str:
    parts = []
    parts.append('<div class="overdue"><h2>&#9888; Overdue</h2>')
    if model.overdue:
        parts.extend(_render_task_row(c, i, t) for c, i, t in model.overdue)
    else:
        parts.append('<div class="note">nothing overdue</div>')
    parts.append("</div><h2>&#9679; Due today</h2>")
    if model.due_today:
        parts.extend(_render_task_row(c, i, t) for c, i, t in model.due_today)
    else:
        parts.append('<div class="note">nothing due</div>')
    parts.append("<h2>&#9656; Projects</h2>")
    if model.project_actions:
        for name, actions in model.project_actions:
            parts.append(f"<div><strong>{_esc(name)}</strong>")
            for a in actions:
                parts.append(f'<div class="task"><span>&#8226; {_esc(a)}</span></div>')
            parts.append("</div>")
    else:
        parts.append('<div class="note">no project actions</div>')
    return "".join(parts)


def _render_pending(pending: list[tuple[int, str]]) -> str:
    return "".join(
        f'<div class="pending"><span>{_esc(description)}</span>'
        f'<button data-id="{pid}" onclick="confirmPending(this)">Confirm</button></div>'
        for pid, description in pending
    )


def render_board(
    model: BoardModel,
    today: date,
    overlay: str | None = None,
    pending: list[tuple[int, str]] | None = None,
    kai_brief: str | None = None,
) -> str:
    pending = pending or []
    overlay_html = ""
    if overlay is not None or pending:
        body = _esc(overlay) if overlay is not None else ""
        overlay_html = (
            f'<div id="overlay">{body}{_render_pending(pending)}'
            '<button class="close" onclick="dismissOverlay()">&times;</button></div>'
        )

    kai_html = ""
    if kai_brief:
        lines = "".join(
            f"<div>{_brief_line(line)}</div>" for line in kai_brief.splitlines()
        )
        kai_html = f'<div id="kai"><span class="kai-label">Kai says</span>{lines}</div>'

    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{_CSS}</style>
<script>{_JS}</script></head>
<body>
<div id="schedule" class="col">{_render_timeline(model)}</div>
<div id="tasks" class="col">{_render_tasks(model)}</div>
{kai_html}
{overlay_html}
</body></html>"""
