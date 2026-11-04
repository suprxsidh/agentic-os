"""Where Suprasidh is: office, home or other, from default-gateway MACs.
Known MACs live in ~/brain/kai/{place}-macs.txt (one per line, # comments)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from .office import normalize_token


def _path(brain_root: Path, place: str) -> Path:
    return brain_root / "kai" / f"{place}-macs.txt"


def load_place_macs(brain_root: Path, place: str) -> set[str]:
    try:
        lines = _path(brain_root, place).read_text().splitlines()
    except OSError:
        return set()
    return {m for ln in lines if (m := normalize_token(ln.split("#")[0].strip()))}


def learn_place(brain_root: Path, place: str, current: dict[str, str]) -> set[str]:
    known = load_place_macs(brain_root, place)
    new = {normalize_token(m) for m in current.values()} - {None} - known
    if new:
        path = _path(brain_root, place)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            for mac in sorted(new):
                f.write(f"{mac}  # {place} gateway, learned {date.today().isoformat()}\n")
    return known | new


def current_place(fingerprints: dict[str, str], brain_root: Path) -> str:
    macs = {normalize_token(m) for m in fingerprints.values()} - {None}
    if macs & load_place_macs(brain_root, "office"):
        return "office"
    if macs & load_place_macs(brain_root, "home"):
        return "home"
    return "other"
