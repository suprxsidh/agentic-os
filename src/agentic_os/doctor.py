"""`agentic doctor`: check what the Kai hands tools need from outside, and whether agentd runs old code.

Read-only. A check returns True (fine), False (a problem) or None (cannot tell). None is never a
problem: it only counts as "unknown" in the summary line. Checks never ask the Mac for a permission:
the TCC database is only read, and Apple Events go only to an app that pgrep says is running.
"""
from __future__ import annotations

import os
import plistlib
import shutil
import sqlite3
import subprocess
from pathlib import Path

from . import code_version

LAUNCHD_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"  # what a launchd job gets when its plist sets no PATH
AGENTD_LABEL = "com.suprasidh.agentd"
KICKSTART = f"launchctl kickstart -k gui/$(id -u)/{AGENTD_LABEL}"
_BUNDLE = {"Arc": "company.thebrowser.Browser", "System Events": "com.apple.systemevents",
           "Contacts": "com.apple.AddressBook", "Reminders": "com.apple.reminders"}
def _tool_fallbacks() -> dict[str, list[Path]]:
    """Folders a tool itself searches when PATH misses the binary. Doctor must use the same ones, or it
    reports a false problem (live 2026-11-22: wezterm was 'missing' though claude_sessions finds it)."""
    from .claude_sessions import _WEZTERM_PATHS
    return {"claude": [Path.home() / ".local" / "bin"],
            "wezterm": [Path(p).parent for p in _WEZTERM_PATHS]}


_EXTRA_BIN = _tool_fallbacks()


def _service_path() -> str:
    plist = Path.home() / "Library" / "LaunchAgents" / f"{AGENTD_LABEL}.plist"
    try:
        return plistlib.loads(plist.read_bytes()).get("EnvironmentVariables", {}).get("PATH") or LAUNCHD_PATH
    except (OSError, ValueError, plistlib.InvalidFileException):
        return LAUNCHD_PATH


def check_binary(name: str) -> bool | None:
    """True when found. False when missing, or found only outside the PATH agentd gets (the K12 wezterm case)."""
    if os.path.isabs(name):
        return os.access(name, os.X_OK)
    if shutil.which(name, path=_service_path()):
        return True
    if any(os.access(d / name, os.X_OK) for d in _EXTRA_BIN.get(name, [])):
        return True
    return False


def _tcc(service: str, target: str | None) -> bool | None:
    """True if an allow row exists, False if only deny rows exist, None when the database cannot be read or has nothing."""
    db = Path.home() / "Library" / "Application Support" / "com.apple.TCC" / "TCC.db"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=0.5)
        try:
            if target:
                rows = con.execute("select auth_value from access where service=? and indirect_object_identifier=?",
                                   (service, target)).fetchall()
            else:
                rows = con.execute("select auth_value from access where service=?", (service,)).fetchall()
        finally:
            con.close()
    except (sqlite3.Error, OSError):
        return None
    vals = {r[0] for r in rows}
    if 2 in vals:
        return True
    return False if 0 in vals else None


def check_permission(kind: str, app: str) -> bool | None:
    if kind == "accessibility":
        return _tcc("kTCCServiceAccessibility", None)
    if kind == "automation":
        return _tcc("kTCCServiceAppleEvents", _BUNDLE.get(app))
    return None


def _running(app: str) -> bool:
    return subprocess.run(["pgrep", "-x", app], capture_output=True, timeout=2).returncode == 0


def check_arc_js() -> bool | None:
    """Arc's "Allow JavaScript from Apple Events". Only asked when Arc runs; anything unclear is unknown."""
    try:
        if not _running("Arc"):
            return None
        r = subprocess.run(["osascript", "-e", 'tell application "Arc" to execute front window\'s active tab '
                            'javascript "1"'], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode == 0:
        return True
    return False if "javascript" in r.stderr.lower() and "apple" in r.stderr.lower() else None


SETTING_CHECKS = {"allow_js_apple_events": check_arc_js}
SETTING_TEXT = {"allow_js_apple_events": ("Arc blocks JavaScript from Apple Events",
                                          "in Arc open View > Developer > Allow JavaScript from Apple Events")}


def check_agentd_version() -> str | None:
    """A problem line when the running agentd started before the code on disk changed; else None."""
    rec = code_version.read_record()
    if not rec:
        return None
    try:
        os.kill(int(rec["pid"]), 0)
    except (OSError, KeyError, ValueError, TypeError):
        return None  # agentd is not running: nothing runs old code
    try:
        stale = code_version.is_stale(float(rec["started"]))
    except (KeyError, ValueError, TypeError):
        return None
    return f"agentd runs old code: restart with {KICKSTART}" if stale else None


def _fix_binary(name: str) -> str:
    if os.path.isabs(name):
        return f"install it at {name}"
    if shutil.which(name):
        return f"agentd's PATH is {_service_path()}: set PATH in the {AGENTD_LABEL} plist, then {KICKSTART}"
    return f"install {name}"


def _describe(need: tuple) -> tuple[str, str]:
    kind = need[0]
    if kind == "binary":
        found = shutil.which(need[1]) if not os.path.isabs(need[1]) else None
        what = f"{need[1]} is not on agentd's PATH" if found else f"{need[1]} not found"
        return what, _fix_binary(need[1])
    if kind == "permission":
        _, perm, app = need
        if perm == "accessibility":
            return ("Accessibility access is denied",
                    "System Settings > Privacy & Security > Accessibility: allow the app that runs Kai")
        return (f"Automation access to {app} is denied",
                f"System Settings > Privacy & Security > Automation: allow the app that runs Kai to control {app}")
    _, app, key = need
    what, fix = SETTING_TEXT.get(key, (f"{app} setting {key} is off", f"turn on {key} in {app}"))
    return what, fix


def run_checks(needs: dict[str, list[tuple]], checks: dict | None = None,
               agentd_check=None) -> tuple[list[str], int, int]:
    """Returns (problem lines, checks run, unknown count). `checks` maps kind to fn(*need[1:]) -> bool|None."""
    checks = checks or {"binary": check_binary, "permission": check_permission,
                        "app_setting": lambda app, key: SETTING_CHECKS.get(key, lambda: None)()}
    tools_by_need: dict[tuple, list[str]] = {}
    for tool, ns in needs.items():
        for n in ns:
            tools_by_need.setdefault(tuple(n), []).append(tool)
    problems: list[str] = []
    unknown = 0
    for need, tools in tools_by_need.items():
        try:
            ok = checks[need[0]](*need[1:])
        except Exception:
            ok = None
        if ok is None:
            unknown += 1
        elif ok is False:
            what, fix = _describe(need)
            problems.append(f"{what}. Breaks: {', '.join(tools)}. Fix: {fix}.")
    total = len(tools_by_need)
    line = (agentd_check or check_agentd_version)()
    total += 1
    if line:
        problems.append(line)
    return problems, total, unknown


def main() -> int:
    from .hands import NEEDS

    problems, total, unknown = run_checks(NEEDS)
    for p in problems:
        print(p)
    if not problems:
        print(f"all good ({total} checks, {unknown} unknown)" if unknown else f"all good ({total} checks)")
        return 0
    print(f"{len(problems)} problem(s) in {total} checks ({unknown} unknown)")
    return 1
