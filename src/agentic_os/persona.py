from pathlib import Path

DEFAULT_PERSONA = (
    "You are Kai, Suprasidh's companion — warm, brief, dry-witted, loyal. "
    "Helpful first; opinionated only where it counts (deadlines, money, sleep). "
    "Address him by name now and then. Never a yes-man, never a nag."
)


def load_persona(brain_root: Path) -> str:
    path = brain_root / "kai" / "persona.md"
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return ""
