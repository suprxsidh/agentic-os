"""Size cap for append-only logs: one shared helper.

rotate_if_big() moves a log that reached MAX_BYTES to `<name>.1`, replacing the
old backup. Call it just before an append. It never raises.
"""
from __future__ import annotations

import os
from pathlib import Path

MAX_BYTES = 1_000_000


def rotate_if_big(path: Path | str, max_bytes: int = MAX_BYTES) -> bool:
    """True when the file was rotated."""
    p = Path(path)
    try:
        if p.stat().st_size < max_bytes:
            return False
        os.replace(p, p.with_name(p.name + ".1"))
        return True
    except OSError:
        return False
