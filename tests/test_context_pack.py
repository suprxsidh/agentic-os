from datetime import date

from agentic_os.brain import BrainStore
from agentic_os.context_pack import build_context_pack
from agentic_os.task_model import Task

TODAY = date(2026, 7, 4)


def test_context_pack_includes_plate_render(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=TODAY), "personal")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "What's on your plate" in pack
    assert "renew license" in pack


def test_context_pack_greps_matching_brain_notes(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("Remember: the wifi password is on the router sticker.\n")
    pack = build_context_pack(
        store, tmp_path, events=[], today=TODAY, message="what's the wifi password?"
    )
    assert "Relevant notes" in pack
    assert "wifi password" in pack


def test_context_pack_ignores_short_words_as_keywords(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("a a a the the\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="a the")
    assert "Relevant notes" not in pack


def test_context_pack_caps_grep_hits(tmp_path):
    store = BrainStore(tmp_path)
    lines = "\n".join(f"lunchbox item {i}" for i in range(25))
    (tmp_path / "notes.md").write_text(lines + "\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert pack.count("lunchbox item") == 20


def test_context_pack_skips_git_directory(tmp_path):
    store = BrainStore(tmp_path)
    git_dir = tmp_path / ".git" / "refs"
    git_dir.mkdir(parents=True)
    (git_dir / "weird.md").write_text("lunchbox secret\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert "Relevant notes" not in pack


def test_context_pack_survives_malformed_utf8_note(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("lunchbox item ok\n")
    (tmp_path / "bad.md").write_bytes(b"lunchbox garbled \xff\xfe bytes\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert "Relevant notes" in pack
    assert "lunchbox item ok" in pack


def test_context_pack_strips_punctuation_before_length_check(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("yes this is on my mind\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="yes!")
    assert "Relevant notes" not in pack
