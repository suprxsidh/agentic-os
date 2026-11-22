"""Speech to text alternatives: phone -> phone_link -> cli -> hands prompt. Old paths stay unchanged."""
import json
import subprocess

from agentic_os import cli, hands, phone_link


def _capture(monkeypatch, reply='{"steps":[],"say":"","actions_heard":0,"filler":[]}'):
    seen = {}

    def fake(tier, system, user):
        seen.setdefault("system", system)
        return reply
    monkeypatch.setattr(hands, "model_call", fake)
    monkeypatch.setattr(hands, "build_context", lambda: {"now": "x"})
    return seen


def test_alts_reach_prompt_data(monkeypatch):
    seen = _capture(monkeypatch)
    monkeypatch.setattr(hands, "_ALTS", ["mute and pause the music"])
    hands.decide("mutant pasta music", None)
    assert '"heard_alternatives": ["mute and pause the music"]' in seen["system"]
    assert "other hearings of the same audio" in hands.RULES


def test_missing_alts_changes_nothing(monkeypatch):
    seen = _capture(monkeypatch)
    monkeypatch.setattr(hands, "_ALTS", [])
    hands.decide("pause", None)
    assert '"heard_alternatives":' not in seen["system"]


def test_clean_alts():
    assert hands.clean_alts(["a b", "A B", "c", "", 5, "d"], "top") == ["a b", "c", "d"]
    assert hands.clean_alts(["top", "x"], "Top") == ["x"]
    assert hands.clean_alts("junk") == [] and hands.clean_alts(None) == []
    assert len(hands.clean_alts([str(i) for i in range(20)])) == 5


def test_private_row_logs_count_not_text(monkeypatch):
    monkeypatch.setattr(hands, "_ALTS", ["secret words one", "secret words two"])
    steps = [{"tool": "whatsapp_send", "args": {"contact": "Sam", "text": "hi"}}]
    row = hands._private({"text": "tell sam hi"}, steps)
    assert row["alts_n"] == 2 and "secret" not in json.dumps(row) and row["text"] == hands._WA_REDACTED
    assert "alts_n" not in hands._private({"text": "pause"}, [{"tool": "transport", "args": {}}])


def test_cli_passes_alts_flag_and_env(monkeypatch):
    seen = []
    monkeypatch.setattr(hands, "run", lambda text, utterance_id=None, alts=None: seen.append(alts) or 0)
    monkeypatch.delenv("HANDS_ALTS", raising=False)
    cli.main(["hands", "--alts", '["a","b"]', "--", "x"])
    monkeypatch.setenv("HANDS_ALTS", '["c"]')
    cli.main(["hands", "--", "x"])
    monkeypatch.setenv("HANDS_ALTS", "not json")
    cli.main(["hands", "--", "x"])
    assert seen == [["a", "b"], ["c"], None] or seen == [["a", "b"], ["c"]]


def test_phone_link_sets_env_only_with_alts(monkeypatch):
    envs = []
    monkeypatch.setattr(phone_link.subprocess, "run", lambda argv, **kw: envs.append(kw["env"]) or
                        subprocess.CompletedProcess(argv, 0, stdout="ok\n", stderr=""))
    monkeypatch.delenv("HANDS_ALTS", raising=False)
    phone_link.run_command_full("x")
    phone_link.run_command_full("x", ["y", "z"])
    assert "HANDS_ALTS" not in envs[0] and json.loads(envs[1]["HANDS_ALTS"]) == ["y", "z"]
