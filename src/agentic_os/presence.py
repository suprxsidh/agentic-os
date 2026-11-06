"""Is Suprasidh at the laptop? True only when a display is awake and the screen is
not locked. Read-only `ioreg` probes, no extra packages. Any probe failure counts as
present, so reminders are never silenced for good."""
from __future__ import annotations

import plistlib
import subprocess

_warned = False
_TIMEOUT = 5


def _ioreg(run, *args: str):
    r = run(["ioreg", *args, "-a"], capture_output=True, timeout=_TIMEOUT)
    raw = r.stdout
    return plistlib.loads(raw) if raw and raw.strip() else None


def _locked(run) -> bool:
    data = _ioreg(run, "-n", "Root", "-d1")
    if isinstance(data, list):
        data = data[0] if data else {}
    if not isinstance(data, dict):
        raise ValueError("no Root data")
    return bool(data.get("IOConsoleLocked", False))


def _states(data) -> list[int]:
    out = []
    for node in data if isinstance(data, list) else []:
        pm = node.get("IOPowerManagement") if isinstance(node, dict) else None
        if isinstance(pm, dict) and isinstance(pm.get("CurrentPowerState"), int):
            out.append(pm["CurrentPowerState"])
    return out


def _display_awake(run) -> bool:
    """Apple Silicon: the display framebuffers report power state 1 (on) or 0 (off).
    Intel: IODisplayWrangler. No data at all: assume awake."""
    for cls in ("IOMobileFramebufferAP", "IODisplayWrangler"):
        states = _states(_ioreg(run, "-r", "-c", cls))
        if states:
            return max(states) > 0
    return True


def is_present(run=subprocess.run) -> bool:
    global _warned
    try:
        if _locked(run):
            return False
        return _display_awake(run)
    except Exception as exc:  # never silence reminders because a probe broke
        if not _warned:
            _warned = True
            print(f"managers: presence probe failed: {type(exc).__name__}: {exc}", flush=True)
        return True
