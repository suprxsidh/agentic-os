"""Pull the phone's listen-only voice clips to the Mac and match them with the heard text."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .config import brain_root

ADB = "/opt/homebrew/bin/adb"
PHONE_DIR = "/sdcard/Android/data/kai.phone/files/clips"


def _real_adb(args: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run([ADB, *args], capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _has_device(out: str) -> bool:
    return any(ln.split("\t")[-1].strip() == "device" for ln in out.splitlines()[1:] if "\t" in ln)


def _log_rows() -> list[dict]:
    p = Path(brain_root()) / "kai" / "listen_only_log.jsonl"
    rows = []
    try:
        for ln in p.read_text().splitlines():
            try:
                rows.append(json.loads(ln))
            except ValueError:
                rows.append({})
    except OSError:
        pass
    return rows


def pull(adb=_real_adb, today: str | None = None) -> tuple[int, str]:
    """Copy clips to ~/brain/kai/voice_clips/<date>/, then delete the phone copies that arrived whole."""
    from datetime import date

    code, out = adb(["devices"])
    if code != 0 or not _has_device(out):
        return 1, "No phone listed by adb. Plug it in, unlock it, allow USB debugging."
    code, out = adb(["shell", "ls", PHONE_DIR])
    names = sorted((n.strip() for n in out.splitlines() if n.strip().endswith(".wav")), key=lambda n: _order_key(n))
    if code != 0 or not names:
        return 0, "No clips on the phone."
    root = Path(brain_root()) / "kai" / "voice_clips"
    day = root / (today or date.today().isoformat())
    stage = root / ".incoming"
    stage.mkdir(parents=True, exist_ok=True)
    for old in stage.glob("*.wav"):
        old.unlink()
    code, out = adb(["pull", PHONE_DIR + "/.", str(stage)])
    if code != 0:
        return 1, "adb pull failed, phone copies kept: " + out.strip()[:200]
    good = [n for n in names if (stage / n).exists() and (stage / n).stat().st_size > 44]
    if not good:
        return 1, "Pulled files look empty, phone copies kept."
    day.mkdir(parents=True, exist_ok=True)
    state_f = root / "state.json"
    try:
        used = int(json.loads(state_f.read_text()).get("log_rows_used", 0))
    except (OSError, ValueError):
        used = 0
    manifest = day / "manifest.jsonl"
    n = sum(1 for _ in manifest.open()) if manifest.exists() else 0
    log = _log_rows()
    lines = []
    for i, name in enumerate(good):
        row = log[used + i] if used + i < len(log) else None
        out_name = f"{n + i + 1:03d}.wav"
        (stage / name).replace(day / out_name)
        lines.append(json.dumps({"file": out_name, "phone_name": name,
                                 "heard": row.get("heard") if row else None,
                                 "alts": row.get("alts", []) if row else [],
                                 "ts": row.get("ts") if row else None}, ensure_ascii=False))
    with manifest.open("a") as f:
        f.write("\n".join(lines) + "\n")
    state_f.write_text(json.dumps({"log_rows_used": min(len(log), used + len(good))}))
    for name in good:
        adb(["shell", "rm", f"{PHONE_DIR}/{name}"])
    left = len(names) - len(good)
    return (0 if not left else 1), f"Pulled {len(good)} clips to {day}." + (f" {left} looked empty and stayed on the phone." if left else "")


def _order_key(name: str) -> tuple[int, str]:
    parts = name.removesuffix(".wav").split("-")
    try:
        return int(parts[1]), name
    except (IndexError, ValueError):
        return 0, name
