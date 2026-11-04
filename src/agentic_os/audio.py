"""Audio probes for the Kai volume rule. Pure parsers plus thin subprocess wrappers.
Virtual and USB outputs (eqMac, BlackHole) count as speakers, never headphones."""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AudioState:
    volume: int
    muted: bool
    device: str
    headphones: bool


_VOL_RE = re.compile(r"output volume:(\d+)")
_MUTE_RE = re.compile(r"output muted:(true|false)")
_NAME_RE = re.compile(r"headphone|airpods|buds", re.IGNORECASE)


def parse_volume_settings(text: str) -> tuple[int, bool]:
    v, m = _VOL_RE.search(text), _MUTE_RE.search(text)
    if not v or not m:
        raise ValueError(f"unparseable volume settings: {text!r}")
    return int(v.group(1)), m.group(1) == "true"


def parse_default_output(json_text: str) -> tuple[str, str]:
    try:
        data = json.loads(json_text)
        for group in data["SPAudioDataType"]:
            for item in group.get("_items", []):
                if item.get("coreaudio_default_audio_output_device") == "spaudio_yes":
                    return item.get("_name", ""), item.get("coreaudio_device_transport", "")
    except (ValueError, TypeError, KeyError, AttributeError):
        pass
    return "", ""


def is_headphones(name: str, transport: str, extra: set[str]) -> bool:
    return "bluetooth" in transport.lower() or bool(_NAME_RE.search(name)) or name in extra


def load_extra_headphones(brain_root: Path) -> set[str]:
    try:
        lines = (brain_root / "kai" / "headphones.txt").read_text().splitlines()
    except OSError:
        return set()
    return {ln.strip() for ln in lines if ln.strip()}


def _run(cmd: list[str], timeout: float = 5) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=True).stdout


def read_audio(brain_root: Path) -> AudioState | None:
    try:
        vol, muted = parse_volume_settings(_run(["osascript", "-e", "get volume settings"]))
        name, transport = parse_default_output(_run(["system_profiler", "SPAudioDataType", "-json"], 10))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not name:
        return None
    return AudioState(vol, muted, name, is_headphones(name, transport, load_extra_headphones(brain_root)))


def set_muted(muted: bool) -> None:
    _run(["osascript", "-e", f"set volume output muted {'true' if muted else 'false'}"])
