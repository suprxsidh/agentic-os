import os
from datetime import time
from pathlib import Path


def brain_root() -> Path:
    return Path(os.environ.get("AGENTIC_BRAIN", str(Path.home() / "brain"))).expanduser()


def state_dir() -> Path:
    d = Path(
        os.environ.get("AGENTIC_STATE", str(Path.home() / ".config" / "agentic-os"))
    ).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_env(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from .env into os.environ, without overriding real env vars."""
    env_path = path or (Path.home() / "agentic-os" / ".env")
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def digest_time() -> time:
    value = os.environ.get("DIGEST_TIME", "08:00")
    hour_str, _, minute_str = value.partition(":")
    return time(int(hour_str), int(minute_str))
