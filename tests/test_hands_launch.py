"""Step 3 of docs/superpowers/specs/2026-11-20-kai-generic-fixes.md: no unasked app launches.

Interfaces these tests expect:
- hands.MAY_LAUNCH: dict, one key per REGISTRY tool. Value: a tuple of app names, "*" (any app), or a
  callable(args) -> tuple of app names.
- hands.RUNNING_APPS: callable() -> set[str] | None (None = cannot tell). Default: hands_tools.running_apps.
- hands_tools.running_apps(): reads `lsappinfo list` through RUNNER, returns the Foreground app names.
- run() reads running apps before the first step and after each step. A new app outside the step's
  may_launch is logged in the result row as "unexpected_launch": [names], named in the reply, never quit.
- transport never launches Sonora: with Sonora closed every action goes to hands_media first, then
  says "Sonora is not running". Only play launches it.
"""
import json
import subprocess

import pytest

from agentic_os import hands, hands_media, hands_tools as ht, mac_apps


def reply(*steps):
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": "",
                       "actions_heard": sum(1 for t, _ in steps if t != "none")})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("HANDS_PREFS", str(tmp_path / "no_prefs.json"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))

    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(ht, "RUNNER", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("subprocess in hands"))
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: None)
    monkeypatch.setattr(hands, "VERIFY", {}, raising=False)
    notices = []
    monkeypatch.setattr(hands, "banner", lambda text, *a, **k: notices.append(text))
    state = {"running": {"Arc", "Finder"}, "reads": 0, "quit": []}

    def read():
        state["reads"] += 1
        return set(state["running"])
    monkeypatch.setattr(hands, "RUNNING_APPS", read)

    def plate(args):  # a step that quietly starts Safari, like a tool with a side effect
        state["running"].add("Safari")
        return "3 tasks"
    monkeypatch.setitem(hands.REGISTRY, "plate", ({}, plate))
    state.update(tmp=tmp_path, notices=notices)
    return state


def rows(env):
    p = env["tmp"] / "hands_log.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def result(env):
    return [r for r in rows(env) if r.get("kind") == "result"][-1]


def test_unasked_launch_is_logged_and_named(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    assert hands.run("what is on my plate") == 0
    assert result(env)["unexpected_launch"] == ["Safari"]
    assert "Safari" in capsys.readouterr().out
    assert any("Safari" in n for n in env["notices"])
    assert "Safari" in env["running"]  # never quit by Kai


def test_phone_reply_names_the_unasked_app(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("what is on my plate")
    spoken = [x for x in capsys.readouterr().out.splitlines() if x.startswith("PHONE_SAY:")]
    assert "Safari" in spoken[-1]


def test_allowed_launch_is_not_flagged(env, monkeypatch):
    monkeypatch.setitem(hands.MAY_LAUNCH, "plate", ("safari",))  # case does not matter
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("x")
    assert "unexpected_launch" not in result(env)


def test_callable_may_launch_gets_the_args(env, monkeypatch):
    seen = []
    monkeypatch.setitem(hands.MAY_LAUNCH, "plate", lambda args: seen.append(args) or ("Safari",))
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("x")
    assert seen == [{}] and "unexpected_launch" not in result(env)


def test_any_app_marker_allows_everything(env, monkeypatch):
    monkeypatch.setitem(hands.MAY_LAUNCH, "plate", "*")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("x")
    assert "unexpected_launch" not in result(env)


def test_app_already_running_is_not_new(env, monkeypatch):
    env["running"].add("Safari")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("x")
    assert "unexpected_launch" not in result(env)


def test_one_read_before_and_one_after_each_step(env, monkeypatch):
    monkeypatch.setitem(hands.MAY_LAUNCH, "plate", "*")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {}), ("plate", {}), ("none", {})))
    hands.run("x")
    assert env["reads"] == 4


def test_launch_is_blamed_on_the_step_that_did_it(env, monkeypatch):
    monkeypatch.setitem(hands.MAY_LAUNCH, "open_app", lambda a: (a["name"],))
    monkeypatch.setitem(hands.REGISTRY, "open_app", (hands.REGISTRY["open_app"][0],
                                                      lambda a: env["running"].add(a["name"]) or "opened"))
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("open_app", {"name": "Sonora"}), ("plate", {})))
    hands.run("x")
    assert result(env)["unexpected_launch"] == ["Safari"]


def test_unreadable_app_list_changes_nothing(env, monkeypatch):
    monkeypatch.setattr(hands, "RUNNING_APPS", lambda: None)
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    assert hands.run("x") == 0
    assert "unexpected_launch" not in result(env)


def test_app_list_error_never_breaks_the_command(env, monkeypatch):
    def boom():
        raise RuntimeError("lsappinfo gone")
    monkeypatch.setattr(hands, "RUNNING_APPS", boom)
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    assert hands.run("x") == 0


def test_every_tool_declares_may_launch():
    assert set(hands.MAY_LAUNCH) == set(hands.REGISTRY)
    assert hands.MAY_LAUNCH["transport"] == ()  # transport never launches anything
    assert hands.MAY_LAUNCH["play"] == ("Sonora",)
    assert hands.MAY_LAUNCH["open_app"]({"name": "Notes"}) == ("Notes",)


# ---- the real app-list reader ----
LSAPPINFO = ''' 1) "loginwindow" ASN:0x0-0x1001:
    pid = 411 token=[sess=1 pid=411] type="UIElement" flavor=3
 2) "Arc" ASN:0x0-0x2002:
    pid = 500 token=[sess=1 pid=500] type="Foreground" flavor=3
 3) "universalaccessd" ASN:0x0-0xb00b:
    pid = 626 token=[sess=1 pid=626] !signalled type="BackgroundOnly" flavor=3
 5) "\u200eWhatsApp" ASN:0x0-0x5005:
    pid = 701 token=[sess=1 pid=701] type="Foreground" flavor=3
 4) "Antigravity IDE" ASN:0x0-0x4004:
    bundleID="com.x.ide"
    pid = 700 token=[sess=1 pid=700] type="Foreground" flavor=3
'''


def test_running_apps_reads_foreground_names(monkeypatch):
    calls = []

    def run(argv, timeout=10):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, LSAPPINFO, "")
    monkeypatch.setattr(ht, "RUNNER", run)
    assert ht.running_apps() == {"Arc", "Antigravity IDE", "WhatsApp"}  # the invisible mark before WhatsApp is dropped
    assert calls == [["lsappinfo", "list"]]


def test_running_apps_none_when_it_cannot_tell(monkeypatch):
    monkeypatch.setattr(ht, "RUNNER", lambda argv, timeout=10: subprocess.CompletedProcess(argv, 1, "", "x"))
    assert ht.running_apps() is None

    def boom(argv, timeout=10):
        raise subprocess.TimeoutExpired(argv, timeout)
    monkeypatch.setattr(ht, "RUNNER", boom)
    assert ht.running_apps() is None


# ---- transport never launches Sonora ----
class R:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        assert len(self.calls) < 50, "runaway retry loop"
        return subprocess.CompletedProcess(argv, 1 if argv[1:3] == ["--json", "current"] else 0, "", "")


@pytest.fixture
def closed(monkeypatch):
    r = R()
    monkeypatch.setattr(ht, "RUNNER", r)
    monkeypatch.setenv("HANDS_SONORA_BIN", "/fake/sonora")
    monkeypatch.setattr(ht, "SLEEP", lambda s: None)
    monkeypatch.setattr(hands_media, "handle", lambda action, run: None)
    return r


@pytest.mark.parametrize("action", ["pause", "resume", "next", "prev", "restart"])
def test_closed_sonora_is_never_launched_by_transport(closed, action):
    out = ht.transport({"action": action})
    assert "Sonora is not running" in out
    assert not [c for c in closed.calls if c[0] == "open"]
    assert closed.calls == [["/fake/sonora", "--json", "current"]]


@pytest.mark.parametrize("action", ["resume", "next", "prev", "restart"])
def test_closed_sonora_hands_every_action_to_media_first(closed, monkeypatch, action):
    seen = []
    monkeypatch.setattr(hands_media, "handle", lambda a, run: seen.append(a) or "did it in the browser")
    out = ht.transport({"action": action})
    assert out.startswith("did it in the browser")
    assert ("may only restart" in out) == (action == "prev")  # no seek on the media path: prev says so
    assert seen == [action]
    assert not [c for c in closed.calls if c[0] == "open"]


def test_closed_sonora_volume_value_still_sets_mac_volume(closed, monkeypatch):
    from agentic_os import hands_mac
    monkeypatch.setattr(hands_mac, "RUNNER", closed)
    out = ht.transport({"action": "volume", "value": 40})
    assert any(c[0] == "osascript" and "set volume output volume 40\n" in c[2] for c in closed.calls)
    assert "Mac volume" in out and not [c for c in closed.calls if c[0] == "open"]


def test_play_is_the_only_one_that_launches_sonora(monkeypatch):
    launched = []
    monkeypatch.setattr(ht, "ensure_sonora", lambda: launched.append(1))
    monkeypatch.setattr(ht, "_sonora_do", lambda *a: "")
    ht.play({"query": "closer"})
    assert launched == [1]


def test_closed_sonora_volume_sets_mac_volume_and_never_launches(closed, monkeypatch):
    from agentic_os import hands_mac
    monkeypatch.setattr(hands_mac, "mac_control", lambda a: "volume 40 (40 to 40)")
    out = ht.transport({"action": "volume", "value": 40})
    assert "Mac volume" in out
    assert not [c for c in closed.calls if c[0] == "open"]
