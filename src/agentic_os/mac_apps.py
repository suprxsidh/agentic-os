from __future__ import annotations

import subprocess
from difflib import get_close_matches

from .applescript import applescript_string

_INDEX_TIMEOUT = 10.0
_MATCH_CUTOFF = 0.75
_SUBPROCESS_TIMEOUT = 5.0


def _index_applications() -> list[str]:
    try:
        result = subprocess.run(
            ["mdfind", 'kMDItemKind == "Application"'],
            capture_output=True,
            text=True,
            timeout=_INDEX_TIMEOUT,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []
    if result.returncode != 0:
        return []
    names = []
    for line in result.stdout.strip().splitlines():
        line = line.strip()
        if line.endswith(".app"):
            names.append(line.rsplit("/", 1)[-1][: -len(".app")])
    return names


def _find_best_match(query: str, app_names: list[str]) -> str | None:
    lowered_to_original = {name.lower(): name for name in app_names}
    q = query.lower()
    if q in lowered_to_original:
        return lowered_to_original[q]
    for candidates in (
        [k for k in lowered_to_original if k.startswith(q)],
        [k for k in lowered_to_original if q in k],
    ):
        if candidates:
            return lowered_to_original[min(candidates, key=len)]
    matches = get_close_matches(q, list(lowered_to_original), n=1, cutoff=_MATCH_CUTOFF)
    return lowered_to_original[matches[0]] if matches else None


def open_app(app_name: str) -> str:
    app_names = _index_applications()
    if not app_names:
        return "Could not index installed applications (Spotlight unavailable)."

    matched = _find_best_match(app_name, app_names)
    if matched is None:
        return f"No installed application matching '{app_name}'."

    script = f"tell application {applescript_string(matched)} to activate"
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return f"Timed out opening '{matched}'."
    except OSError:
        return "Could not run osascript."

    if result.returncode != 0:
        return f"AppleScript error opening '{matched}': {result.stderr.strip()}"
    return f"opened {matched}."
