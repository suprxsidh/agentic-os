"""Read-only audit view of outbox payloads. Never moves or edits outbox files."""
from __future__ import annotations

import html
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

TOKEN_RE = re.compile(r"tok_[0-9a-f]{12}")
STATES = ("pending", "approved", "blocked")
BANNER = ("Plain form is shown only on this Mac. "
          "Only the token form can ever leave, after approval.")
Lookup = Callable[[str], "str | None"]


def load_entries(outbox_dir) -> list[dict]:
    out = []
    root = Path(outbox_dir)
    for state in STATES:
        d = root / state
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("not an object")
                created = data.get("created")
                out.append({
                    "id": str(data.get("id", f.stem)),
                    "state": state,
                    "created": float(created) if isinstance(created, (int, float)) else 0.0,
                    "payload": data.get("payload") if isinstance(data.get("payload"), dict) else {},
                    "reason": data.get("reason"),
                })
            except (OSError, ValueError, TypeError):
                try:
                    created = f.stat().st_mtime
                except OSError:
                    created = 0.0
                out.append({"id": f.stem, "state": "unreadable", "created": created,
                            "payload": {}, "reason": None})
    out.sort(key=lambda e: e["created"], reverse=True)
    return out


def _sub(s: str, lookup: Lookup) -> str:
    def rep(m):
        try:
            v = lookup(m.group(0))
        except Exception:
            v = None
        return "?" if v is None else str(v)
    return TOKEN_RE.sub(rep, s)


def plain_form(payload: Any, lookup: Lookup) -> Any:
    if isinstance(payload, str):
        return _sub(payload, lookup)
    if isinstance(payload, dict):
        return {(_sub(k, lookup) if isinstance(k, str) else k): plain_form(v, lookup)
                for k, v in payload.items()}
    if isinstance(payload, (list, tuple)):
        return [plain_form(v, lookup) for v in payload]
    return payload


def _compact(x: Any) -> str:
    return json.dumps(x, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def _primitive(e: dict) -> str:
    p = e["payload"].get("primitive") if isinstance(e["payload"], dict) else None
    return str(p) if p else "-"


def summary(entries: list[dict]) -> str:
    counts = {s: 0 for s in (*STATES, "unreadable")}
    for e in entries:
        counts[e["state"]] = counts.get(e["state"], 0) + 1
    hand = counts["approved"] < 20 or counts["blocked"] > 0
    return (f"pending {counts['pending']}, approved {counts['approved']}, "
            f"blocked {counts['blocked']}, unreadable {counts['unreadable']}. "
            f"Hand approval is {'ON' if hand else 'OFF'}.")


def render_text(entries: list[dict], lookup: Lookup) -> str:
    lines = [summary(entries), BANNER, ""]
    head = ("id", "state", "primitive", "token form", "plain form", "reason")
    rows = [head]
    for e in entries:
        rows.append((e["id"], e["state"], _primitive(e), _compact(e["payload"]),
                     _compact(plain_form(e["payload"], lookup)), str(e["reason"] or "")))
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    for r in rows:
        lines.append("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
    return "\n".join(lines) + "\n"


_CSS = ("body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:1.5em;color:#222}"
        ".banner{background:#fff3cd;border:1px solid #d4a017;padding:.6em;margin:.8em 0}"
        "table{border-collapse:collapse;width:100%}"
        "th,td{border:1px solid #ccc;padding:.4em;text-align:left;vertical-align:top}"
        "code,pre{font-family:Menlo,monospace;font-size:12px;white-space:pre-wrap;"
        "word-break:break-all;margin:0}")


def render_html(entries: list[dict], lookup: Lookup) -> str:
    esc = html.escape
    rows = []
    for e in entries:
        cmds = ""
        if e["state"] == "pending":
            i = e["id"]
            cmds = (f"<pre>python -m friction_engine approve {esc(i)}</pre>"
                    f"<pre>python -m friction_engine block {esc(i)}</pre>")
        rows.append(
            "<tr>"
            f"<td><code>{esc(e['id'])}</code></td><td>{esc(e['state'])}</td>"
            f"<td>{esc(_primitive(e))}</td>"
            f"<td><pre>{esc(_compact(e['payload']))}</pre></td>"
            f"<td><pre>{esc(_compact(plain_form(e['payload'], lookup)))}</pre></td>"
            f"<td>{esc(str(e['reason'] or ''))}</td><td>{cmds}</td></tr>")
    return ("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\">"
            "<title>Friction engine audit</title>"
            f"<style>{_CSS}</style></head><body>"
            "<h1>Friction engine audit</h1>"
            f"<p>{esc(summary(entries))}</p>"
            f"<div class=\"banner\">{esc(BANNER)}</div>"
            "<table><tr><th>id</th><th>state</th><th>primitive</th><th>token form</th>"
            "<th>plain form</th><th>reason</th><th>commands</th></tr>"
            + "".join(rows) + "</table></body></html>\n")


def write_html(entries: list[dict], lookup: Lookup, path) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(render_html(entries, lookup))
    os.chmod(str(path), 0o600)
