"""Fixes from the human-style test: relative volume, replay, held outward Claude requests."""
import subprocess

import pytest

from agentic_os import hands, hands_mac, hands_store, hands_tools as ht, hands_whatsapp as wa


class Run:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, "", "")


@pytest.fixture
def run(tmp_path, monkeypatch):
    r = Run()
    monkeypatch.setattr(ht, "RUNNER", r)
    monkeypatch.setattr(hands_mac, "RUNNER", r)
    monkeypatch.setattr(ht._launcher, "wezterm_launch", lambda *a: pytest.fail("real window"))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "p.json"))
    monkeypatch.setenv("HANDS_SONORA_BIN", "/fake/sonora")
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("HANDS_PROJECT_ROOTS", str(tmp_path / "proj"))
    (tmp_path / "proj" / "agentic-os").mkdir(parents=True)
    return r


@pytest.mark.parametrize("word,sign", [("up", "+"), ("down", "-")])
def test_mac_volume_up_down_is_one_notch(run, word, sign):
    assert hands_mac.mac_control({"action": "volume", "value": word}) == f"volume {word} 1"  # result now names the step count
    script = [c for c in run.calls if c[0] == "osascript"][0][2]
    assert f"old + ({sign.replace('+', '')}10)" in script and "set volume output volume v" in script


def test_mac_volume_number_still_works_and_junk_rejected(run):
    hands_mac.mac_control({"action": "volume", "value": "40"})
    with pytest.raises(hands.HandsError):
        hands_mac.mac_control({"action": "volume", "value": "sideways"})


def test_transport_restart_seeks_to_zero(run):
    assert ht.transport({"action": "restart"}) == "restarted"
    assert ["/fake/sonora", "seek", "0"] in run.calls


def test_restart_is_an_allowed_model_action():
    parsed = hands.parse_reply('{"steps":[{"tool":"transport","args":{"action":"restart"}}],"actions_heard":1}')
    assert parsed["steps"][0]["args"]["action"] == "restart"


def test_pushing_prompt_is_held_until_yes(run, monkeypatch):
    launched = []
    monkeypatch.setattr(ht, "_wezterm_spawn", lambda f, p: launched.append((f, p)) or True)
    with pytest.raises(hands.HandsError, match="Start Claude"):
        ht.claude_in_wezterm({"project": "agentic-os", "prompt": "Push agentic-os to GitHub."})
    assert launched == []
    assert wa.confirm({"answer": "no"}) == "Okay, nothing sent."
    assert launched == []  # no was said: still nothing


def test_yes_launches_the_held_request_once(run, monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(ht, "_wezterm_spawn", lambda f, p: launched.append((f, p)) or True)
    with pytest.raises(hands.HandsError):
        ht.claude_in_wezterm({"project": "agentic-os", "prompt": "push to github"})
    out = wa.confirm({"answer": "yes"})
    assert "claude in agentic-os" in out and launched == [(str(tmp_path / "proj" / "agentic-os"), "push to github")]
    assert wa.confirm({"answer": "yes"}) == "Okay, nothing sent."  # held request is gone
    assert len(launched) == 1


def test_no_prompt_launches_at_once_any_prompt_is_held(run, monkeypatch):
    launched = []
    monkeypatch.setattr(ht, "_wezterm_spawn", lambda f, p: launched.append(p) or True)
    ht.claude_in_wezterm({"project": "agentic-os", "prompt": ""})
    assert launched == [""]
    with pytest.raises(hands.HandsError, match="Start Claude"):
        ht.claude_in_wezterm({"project": "agentic-os", "prompt": "run the tests"})  # even a harmless prompt: one tap
    assert launched == [""]


def test_question_from_a_tool_is_not_shown_as_failure(run, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("HANDS_STUB_REPLY", hands_json())
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setattr(hands_tools_apps(), "_apps", lambda: ["Arc"])
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    monkeypatch.setattr(ht, "_wezterm_spawn", lambda f, p: pytest.fail("must wait for yes"))
    assert hands.run("start claude and push it") == 0
    assert "failed" not in capsys.readouterr().out


def hands_json():
    import json
    return json.dumps({"steps": [{"tool": "claude_in_wezterm", "args": {"project": "agentic-os",
                       "prompt": "push it to GitHub"}}], "say": "", "ask": "", "actions_heard": 1})


def hands_tools_apps():
    return hands.hands_tools
