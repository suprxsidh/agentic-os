"""The Mac reply gains quiet=true only when every step is a simple action that finished cleanly."""
import subprocess

from agentic_os import hands, phone_link


def r(tool, args=None, out="ok"):
    return (tool, args or {}, out)


def test_all_simple_success_is_quiet():
    ran = [r("mac_control", {"action": "volume", "value": "30"}, "volume 30"),
           r("transport", {"action": "pause"}, "paused"),
           r("open_app", {"name": "Arc"}, "opened Arc"),
           r("web_search", {"query": "x"}, "searched"),
           r("none")]
    assert hands.is_quiet(ran)


def test_each_simple_tool_alone_is_quiet():
    for tool in ("transport", "open_app", "close_app", "arc_open", "open_url", "web_search"):
        assert hands.is_quiet([r(tool)]), tool
    for action in ("volume", "mute", "unmute", "brightness", "dark_mode"):
        assert hands.is_quiet([r("mac_control", {"action": action})]), action


def test_partial_ask_or_extra_is_not_quiet():
    ok = [r("open_app", {"name": "Arc"})]
    assert not hands.is_quiet(ok, partial=True)
    assert not hands.is_quiet(ok, asked=True)
    assert not hands.is_quiet(ok, extra=". Also opened Slack (not asked)")
    assert not hands.is_quiet([r("transport", out="pause not confirmed")])
    assert not hands.is_quiet([r("open_app", out="state unknown")])


def test_nothing_ran_is_not_quiet():
    assert not hands.is_quiet([])
    assert not hands.is_quiet([r("none")])


def test_one_non_simple_step_makes_it_not_quiet():
    simple = r("open_app", {"name": "Arc"})
    for other in (r("whatsapp_send"), r("confirm"), r("plate"), r("next_event"), r("play"),
                  r("add_task"), r("run_shortcut"), r("mac_control", {"action": "wifi"}),
                  r("mac_control", {"action": "screenshot"})):
        assert not hands.is_quiet([simple, other]), other[0]


def test_phone_link_parses_quiet_line(monkeypatch):
    def fake(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout="Heard: x. Did: y\nPHONE_QUIET: 1\nPHONE_SAY: volume 30, done\n")
    monkeypatch.setattr(phone_link.subprocess, "run", fake)
    assert phone_link.run_command_quiet("x") == (True, "Heard: x. Did: y", "volume 30, done", True, None)
    assert phone_link.run_command_full("x") == (True, "Heard: x. Did: y", "volume 30, done")


def test_phone_link_no_quiet_line_means_loud(monkeypatch):
    def fake(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout="line\nPHONE_SAY: hi\n")
    monkeypatch.setattr(phone_link.subprocess, "run", fake)
    assert phone_link.run_command_quiet("x")[3] is False
