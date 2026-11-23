import os
from datetime import time
from pathlib import Path


def brain_root() -> Path:
    return Path(os.environ.get("AGENTIC_BRAIN", str(Path.home() / "brain"))).expanduser()


def state_dir() -> Path:
    d = Path(
        os.environ.get("AGENTIC_STATE", str(Path.home() / ".config" / "agentic-os"))
    ).expanduser()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        d.chmod(0o700)  # an older dir may be 0755
    except OSError:
        pass
    return d


def write_state(path: Path, text: str) -> None:
    """Write a state file atomically with mode 0600. An older 0644 file is replaced, so it ends 0600."""
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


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
