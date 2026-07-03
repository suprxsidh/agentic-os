import os
from pathlib import Path


def brain_root() -> Path:
    return Path(os.environ.get("AGENTIC_BRAIN", str(Path.home() / "brain"))).expanduser()


def state_dir() -> Path:
    d = Path(
        os.environ.get("AGENTIC_STATE", str(Path.home() / ".config" / "agentic-os"))
    ).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d
