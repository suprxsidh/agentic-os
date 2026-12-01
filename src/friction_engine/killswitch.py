"""Kill switch: the file <flags_dir>/KILL means every component must stop."""
import os
import time
from pathlib import Path

KILL_NAME = "KILL"


def _path(flags_dir) -> Path:
    return Path(flags_dir) / KILL_NAME


def is_killed(flags_dir) -> bool:
    return _path(flags_dir).exists()


def kill(flags_dir, reason: str) -> None:
    Path(flags_dir).mkdir(parents=True, exist_ok=True)
    _path(flags_dir).write_text(f"{time.time():.3f}\n{reason}\n")


def clear(flags_dir) -> None:
    try:
        os.remove(_path(flags_dir))
    except FileNotFoundError:
        pass
