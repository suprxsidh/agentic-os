"""Kai stage 1, Part 2 ("finish checks"), written from the spec only.

Rule: never claim an effect without evidence; a verifier never gives a false failure.
All outside commands are stubbed: hands_tools.RUNNER/SLEEP, hands_mac.RUNNER, wa.RUNNER/SLEEP/CLOCK.
"""
import json
import subprocess

import pytest

from agentic_os import hands, hands_mac, hands_media, hands_tools as ht, hands_verify, mac_apps
from agentic_os import hands_whatsapp as wa

PLAYING = 'pid 647(Arc): [0x1] 00:04:58 NoIdleSleepAssertion named: "Playing audio"\n'
YT = "https://www.youtube.com/watch?v=abc\n"


def reply(*steps, say="", heard=None):
    n = sum(1 for t, _ in steps if t != "none") if heard is None else heard
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": say, "actions_heard": n})


# ---------- fake Mac for media + transport ----------
class Mac:
    """Fake runner. `js`: list of tab-read answers, one per read (the last repeats); None = unreadable.
    `sonora`: None = closed, else the stdout of `sonora --json current`."""

    def __init__(self, assertions="", arc=None, js=None, sonora=None):
        self.calls, self.assertions, self.arc, self.js, self.sonora = [], assertions, arc, js, sonora
        self.reads = 0

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        out, rc = "", 0
        if argv[:1] == ["/fake/sonora"]:
            if self.sonora is None:
                rc = 1
            elif argv[1:] == ["--json", "current"]:
                out = self.sonora
        elif argv[:1] == ["pmset"]:
            out = self.assertions
        elif argv[:2] == ["pgrep", "-x"]:
            rc = 0 if self.arc is not None else 1
        elif argv[0] == "osascript" and "get URL of every tab" in argv[2]:
            out = self.arc or ""
        elif argv[0] == "osascript" and "execute t javascript" in argv[2]:
            if self.js is None:
                rc = 1
            else:
                out = self.js[min(self.reads, len(self.js) - 1)]
                self.reads += 1
        return subprocess.CompletedProcess(argv, rc, out, "")

    def keys(self):
        return [c for c in self.calls if c[0] == "osascript" and c[1:2] == ["-l"]]

    def acts(self):
        return [c for c in self.calls if c[0] == "osascript" and "execute (tab" in c[2]]

    def sonora_cmds(self):
        return [c[1:] for c in self.calls if c[:1] == ["/fake/sonora"] and c[1:] != ["--json", "current"]]


@pytest.fixture
def mac(monkeypatch, tmp_path):
    monkeypatch.setenv("HANDS_SONORA_BIN", "/fake/sonora")
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "p.json"))
    t = [0.0]
    monkeypatch.setattr(ht, "SLEEP", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setattr(ht, "CLOCK", lambda: t[0])

    def no_real_mac(*a, **k):
        raise AssertionError(f"real hands_mac call: {a!r}")
    monkeypatch.setattr(hands_mac, "RUNNER", no_real_mac)

    def make(**kw):
        m = Mac(**kw)
        monkeypatch.setattr(ht, "RUNNER", m)
        return m
    return make


# ---------- 1. media key: say only what the read-back shows ----------
def test_key_pause_says_paused_when_the_state_flips(mac):
    m = mac(assertions=PLAYING, arc="x", js=["", "1,1,paused\n"])  # unreadable-as-tabs before, paused after
    out = ht.transport({"action": "pause"})
    assert len(m.keys()) == 1 and "paused" in out and "still" not in out and "unknown" not in out


def test_key_pause_with_state_unchanged_says_still(mac):
    m = mac(assertions=PLAYING, arc="x", js=["", "1,1,playing\n"])
    out = ht.transport({"action": "pause"})
    assert len(m.keys()) == 1 and "still" in out.lower() and "playing" in out


def test_key_resume_says_playing_when_the_state_flips(mac):
    m = mac(arc=YT, js=["", "1,1,playing\n"])
    out = ht.transport({"action": "resume"})
    assert len(m.keys()) == 1 and "playing" in out and "still" not in out and "unknown" not in out


def test_key_resume_with_state_unchanged_says_still(mac):
    m = mac(arc=YT, js=["", "1,1,paused\n"])
    out = ht.transport({"action": "resume"})
    assert "still" in out.lower() and "paused" in out


@pytest.mark.parametrize("action,kw", [("pause", {"assertions": PLAYING, "arc": "x"}), ("resume", {"arc": YT})])
def test_key_with_unreadable_tabs_says_state_unknown_never_paused(mac, action, kw):
    m = mac(js=None, **kw)  # Arc refuses the script: tabs can never be read
    out = ht.transport({"action": action})
    assert len(m.keys()) == 1
    assert "state unknown" in out
    assert "paused" not in out and "playing the" not in out


def test_page_pause_with_unreadable_state_after_says_unknown(mac):
    m = mac(arc="x", js=["1,1,playing\n", None])  # readable before; the read after fails
    # a None list item is not valid for the fake: emulate by flipping to an unreadable answer
    m.js = ["1,1,playing\n", "garbage\n"]
    out = ht.transport({"action": "pause"})
    assert "paused" not in out.replace("pressed", "")


# ---------- 2. transport picks what is playing ----------
def sonora_json(state):
    return json.dumps({"state": state} if state else {})


def test_silent_sonora_with_playing_browser_video_acts_on_the_browser(mac):
    m = mac(sonora=sonora_json("paused"), arc="x", js=["1,1,playing\n", "1,1,playing\n", "1,1,paused\n"])  # check, act, read back
    out = ht.transport({"action": "pause"})
    assert m.sonora_cmds() == []
    assert len(m.acts()) == 1 and ".pause()" in m.acts()[0][2]
    assert "paused" in out


def test_playing_sonora_stays_on_sonora_even_if_a_tab_plays(mac):
    m = mac(sonora=sonora_json("playing"), arc="x", js=["1,1,playing\n"])
    ht.transport({"action": "pause"})
    assert ["pause"] in m.sonora_cmds() and m.acts() == [] and m.keys() == []


def test_unknown_sonora_state_stays_on_sonora(mac):
    m = mac(sonora=sonora_json(None), arc="x", js=["1,1,playing\n"])
    ht.transport({"action": "pause"})
    assert ["pause"] in m.sonora_cmds() and m.acts() == [] and m.keys() == []


def test_silent_sonora_and_no_browser_video_stays_on_sonora(mac):
    m = mac(sonora=sonora_json("paused"), arc=None)
    assert ht.transport({"action": "resume"}) == "resumed"
    assert ["play"] in m.sonora_cmds()


def test_closed_sonora_volume_never_launches_sonora(mac, monkeypatch):
    m = mac(sonora=None)
    seen = []
    monkeypatch.setattr(hands_mac, "mac_control", lambda a: seen.append(a) or "volume set")
    out = ht.transport({"action": "volume", "value": 40})
    assert "Sonora is closed" in out and seen
    assert not [c for c in m.calls if c[0] == "open"] and m.sonora_cmds() == []


# ---------- 3. WhatsApp: send is confirmed by the message list ----------
PAYLOAD = {"number": "+91 90000 00000", "text": "test body", "name": "Test Person"}


class WaFake:
    def __init__(self):
        self.calls, self.now = [], 0.0

    def run(self, argv, timeout=10):
        self.calls.append(list(argv))
        out = "WhatsApp\n" if argv[0] == "osascript" and "frontmost" in argv[2] else ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    def sleep(self, s):
        self.now += s

    def clock(self):
        return self.now


@pytest.fixture
def wafake(monkeypatch, tmp_path):
    f = WaFake()
    monkeypatch.setattr(wa, "RUNNER", f.run)
    monkeypatch.setattr(wa, "SLEEP", f.sleep)
    monkeypatch.setattr(wa, "CLOCK", f.clock)
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    return f


def test_wa_list_confirms_says_sent(wafake, monkeypatch):
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: True)
    assert wa._send(PAYLOAD).startswith("Sent to")


def test_wa_list_says_not_there_is_a_failure(wafake, monkeypatch):
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: False)
    out = wa._send(PAYLOAD)
    assert "did not send" in out and not out.startswith("Sent")


def test_wa_unreadable_list_says_not_confirmed_never_sent(wafake, monkeypatch):
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: None)
    out = wa._send(PAYLOAD)
    assert "not confirmed" in out and "Sent" not in out


# ---------- hands.run fixture ----------
@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.delenv("HANDS_FAST", raising=False)
    monkeypatch.delenv("HANDS_SMART", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))

    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(ht, "RUNNER", no_real)
    monkeypatch.setattr(ht._launcher, "wezterm_launch", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("subprocess in hands"))
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: None)
    monkeypatch.setattr(hands, "VERIFY", {}, raising=False)
    notices = []
    monkeypatch.setattr(hands, "banner", lambda text, *a, **k: notices.append(text))
    return {"tmp": tmp_path, "notices": notices}


def stub(monkeypatch, tool, fn):
    monkeypatch.setitem(hands.REGISTRY, tool, (hands.REGISTRY[tool][0], fn))


def result_rows(env):
    p = env["tmp"] / "hands_log.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [r for r in rows if r.get("kind") == "result"]


def boom(why):
    def f(args):
        raise RuntimeError(why)
    return f


# ---------- 3b. "press Return yourself" logs partial ----------
WA_TYPED = "Typed to Test Person. Typed, press Return yourself"


def test_press_return_yourself_logs_status_partial(env, monkeypatch):
    hands.set_pending("Send to Test Person: hi?",
                      payload={"number": "+910000000000", "text": "hi", "name": "Test Person"})
    monkeypatch.setattr(wa, "_send", lambda payload: WA_TYPED)
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("confirm", {"answer": "yes"})))
    hands.run("yes")
    rows = result_rows(env)
    assert rows and rows[-1]["steps"][0]["status"] == "partial"


# ---------- 4. step_status per marker; unverified ----------
@pytest.mark.parametrize("tool,text", [
    ("whatsapp_send", WA_TYPED),
    ("confirm", "Pressed Return for X, not confirmed"),
    ("transport", "browser video: pressed, state unknown"),
    ("transport", "media key: pressed, state unknown"),
    ("transport", "browser video: pressed, but it is still playing"),
    ("transport", "browser video: pressed, but it is still paused"),
    ("transport", "media key: pressed, but a video is still playing"),
])
def test_step_status_partial_for_each_marker(tool, text):
    assert hands.step_status(tool, text) == "partial"


@pytest.mark.parametrize("text", ["PRESS RETURN YOURSELF", "Not Confirmed", "State Unknown"])
def test_step_status_markers_ignore_case(text):
    assert hands.step_status("transport", text) == "partial"


def test_step_status_plain_success_is_done_for_a_verified_tool():
    assert hands.step_status("open_app", "opened Sonora.") == "done"
    assert hands.step_status("transport", "paused") == "done"


def test_step_status_tool_without_verifier_is_unverified():
    assert "plate" not in hands.VERIFY
    assert hands.step_status("plate", "3 tasks") == "unverified"


def test_shortcut_like_tool_logs_unverified_status(env, monkeypatch):
    stub(monkeypatch, "plate", lambda args: "3 tasks")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("plate")
    assert result_rows(env)[-1]["steps"][0]["status"] == "unverified"


def test_done_step_logs_done_and_failed_step_logs_failed(env, monkeypatch):
    stub(monkeypatch, "open_app", lambda args: "opened Sonora")
    stub(monkeypatch, "plate", boom("db locked"))
    monkeypatch.setitem(hands.VERIFY, "open_app", lambda a, r: None)
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("open_app", {"name": "Sonora"}), ("plate", {})))
    assert hands.run("go") == 1
    steps = result_rows(env)[-1]["steps"]
    assert steps[0]["status"] == "done" and steps[-1]["status"] == "failed"


# ---------- 5. close_app verifier ----------
class Quit:
    """osascript `application "X" is running` answers from a list; the last repeats. None = rc 1."""

    def __init__(self, answers):
        self.answers, self.n = answers, 0

    def __call__(self, argv, timeout=10):
        a = self.answers[min(self.n, len(self.answers) - 1)]
        self.n += 1
        return subprocess.CompletedProcess(argv, 1 if a is None else 0, "" if a is None else a + "\n", "")


@pytest.fixture
def closer(monkeypatch):
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    monkeypatch.setattr(ht, "SLEEP", lambda s: None)

    def make(answers):
        q = Quit(answers)
        monkeypatch.setattr(ht, "RUNNER", q)
        return q
    return make


def test_close_app_verifier_exists():
    assert callable(hands.VERIFY["close_app"]) and hands.VERIFY["close_app"] is hands_verify.VERIFY["close_app"]


def test_close_app_quits_at_once(closer):
    closer(["false"])
    assert hands_verify.close_app({"name": "Sonora"}, "asked Sonora to quit") is None


def test_close_app_quits_after_a_retry(closer):
    q = closer(["true", "true", "false"])
    assert hands_verify.close_app({"name": "Sonora"}, "asked Sonora to quit") is None
    assert q.n >= 3


def test_close_app_never_quits_gives_a_reason(closer):
    closer(["true"])
    why = hands_verify.close_app({"name": "Sonora"}, "asked Sonora to quit")
    assert isinstance(why, str) and "Sonora" in why


def test_close_app_unreadable_is_not_a_failure(closer):
    closer([None])
    assert hands_verify.close_app({"name": "Sonora"}, "asked Sonora to quit") is None


def test_close_app_runner_error_is_not_a_failure(monkeypatch):
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora"])
    monkeypatch.setattr(ht, "SLEEP", lambda s: None)

    def dead(argv, timeout=10):
        raise OSError(2, "no osascript")
    monkeypatch.setattr(ht, "RUNNER", dead)
    assert hands_verify.close_app({"name": "Sonora"}, "x") is None


# ---------- 6. step 2 fails after step 1 ran ----------
def test_failure_names_the_step_that_already_ran_phone(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    stub(monkeypatch, "open_app", lambda args: "opened Sonora")
    stub(monkeypatch, "plate", boom("db locked"))
    lie = "all finished, nothing else happened"
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("open_app", {"name": "Sonora"}), ("plate", {}), say=lie))
    assert hands.run("open sonora and show plate") == 1
    out = capsys.readouterr().out
    said = [x for x in out.splitlines() if x.startswith("PHONE_SAY")]
    assert len(said) == 1
    assert "plate failed" in said[0] and "already ran" in said[0].lower() and "open_app" in said[0]
    assert lie not in out


def test_failure_line_comes_from_tool_results_not_the_model(env, monkeypatch, capsys):
    stub(monkeypatch, "open_app", lambda args: "opened Sonora")
    stub(monkeypatch, "plate", boom("db locked"))
    monkeypatch.setenv("HANDS_STUB_REPLY",
                       reply(("open_app", {"name": "Sonora"}), ("plate", {}), say="I also launched Arc"))
    hands.run("go")
    line = [n for n in env["notices"] if "plate failed" in n][-1]
    assert "opened Sonora" in line and "Arc" not in line


def test_first_step_failing_has_no_already_ran_note(env, monkeypatch, capsys):
    stub(monkeypatch, "plate", boom("db locked"))
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("plate", {})))
    hands.run("plate")
    assert "already ran" not in capsys.readouterr().out.lower()


def test_whatsapp_step_in_the_already_ran_line_hides_contact_and_text(env, monkeypatch, capsys):
    secret_name, secret_text = "Zaphod Beeblebrox", "meet at the cafe at nine"
    stub(monkeypatch, "whatsapp_send", lambda args: f"Send to {secret_name}: {secret_text}?")
    stub(monkeypatch, "plate", boom("db locked"))
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(
        ("whatsapp_send", {"contact": secret_name, "text": secret_text}), ("plate", {})))
    assert hands.run("message him") == 1
    shown = capsys.readouterr().out + "\n".join(env["notices"])
    fail = [n for n in env["notices"] if "plate failed" in n]
    assert fail and "already ran" in fail[-1].lower() and "whatsapp" in fail[-1].lower()
    assert secret_name not in shown and secret_text not in shown
    assert "Zaphod" not in shown and "cafe" not in shown


# ---------- 7. phone reply for a partial step ----------
def phone_say(capsys):
    said = [x for x in capsys.readouterr().out.splitlines() if x.startswith("PHONE_SAY")]
    assert len(said) == 1
    return said[0]


def test_phone_reply_for_a_partial_step_says_not_confirmed(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    stub(monkeypatch, "transport", lambda args: "browser video: pressed, state unknown")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("transport", {"action": "pause"})))
    assert hands.run("pause") == 0
    said = phone_say(capsys)
    assert "not confirmed" in said and not said.endswith(", done")


def test_phone_reply_for_a_clean_step_still_says_done(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    stub(monkeypatch, "transport", lambda args: "paused")
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("transport", {"action": "pause"})))
    hands.run("pause")
    said = phone_say(capsys)
    assert "done" in said and "not confirmed" not in said
