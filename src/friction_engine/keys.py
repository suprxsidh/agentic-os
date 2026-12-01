"""Keys live in the macOS Keychain only. Never written to a file."""
from __future__ import annotations

import os
import secrets
import subprocess

SERVICE = "friction-engine"


class KeyError_(Exception):
    pass


def load_or_create_key(name: str) -> bytes:
    test = os.environ.get("FRICTION_ENGINE_TEST_KEY")
    if test:
        key = bytes.fromhex(test)
        if len(key) != 32:
            raise KeyError_("test key must be 64 hex chars")
        return key
    r = subprocess.run(
        ["security", "find-generic-password", "-s", SERVICE, "-a", name, "-w"],
        capture_output=True, text=True, check=False)
    if r.returncode == 0 and r.stdout.strip():
        key = bytes.fromhex(r.stdout.strip())
        if len(key) != 32:
            raise KeyError_("stored key has wrong length")
        return key
    key = secrets.token_bytes(32)
    a = subprocess.run(
        ["security", "add-generic-password", "-s", SERVICE, "-a", name,
         "-w", key.hex()],
        capture_output=True, text=True, check=False)
    if a.returncode != 0:
        raise KeyError_("could not store key in Keychain")
    return key
