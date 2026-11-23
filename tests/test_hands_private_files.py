"""hands_log.jsonl, hands_pending.json and hands_aliases.json are mode 0600, old files too."""
import os
import stat

from agentic_os import hands_store, hands_whatsapp, private_io


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def test_append_private_new_and_old_file(tmp_path):
    p = tmp_path / "a" / "log.jsonl"
    private_io.append_private(p, "x\n")
    assert mode(p) == 0o600
    old = tmp_path / "old.jsonl"
    old.write_text("old\n")
    os.chmod(old, 0o644)
    private_io.append_private(old, "new\n")
    assert mode(old) == 0o600
    assert old.read_text() == "old\nnew\n"


def test_write_private_replaces_loose_file(tmp_path):
    p = tmp_path / "s.json"
    p.write_text("{}")
    os.chmod(p, 0o644)
    private_io.write_private(p, "{}")
    assert mode(p) == 0o600
    assert not list(tmp_path.glob(".*.tmp"))


def test_pending_and_alias_files_are_0600(tmp_path, monkeypatch):
    pend, ali = tmp_path / "hands_pending.json", tmp_path / "hands_aliases.json"
    monkeypatch.setenv("HANDS_PENDING_FILE", str(pend))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(ali))
    hands_store.set_pending("send it?")
    hands_store.set_alias("mum", "Mother")
    assert mode(pend) == 0o600 and mode(ali) == 0o600


def test_hands_log_is_0600(tmp_path, monkeypatch):
    log = tmp_path / "hands_log.jsonl"
    log.write_text("")
    os.chmod(log, 0o644)
    monkeypatch.setenv("HANDS_LOG", str(log))
    hands_whatsapp._log("Bob", "hi")
    assert mode(log) == 0o600
