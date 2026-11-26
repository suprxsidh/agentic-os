import json
import stat
from pathlib import Path

import pytest

from agentic_os import cli, hands, hands_tools, mac_apps, meeting

FIXTURE = Path(__file__).parent / "fixtures" / "arc_sidebar_synthetic.json"


def reply(*steps, say="", heard=None):
    n = sum(1 for t, _ in steps if t != "none") if heard is None else heard
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": say,
                       "actions_heard": n})


OPEN = reply(("open_app", {"name": "Sonora"}))
NONE = reply(("none", {}))
NONE_HEARD = reply(("none", {}), heard=1)  # heard an action, found no tool: that one escalates


@pytest.fixture
def env(tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    tn = stub / "terminal-notifier"
    tn.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/banner.log"\n')
    tn.chmod(tn.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setattr(hands, "VERIFY", {})  # effect checks are tested in test_hands_verify.py
    monkeypatch.delenv("HANDS_FAST", raising=False)
    monkeypatch.delenv("HANDS_SMART", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    # no test may reach a real tool: fakes either record or fail loudly
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(hands_tools._launcher, "wezterm_launch", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    opened = []
    import subprocess

    def fake_open(argv, timeout=10):
        assert argv[:2] == ["open", "-a"], f"real tool call attempted: {argv!r}"
        opened.append(argv[2])
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(hands_tools, "RUNNER", fake_open)
    monkeypatch.setenv("HANDS_ARC_SIDEBAR", str(FIXTURE))
    monkeypatch.setenv("HANDS_PROJECT_ROOTS", str(tmp_path / "proj"))
    return tmp_path


def banner_log(tmp):
    p = tmp / "banner.log"
    return p.read_text() if p.exists() else ""


def test_valid_reply(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    assert hands.run("open sonora") == 0
    assert "Sonora" in capsys.readouterr().out


def test_parse_valid_and_say():
    r = hands.parse_reply(reply(("transport", {"action": "volume", "value": 40}), say="ok"))
    assert r["say"] == "ok" and r["steps"][0]["tool"] == "transport"


@pytest.mark.parametrize("raw,msg", [
    ("not json", "not valid JSON"),
    ("[1]", "JSON object"),
    (reply(("launch_rocket", {})), "unknown tool"),
    (reply(("open_app", {})), "missing"),
    (reply(("open_app", {"name": "x", "extra": 1})), "unexpected"),
    (reply(("play", {"query": "x", "type": "podcast"})), "must be one of"),
    (reply(*[("none", {})] * 6), "at most 5"),
])
def test_parse_rejects(raw, msg):
    with pytest.raises(hands.HandsError, match=msg):
        hands.parse_reply(raw)


def test_bad_json_fails_with_line_and_banner(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", "garbage")
    assert hands.run("do a thing") == 0  # ends on a question, never "could not decide"
    out = capsys.readouterr().out.strip()
    assert out == "I did not get that. Can you say it again?"
    assert out in banner_log(env)


def test_escalates_fast_to_smart(env, monkeypatch, capsys):
    calls = []
    monkeypatch.setenv("HANDS_FAST", "f-tier")
    monkeypatch.setenv("HANDS_SMART", "s-tier")
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"f-tier": NONE_HEARD, "s-tier": OPEN}))
    orig = hands.model_call
    monkeypatch.setattr(hands, "model_call", lambda t, s, u: calls.append(t) or orig(t, s, u))
    assert hands.run("open sonora") == 0
    assert calls == ["f-tier", "s-tier"]


def test_escalates_on_bad_json_and_too_many_steps(env, monkeypatch):
    many = reply(*[("open_app", {"name": "a"})] * 3)
    for fast in ("garbage", many):
        monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": fast, "smart": OPEN}))
        assert hands.run("x") == 0


def test_no_escalation_when_fast_ok(env, monkeypatch):
    calls = []
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    monkeypatch.setattr(hands, "model_call", lambda t, s, u: calls.append(t) or OPEN)
    hands.run("open sonora")
    assert calls == ["cheap"]


def test_smart_none_says_it_did_not_understand(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", NONE)
    assert hands.run("blah") == 0
    out = capsys.readouterr().out
    assert "did not understand" in out and "blah" not in out


def test_pending_round_trip_and_expiry(env, monkeypatch):
    hands.set_pending("Save English as X?", now=1000)
    assert hands.take_pending(now=1030) == "Save English as X?"
    assert hands.take_pending(now=1031) is None  # taken once
    hands.set_pending("q", now=1000)
    assert hands.take_pending(now=1121) is None  # expired after 120 s
    hands.set_pending("q", now=1000)
    assert hands.take_pending(now=1120) == "q"  # still open at 120 s
    assert hands.PENDING_TTL_S == 120


def test_pending_reaches_model(env, monkeypatch):
    seen = []
    hands.set_pending("Save English as X?")
    monkeypatch.setattr(hands, "model_call", lambda t, s, u: seen.append(u) or OPEN)
    hands.run("yes")
    assert "Save English as X?" in seen[0] and "yes" in seen[0]


def test_ask_reply_sets_pending(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"steps": [], "say": "", "ask": "Which mail?"}))
    assert hands.run("open mail") == 0
    assert hands.take_pending() == "Which mail?"
    assert "Which mail?" in banner_log(env)


def test_alias_get_set(env):
    assert hands.get_alias("English") is None
    hands.set_alias("English", "spotify:playlist:abc")
    assert hands.get_alias("english") == "spotify:playlist:abc"
    assert hands.load_aliases() == {"english": "spotify:playlist:abc"}


def test_banner_text(env, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    hands.run("open sonora")
    log = banner_log(env)
    assert "Heard: open sonora. Did: " in log and "open_app" in log


def test_empty_text_no_model_call(env, capsys):
    assert hands.run("   ") == 1  # _real_model would fail the test
    assert "No speech heard" in capsys.readouterr().out


def test_provider_error_is_one_line(env, monkeypatch, capsys):
    def boom(*a):
        raise hands.ProviderError("down")
    monkeypatch.setattr(hands, "model_call", boom)
    monkeypatch.setattr(hands, "_offline", lambda: False)
    assert hands.run("x") == 1
    assert "Model failed" in capsys.readouterr().out


def test_provider_error_offline_says_no_internet(env, monkeypatch, capsys):
    def boom(*a):
        raise hands.ProviderError("down")
    monkeypatch.setattr(hands, "model_call", boom)
    monkeypatch.setattr(hands, "_offline", lambda: True)
    assert hands.run("x") == 1
    assert "No internet" in capsys.readouterr().out


def test_real_model_sets_short_claude_timeout(monkeypatch):
    class Chain:
        def __init__(self, cfg): pass
        def complete(self, *a): return "{}"
    monkeypatch.delenv("CLAUDE_CLI_TIMEOUT_S", raising=False)
    monkeypatch.setattr("agentic_os.providers.chain.ProviderChain", Chain)
    monkeypatch.setattr("agentic_os.providers.config.provider_chain_config", lambda: [])
    monkeypatch.setattr("agentic_os.config.load_env", lambda *a, **k: None)
    hands._real_model("cheap", "s", "u")
    assert hands.os.environ["CLAUDE_CLI_TIMEOUT_S"] == "20"
    hands.os.environ.pop("CLAUDE_CLI_TIMEOUT_S")


def test_cli_subcommand(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    assert cli.main(["hands", "open", "sonora"]) == 0
    assert "Sonora" in capsys.readouterr().out


# ---- block 1 review fixes ----
@pytest.mark.parametrize("tool,args", [
    ("open_app", {"name": 5}), ("open_app", {"name": None}), ("open_app", {"name": ["a"]}),
    ("web_search", {"query": "x", "normal": "yes"}), ("web_search", {"query": "x", "normal": 1}),
    ("transport", {"action": "volume", "value": True}), ("transport", {"action": "volume", "value": "40"}),
    ("transport", {"action": "volume", "value": 4.5}), ("play", {"query": 7}),
    ("arc_open", {"space": 1, "item": "mail"}),
])
def test_wrong_arg_types_rejected(tool, args):
    with pytest.raises(hands.HandsError, match="must be"):
        hands.parse_reply(reply((tool, args)))


@pytest.fixture
def spy(env, monkeypatch):
    calls = []
    orig = hands.model_call
    monkeypatch.setattr(hands, "model_call", lambda t, s, u: calls.append(t) or orig(t, s, u))
    return calls


def test_escalation_really_calls_smart(env, spy, monkeypatch, capsys):
    many = reply(*[("open_app", {"name": "a"})] * 3)
    for i, fast in enumerate(("garbage", many, NONE_HEARD)):
        spy.clear()
        monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": fast, "smart": OPEN}))
        assert hands.run("x", utterance_id=f"u{i}") == 0  # three separate utterances (same words inside 10 s would be one)
        assert spy == ["cheap", "smart"]
        assert "Did: open_app" in capsys.readouterr().out  # the smart reply ran


def test_smart_also_bad_exactly_two_calls(env, spy, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": "garbage", "smart": "also garbage"}))
    assert hands.run("x") == 0
    assert spy == ["cheap", "smart"]
    assert "Can you say it again?" in capsys.readouterr().out


def test_stub_bin_without_notifier_never_uses_real(env, monkeypatch, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("KAI_STUB_BIN", str(empty))
    seen = []
    monkeypatch.setattr(hands.shutil, "which", lambda name, path=None: seen.append(path) or (
        "/real/terminal-notifier" if path is None else None))
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("real notifier ran"))
    hands.banner("hi")
    assert seen == [str(empty)]


def test_pending_restored_when_model_raises(env, monkeypatch):
    hands.set_pending("Which mail?")
    monkeypatch.setattr(hands, "model_call", lambda *a: (_ for _ in ()).throw(hands.ProviderError("down")))
    assert hands.run("the first one") == 1
    assert hands.take_pending() == "Which mail?"


def test_pending_restored_on_bad_model_reply(env, monkeypatch):
    hands.set_pending("Which mail?")
    monkeypatch.setenv("HANDS_STUB_REPLY", "garbage")
    assert hands.run("the first one") == 0
    assert hands.take_pending() == "Which mail?"  # a garbled answer keeps his pending question


def test_pending_and_alias_writes_are_atomic(env, monkeypatch):
    from agentic_os import hands_store
    renames = []
    real = hands_store.os.replace
    monkeypatch.setattr(hands_store.os, "replace", lambda a, b: renames.append((str(a), str(b))) or real(a, b))
    hands.set_pending("q")
    hands.set_alias("a", "b")
    assert [Path(b).name for _, b in renames] == ["pending.json", "aliases.json"]
    assert all(a != b and a.endswith(".tmp") for a, b in renames)
    assert sorted(p.name for p in env.iterdir() if p.is_file() and "json" in p.name) == [
        "aliases.json", "pending.json"]  # no temp file left behind


def test_guard_blocks_real_calls(env):
    with pytest.raises(AssertionError, match="real tool call"):
        hands_tools._run(["osascript", "-e", "x"])
    with pytest.raises(AssertionError, match="real tool call"):
        hands_tools._launcher.wezterm_launch("/x")


# ---- block 3: --dry-run ----
def test_dry_run_prints_steps_and_executes_nothing(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    monkeypatch.setattr(hands, "banner", lambda t: pytest.fail("banner posted"))
    monkeypatch.setattr(mac_apps, "open_app", lambda n: pytest.fail("tool executed"))
    hands.set_pending("keep me", now=None)
    assert cli.main(["hands", "--dry-run", "open", "sonora"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["steps"] == [{"tool": "open_app", "args": {"name": "Sonora"}}]
    assert out["tier"] == "cheap" and isinstance(out["elapsed_s"], float)
    assert hands.take_pending() == "keep me"  # pending question untouched


def test_dry_run_reports_smart_tier(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": NONE_HEARD, "smart": OPEN}))
    assert hands.run_dry("open sonora") == 0
    assert json.loads(capsys.readouterr().out)["tier"] == "smart"


def test_dry_run_errors_are_one_line_no_banner(env, monkeypatch, capsys):
    monkeypatch.setattr(hands, "banner", lambda t: pytest.fail("banner posted"))
    monkeypatch.setenv("HANDS_STUB_REPLY", "garbage")
    assert hands.run_dry("do a thing") == 0
    assert json.loads(capsys.readouterr().out)["ask"] == "I did not get that. Can you say it again?"
    assert hands.run_dry("  ") == 1


# ---- actions_heard escalation and log ----
def log_lines(tmp):
    """Decision rows only (no "kind"). Result rows are read with result_rows()."""
    p = tmp / "hands_log.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [r for r in rows if r.get("kind") != "result"]


THREE = [("open_app", {"name": "Sonora"}), ("open_app", {"name": "Arc"})]  # two actions


def test_actions_heard_required_but_not_for_ask():
    bad = json.dumps({"steps": [], "say": ""})
    with pytest.raises(hands.HandsError, match="actions_heard"):
        hands.parse_reply(bad)
    for v in (True, "1", -1, 1.5, None):
        with pytest.raises(hands.HandsError, match="actions_heard"):
            hands.parse_reply(json.dumps({"steps": [], "say": "", "actions_heard": v}))
    assert hands.parse_reply(json.dumps({"steps": [], "ask": "Which?"}))["ask"] == "Which?"


def test_count_match_no_escalation(env, spy, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(*THREE))
    assert hands.run("x") == 0
    assert spy == ["cheap"]
    assert log_lines(env)[0] | {"ts": 0} == {
        "ts": 0, "text": "x", "escalated": False, "from_tier": "cheap", "to_tier": None,
        "reason": None, "cheap_steps": 2, "cheap_actions_heard": 2}


def test_count_mismatch_escalates_once_and_logs(env, spy, monkeypatch, capsys):
    short = reply(*THREE[:1], heard=2)  # heard 2 actions, gave 1 step
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": short, "smart": reply(*THREE)}))
    assert hands.run("open sonora and arc") == 0
    assert spy == ["cheap", "smart"]
    assert "Arc" in capsys.readouterr().out
    (line,) = log_lines(env)
    assert line["escalated"] is True and line["reason"] == "count_mismatch"
    assert (line["from_tier"], line["to_tier"]) == ("cheap", "smart")
    assert (line["cheap_steps"], line["cheap_actions_heard"]) == (1, 2)
    assert line["text"] == "open sonora and arc" and "ts" in line


def test_smart_also_mismatched_no_third_call(env, spy, monkeypatch):
    bad = reply(*THREE[:1], heard=2)
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": bad, "smart": bad}))
    assert hands.run("x") == 0  # smart is trusted: its steps run
    assert spy == ["cheap", "smart"]
    assert len(log_lines(env)) == 1


@pytest.mark.parametrize("fast,reason", [
    ("garbage", "bad_json"), (NONE_HEARD, "none"),
    (reply(*[("open_app", {"name": "a"})] * 3), "too_many_steps")])
def test_log_reasons(env, spy, monkeypatch, fast, reason):
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": fast, "smart": OPEN}))
    hands.run("x")
    assert log_lines(env)[0]["reason"] == reason


def test_log_path_override_and_default(env, monkeypatch, tmp_path):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    other = tmp_path / "sub" / "other.jsonl"
    monkeypatch.setenv("HANDS_LOG", str(other))
    hands.run("x")
    assert other.exists() and not (tmp_path / "hands_log.jsonl").exists()
    monkeypatch.delenv("HANDS_LOG")
    hands.run("y")
    assert (tmp_path / "brain" / "kai" / "hands_log.jsonl").exists()


def test_filler_with_no_action_heard_does_not_escalate(env, spy, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"cheap": NONE, "smart": OPEN}))
    assert hands.run("uh") == 0
    assert spy == ["cheap"]  # one cheap call, no second call on the smart tier
