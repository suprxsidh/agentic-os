"""Proof that no test can reach the real brain, card store or phone state."""
import os
from pathlib import Path

import pytest

from agentic_os import builds, config, phone_link

REAL_BRAIN = Path(os.path.realpath(Path.home() / "brain"))
REAL_STATE = Path(os.path.realpath(Path.home() / ".config" / "agentic-os"))


def test_brain_and_state_are_under_tmp(tmp_path):
    assert tmp_path in config.brain_root().parents
    assert tmp_path in config.state_dir().parents
    assert tmp_path in phone_link.phone_dir().parents
    assert tmp_path in phone_link.log_path().parents


def test_write_to_real_brain_raises():
    for call in (lambda: (REAL_BRAIN / "kai" / "zz_guard.txt").write_text("x"),
                 lambda: open(REAL_BRAIN / "zz_guard.txt", "w"),
                 lambda: os.open(REAL_STATE / "zz_guard", os.O_WRONLY | os.O_CREAT),
                 lambda: os.replace(REAL_BRAIN / "a", REAL_BRAIN / "b")):
        with pytest.raises(AssertionError, match="real state"):
            call()
    assert not (REAL_BRAIN / "kai" / "zz_guard.txt").exists()


def test_reads_of_real_brain_are_not_blocked():
    if (REAL_BRAIN / "CLAUDE.md").exists():
        (REAL_BRAIN / "CLAUDE.md").read_text()


def test_send_build_cards_uses_the_tmp_card_store(tmp_path, monkeypatch):
    builds.propose_job(config.brain_root(), "proj", "add dark mode", builds.CARD_PLAN, "2026-11-26T10:00:00")
    sent = []
    monkeypatch.setattr(phone_link, "send", lambda m, ttl=0, **k: sent.append(m))
    real_cards = REAL_BRAIN / "kai" / "builds" / "cards.json"
    before = real_cards.stat().st_mtime_ns if real_cards.exists() else None
    assert phone_link.send_build_cards() == 1
    assert len(sent) == 1
    assert (config.brain_root() / "kai" / "builds" / "cards.json").exists()
    assert (real_cards.stat().st_mtime_ns if real_cards.exists() else None) == before
    assert tmp_path in builds._cards_file(config.brain_root()).parents


@pytest.mark.real_brain_readonly
def test_readonly_marker_keeps_the_real_brain_path_but_still_blocks_writes():
    assert config.brain_root().resolve() == REAL_BRAIN or "AGENTIC_BRAIN" in os.environ
    with pytest.raises(AssertionError, match="real state"):
        (config.brain_root() / "zz_guard.txt").write_text("x")
