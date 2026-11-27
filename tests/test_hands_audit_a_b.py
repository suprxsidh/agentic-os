"""Dropped-intent audit 2026-11-26, items 2 (transport count) and 7 (state tools). Written from the item text.

2  next/prev with a count: pick the player ONCE, press N times on it, read back, say what happened
   (including "moved 1 of 2"). Press 2 never lands on a different player than press 1.
7  mute, unmute, dark_mode, volume (mac and transport): the result holds the before and after value,
   one format "<what> (<before> to <after>)". Brightness cannot be read: the result says so and gives the undo.
"""
import json
import subprocess

import pytest

from agentic_os import hands_mac as hm, hands_tools as ht
from agentic_os.hands_store import HandsError

S = "/fake/sonora"


class Mac:
    """One fake machine. `track`: list of titles Sonora shows after each next/prev (None = JSON unreadable).
    `playing`: Sonora state. `tabs`: Arc tab states or None when Arc is not running."""

    def __init__(self, sonora=True, playing=True, tracks=("A", "B", "C"), tabs=None, flip_after_press=False,
                 audio=False, osa_out=""):
        self.calls, self.sonora, self.playing = [], sonora, playing
        self.tracks, self.i, self.tabs, self.flip = list(tracks), 0, tabs, flip_after_press
        self.audio, self.osa_out = audio, osa_out

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        out, rc = "", 0
        if argv[0] == S:
            if not self.sonora:
                rc = 1
            elif argv[1:] == ["--json", "current"]:
                title = self.tracks[min(self.i, len(self.tracks) - 1)] if self.tracks else None
                out = json.dumps({"state": "playing" if self.playing else "paused",
                                  **({"title": title} if title else {})}) if title else "not json"
            elif argv[1] in ("next", "prev"):
                self.i += 1
                if self.flip:
                    self.playing = True  # the state a second look would see: a different answer
            elif argv[1] == "volume":
                out = self.osa_out
        elif argv[:2] == ["pgrep", "-x"]:
            rc = 0 if self.tabs is not None else 1
        elif argv[0] == "pmset":
            out = 'pid 5(Arc): [0x1] 00:00:01 PreventUserIdleSystemSleep named: "Playing audio"' if self.audio else ""
        elif argv[0] == "osascript" and len(argv) > 2 and "execute t javascript" in argv[2]:
            out = "".join(f"1,{n + 1},{st}\n" for n, st in enumerate(self.tabs or []))
        elif argv[0] == "osascript" and len(argv) > 2 and "get URL of every tab" in argv[2]:
            out = "https://www.youtube.com/watch?v=x" if self.tabs else ""
        elif argv[0] == "osascript" and len(argv) > 2:
            out = self.osa_out
            if "execute (tab" in argv[2] and self.flip:
                self.playing = True  # after the browser press Sonora looks "playing": a second look would pick Sonora
        return subprocess.CompletedProcess(argv, rc, out, "")

    def presses(self, what):
        if what == "sonora":
            return [c for c in self.calls if c[0] == S and c[1] in ("next", "prev")]
        if what == "tab":
            return [c for c in self.calls if c[0] == "osascript" and len(c) > 2 and "execute (tab" in c[2]]
        return [c for c in self.calls if c[:2] == ["osascript", "-l"]]


@pytest.fixture
def mac(monkeypatch, tmp_path):
    m = Mac()
    monkeypatch.setattr(ht, "RUNNER", m)
    monkeypatch.setattr(hm, "RUNNER", m)
    monkeypatch.setattr(ht.time, "sleep", lambda s: None)
    monkeypatch.setenv("HANDS_SONORA_BIN", S)
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "p.json"))
    return lambda **kw: (m.__init__(**kw), m)[1]


# ---- item 2 ----
def test_next_twice_on_sonora_moves_and_says_so(mac):
    m = mac(tracks=("A", "B", "C"))
    out = ht.transport({"action": "next", "value": 2})
    assert len(m.presses("sonora")) == 2
    assert "moved 2 of 2" in out and "C" in out


def test_partial_skip_is_said_not_hidden(mac):
    mac(tracks=("A", "B", "B"))  # press 1 moves A to B, press 2 does nothing (end of queue)
    out = ht.transport({"action": "next", "value": 2})
    assert "moved 1 of 2" in out
    assert "not confirmed" in out  # step_status turns this into a partial result


def test_unreadable_track_is_not_claimed_as_moved(mac):
    m = mac(tracks=())  # `sonora --json current` gives no usable JSON
    out = ht.transport({"action": "next", "value": 3})
    assert len(m.presses("sonora")) == 3
    assert "moved" not in out and "not confirmed" in out and "3" in out


def test_player_is_picked_once_press_two_follows_press_one(mac):
    """Silent Sonora plus a playing browser video: press 1 goes to the browser.
    Even if Sonora then reports playing, press 2 must not go to Sonora."""
    m = mac(playing=False, tabs=["playing"], flip_after_press=True)
    out = ht.transport({"action": "next", "value": 2})
    assert len(m.presses("tab")) == 2 and not m.presses("sonora")
    assert "browser" in out


def test_closed_sonora_uses_media_key_every_time(mac):
    m = mac(sonora=False, audio=True)
    out = ht.transport({"action": "prev", "value": 2})
    assert len(m.presses("key")) == 2 and not m.presses("sonora")
    assert "media key" in out and "not confirmed" in out


def test_nothing_playing_and_sonora_closed_presses_nothing(mac):
    m = mac(sonora=False)
    out = ht.transport({"action": "next", "value": 2})
    assert not m.presses("key") and not m.presses("tab") and "not running" in out


def test_count_out_of_range_still_rejected_loudly(mac):
    mac()
    with pytest.raises(HandsError, match="1 to 10"):
        ht.transport({"action": "next", "value": 11})


def test_single_next_unchanged(mac):
    m = mac()
    assert ht.transport({"action": "next"}) == "next"
    assert len(m.presses("sonora")) == 1


# ---- item 7 ----
@pytest.mark.parametrize("action,reply,expect", [
    ("mute", "false,true", "muted (unmuted to muted)"),
    ("unmute", "true,false", "unmuted (muted to unmuted)"),
    ("mute", "true,true", "muted (muted to muted)"),
])
def test_mute_returns_before_and_after(mac, action, reply, expect):
    mac(osa_out=reply)
    assert hm.mac_control({"action": action}) == expect


@pytest.mark.parametrize("value,reply,expect", [
    ("on", "false,true", "dark mode on (off to on)"),
    ("off", "true,false", "dark mode off (on to off)"),
    ("toggle", "true,false", "dark mode toggle (on to off)"),
])
def test_dark_mode_returns_before_and_after(mac, value, reply, expect):
    mac(osa_out=reply)
    assert hm.mac_control({"action": "dark_mode", "value": value}) == expect


def test_mac_volume_absolute_returns_before_and_after(mac):
    mac(osa_out="30,60")
    assert hm.mac_control({"action": "volume", "value": "60"}) == "volume 60 (30 to 60)"


def test_unreadable_state_says_so(mac):
    mac(osa_out="")
    assert "not readable" in hm.mac_control({"action": "mute"})
    assert "not readable" in hm.mac_control({"action": "volume", "value": "10"})


def test_brightness_says_it_cannot_read_and_gives_undo(mac):
    mac()
    out = hm.mac_control({"action": "brightness", "value": "up", "steps": 3})
    assert "brightness up 3" in out and "not readable" in out and "down 3" in out


def test_transport_volume_absolute_on_sonora_returns_before_after(mac):
    m = mac()
    reads = iter(["30", "", "70"])  # read, set (no output), read
    orig = m.__call__

    def vol(argv, timeout=10):
        if argv[:2] == [S, "volume"]:
            m.calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, next(reads), "")
        return orig(argv, timeout)
    ht.RUNNER = vol
    try:
        out = ht.transport({"action": "volume", "value": 70})
    finally:
        ht.RUNNER = m
    assert out == "volume 70 (30 to 70)"


def test_transport_volume_with_sonora_closed_reports_mac_before_after(mac):
    mac(sonora=False, osa_out="20,45")
    out = ht.transport({"action": "volume", "value": 45})
    assert "volume 45 (20 to 45)" in out


# ---- item F: "previous song" must go back a song, not restart the current one ----
def sonora_cmds(m):
    return [c[1:] for c in m.calls if c[0] == S and c[1:] != ["--json", "current"]]


def test_plain_prev_seeks_to_start_then_goes_back(mac):
    m = mac()
    ht.transport({"action": "prev"})
    assert sonora_cmds(m) == [["seek", "0"], ["prev"]]


def test_prev_count_runs_seek_then_prev_each_round(mac):
    m = mac(tracks=("A", "B", "C", "D"))
    out = ht.transport({"action": "prev", "value": 3})
    assert sonora_cmds(m) == [["seek", "0"], ["prev"]] * 3
    assert "moved 3 of 3" in out


def test_restart_keeps_its_meaning_seek_only(mac):
    m = mac()
    ht.transport({"action": "restart"})
    assert sonora_cmds(m) == [["seek", "0"]]


def test_next_has_no_seek(mac):
    m = mac()
    ht.transport({"action": "next", "value": 2})
    assert sonora_cmds(m) == [["next"], ["next"]]


def test_prev_on_media_key_says_it_may_only_restart(mac):
    m = mac(sonora=False, audio=True)
    one = ht.transport({"action": "prev"})
    many = ht.transport({"action": "prev", "value": 2})
    assert "may only restart" in one and "may only restart" in many
    assert not [c for c in m.calls if c[0] == S and c[1:2] == ["seek"]]


def test_schema_and_rules_say_prev_goes_back(mac):
    from agentic_os import hands
    rules = hands.RULES.lower()
    assert "never a restart" in rules and "prev with value 2" in rules
    assert "never a restart" in ht.transport.__doc__.lower()
