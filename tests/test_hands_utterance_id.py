"""Step 5 plumbing: the real message id reaches hands.run, so a retried delivery runs once."""
import subprocess

from agentic_os import cli, hands, phone_link


def test_cli_passes_id_flag(monkeypatch):
    seen = []
    monkeypatch.setattr(hands, "run", lambda text, utterance_id=None: seen.append((text, utterance_id)) or 0)
    monkeypatch.delenv("HANDS_UTTERANCE_ID", raising=False)
    assert cli.main(["hands", "--id", "dict-42", "--", "open arc"]) == 0
    assert seen == [("open arc", "dict-42")]


def test_cli_reads_id_from_env_and_defaults_to_none(monkeypatch):
    seen = []
    monkeypatch.setattr(hands, "run", lambda text, utterance_id=None: seen.append(utterance_id) or 0)
    monkeypatch.setenv("HANDS_UTTERANCE_ID", "phone-7")
    cli.main(["hands", "--", "x"])
    monkeypatch.delenv("HANDS_UTTERANCE_ID")
    cli.main(["hands", "--", "x"])
    assert seen == ["phone-7", None]


def test_phone_command_id_is_the_message_seq(monkeypatch):
    envs = []
    monkeypatch.setattr(phone_link.subprocess, "run", lambda argv, **kw: envs.append(kw["env"]) or
                        subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr=""))
    monkeypatch.delenv("HANDS_UTTERANCE_ID", raising=False)
    phone_link.run_command_full("x")  # outside a drain: no id, hands falls back to the hash
    phone_link._CURRENT.seq = 12
    try:
        phone_link.run_command_full("x")
    finally:
        phone_link._CURRENT.seq = None
    assert "HANDS_UTTERANCE_ID" not in envs[0]
    assert envs[1]["HANDS_UTTERANCE_ID"] == "phone-12" and envs[1]["HANDS_SOURCE"] == "phone"
