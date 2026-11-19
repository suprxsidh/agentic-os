"""Make a safe copy of ~/brain for room tests. Usage: make_brain_copy.py <target>.

The copy has no EEN (work) project. The real brain is only read.
"""
import json
import shutil
import sys
from datetime import date
from pathlib import Path

REAL = Path.home() / "brain"
SCRATCH = Path("/private/tmp/claude-502/-Users-Suprasidh-opencode-projects-stuff/"
               "b8208940-f093-4e63-b3aa-d722ff7438d0/scratchpad")
MAX_FILE = 2_000_000  # skip files bigger than 2 MB
MIN_FREE_GB = 20
# Folders and files the room reads. Everything else stays behind.
KAI_KEEP = ["managers", "about", "persona.md", "aliases.json", "apps.json", "loops.md",
            "spheres.md", "rules", "dispatch_config.json", "schedule.json", "release.json",
            "pings.json", "evening.json", "inbox.jsonl", "ledger.jsonl", "routines-plan.md"]


def een_names() -> set[str]:
    """Ask the engine which projects are EEN. Read-only use."""
    sys.path.insert(0, str(Path.home() / "agentic-os" / "src"))
    from agentic_os import managers
    names = {p.stem for p in (REAL / "projects").glob("*.md")}
    names |= {p.stem for p in (REAL / "kai" / "managers").glob("*.md")}
    return {n for n in names if managers.is_een(REAL, n)}


def free_gb() -> float:
    return shutil.disk_usage(Path.home()).free / 1e9


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    target = Path(sys.argv[1]).expanduser().resolve()
    if free_gb() < MIN_FREE_GB:
        print(f"refuse: only {free_gb():.0f} GB free, need {MIN_FREE_GB}")
        return 1
    real = REAL.resolve()
    if target == real or real in target.parents or target in real.parents:
        print("refuse: target is inside or around ~/brain")
        return 1
    if target.exists() and any(target.iterdir()):
        print("refuse: target exists and is not empty")
        return 1
    if SCRATCH.resolve() not in target.parents:
        print(f"refuse: target must be under {SCRATCH}")
        return 1
    skip = een_names()
    print("skipping EEN projects:", ", ".join(sorted(skip)) or "(none)")

    def ok(p: Path) -> bool:
        return p.is_file() and p.stat().st_size <= MAX_FILE and p.stem not in skip \
            and not p.name.endswith(".lock")

    def put(src: Path, rel: Path) -> None:
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for sub in ("projects", "memories", "tasks"):
        for p in sorted((REAL / sub).rglob("*")):
            if p.is_file() and p.stat().st_size <= MAX_FILE and p.stem not in skip \
                    and not p.name.endswith(".lock"):
                put(p, p.relative_to(REAL))
    for name in KAI_KEEP:
        src = REAL / "kai" / name
        if src.is_file() and src.stat().st_size <= MAX_FILE:
            put(src, Path("kai") / name)
        elif src.is_dir():
            for p in sorted(src.rglob("*")):
                if ok(p):
                    put(p, p.relative_to(REAL))
    for name in ("README.md", "inbox.md"):
        if (REAL / name).is_file():
            put(REAL / name, Path(name))
    # Chat log: only today's lines. The real log is never written.
    (target / "kai" / "room-chats").mkdir(parents=True, exist_ok=True)
    (target / "kai" / "builds").mkdir(parents=True, exist_ok=True)
    today_log = REAL / "kai" / "room-chats" / f"{date.today().isoformat()}.jsonl"
    if today_log.is_file():
        shutil.copy2(today_log, target / "kai" / "room-chats" / today_log.name)
    # Marker file: run_room.py refuses to run on a folder without it.
    h = target / "_harness"
    h.mkdir(exist_ok=True)
    (h / "COPY").write_text(json.dumps({"made": date.today().isoformat(),
                                        "skipped_een": sorted(skip)}))
    size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    nfiles = sum(1 for f in target.rglob("*") if f.is_file())
    print(f"copy ready: {target}\n{nfiles} files, {size / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
