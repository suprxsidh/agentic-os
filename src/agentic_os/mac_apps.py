from __future__ import annotations

import subprocess
from difflib import get_close_matches

from .applescript import applescript_string

_MATCH_CUTOFF = 0.6
_SUBPROCESS_TIMEOUT = 5.0


def _index_applications() -> list[str]:
    try:
        result = subprocess.run(
            ["mdfind", 'kMDItemKind == "Application"'],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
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
    matches = get_close_matches(
        query.lower(), list(lowered_to_original), n=1, cutoff=_MATCH_CUTOFF
    )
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
    except FileNotFoundError:
        return "osascript not found — is this macOS?"

    if result.returncode != 0:
        return f"AppleScript error opening '{matched}': {result.stderr.strip()}"
    return f"opened {matched}."
