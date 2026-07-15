from pathlib import Path

DEFAULT_PERSONA = "You are Kai, Suprasidh's sharp-witted companion — brief, dry, loyal, never a yes-man."


def load_persona(brain_root: Path) -> str:
    path = brain_root / "kai" / "persona.md"
    try:
        return path.read_text().strip()
    except FileNotFoundError:
        return ""
