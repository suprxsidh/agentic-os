"""Mac side of the Kai Terminal Bridge extension (Antigravity / VS Code).

The extension of each editor window writes ~/.config/agentic-os/antigravity/<pid>.json (port, token).
This module reads those files and calls 127.0.0.1 only. It lists terminals, sends text and sends a
named key. It never reads terminal output: the extension cannot give any. Spec:
docs/superpowers/specs/2026-11-26-antigravity-write.md
"""
from __future__ import annotations

import json
import os
import stat
import urllib.error
import urllib.request

from .config import state_dir

TIMEOUT_S = 3.0
OFF_REASON = "Antigravity extension is off or its token is stale"


class AntigravityError(Exception):
    """The extension is not usable. The text is a plain reason."""


def _endpoints() -> list[dict]:
    """One entry per editor window file: {"id", "port", "token"}. Files that are open to other users
    or malformed are skipped."""
    d = state_dir() / "antigravity"
    try:
        names = sorted(p for p in os.listdir(d) if p.endswith(".json"))
    except OSError:
        return []
    out = []
    for name in names:
        path = d / name
        try:
            st = path.stat()
            if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
                continue
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        port, token = data.get("port"), data.get("token")
        if isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535 \
                and isinstance(token, str) and len(token) >= 32:
            out.append({"id": name[:-5], "port": port, "token": token})
    return out


def _post(ep: dict, route: str, body: dict) -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{ep['port']}{route}", data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {ep['token']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        why = ""
        try:
            why = str(json.loads(e.read()).get("why", ""))
        except (OSError, ValueError, AttributeError):
            pass
        if e.code in (401, 403):
            raise AntigravityError(OFF_REASON) from e
        raise AntigravityError(f"Antigravity extension refused: {why or e.code}") from e
    except (OSError, ValueError) as e:      # refused connection, timeout, bad JSON
        raise AntigravityError(OFF_REASON) from e
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise AntigravityError("Antigravity extension refused: "
                               f"{data.get('why', '?') if isinstance(data, dict) else '?'}")
    return data


def terminals() -> list[dict]:
    """Terminals of every reachable window: {"ep", "pid", "name"}. Raises AntigravityError when no
    window answers."""
    eps = _endpoints()
    if not eps:
        raise AntigravityError(OFF_REASON)
    out, errors = [], []
    for ep in eps:
        try:
            data = _post(ep, "/terminals", {})
        except AntigravityError as e:
            errors.append(e)
            continue
        for t in data.get("terminals", []):
            if isinstance(t, dict) and isinstance(t.get("pid"), int) and not isinstance(t["pid"], bool):
                out.append({"ep": ep["id"], "pid": t["pid"], "name": str(t.get("name", ""))})
    if not out and errors and len(errors) == len(eps):
        raise errors[0]
    return out


def _endpoint(ep_id: str) -> dict:
    for ep in _endpoints():
        if ep["id"] == ep_id:
            return ep
    raise AntigravityError(OFF_REASON)


def send(ep_id: str, pid: int, text: str, newline: bool) -> None:
    _post(_endpoint(ep_id), "/send", {"pid": pid, "text": text, "newline": bool(newline)})


def key(ep_id: str, pid: int, name: str) -> None:
    _post(_endpoint(ep_id), "/key", {"pid": pid, "key": name})
