from pathlib import Path

from agentic_os.persona import DEFAULT_PERSONA, load_persona


def test_missing_file_returns_empty(tmp_path):
    assert load_persona(tmp_path) == ""


def test_reads_and_strips(tmp_path):
    kai = tmp_path / "kai"
    kai.mkdir()
    (kai / "persona.md").write_text("\n# Kai\nYou are Kai.\n\n")
    assert load_persona(tmp_path) == "# Kai\nYou are Kai."


def test_default_persona_is_nonempty():
    assert "kai" in DEFAULT_PERSONA.lower()
