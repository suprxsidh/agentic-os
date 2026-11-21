"""With Sonora closed, play/pause/next act on the active media (a browser video) through the media keys."""
import subprocess

import pytest

from agentic_os import hands_media, hands_tools as ht

PLAYING = 'pid 647(Arc): [0x1] 00:04:58 NoIdleSleepAssertion named: "Playing audio"\n'


class Run:
    """Fake runner. `assertions`: pmset text; `arc`: None (not running) or the tab URLs Arc returns."""

    def __init__(self, assertions="", arc=None, sonora_up=False, js=None):
        self.calls, self.assertions, self.arc, self.sonora_up, self.js = [], assertions, arc, sonora_up, js

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        out, rc = "", 0
        if argv[:1] == ["/fake/sonora"]:
            rc = 0 if self.sonora_up else 1
        elif argv[:1] == ["pmset"]:
            out = self.assertions
        elif argv[:2] == ["pgrep", "-x"]:
            rc = 0 if self.arc is not None else 1
        elif argv[0] == "osascript" and "get URL of every tab" in argv[2]:
            out = self.arc or ""
        elif argv[0] == "osascript" and "execute t javascript" in argv[2]:
            out, rc = (self.js or ""), (0 if self.js is not None else 1)
        return subprocess.CompletedProcess(argv, rc, out, "")

    def keys(self):
        return [c for c in self.calls if c[0] == "osascript" and c[1:2] == ["-l"]]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    monkeypatch.setenv("HANDS_SONORA_BIN", "/fake/sonora")
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "p.json"))
    t = [0.0]  # the clock must move when we sleep, or a wait loop never ends and eats memory
    monkeypatch.setattr(ht, "SLEEP", lambda s: t.__setitem__(0, t[0] + s))
    monkeypatch.setattr(ht, "CLOCK", lambda: t[0])

    def make(**kw):
        r = Run(**kw)
        monkeypatch.setattr(ht, "RUNNER", r)
        return r
    return make


def test_pause_presses_the_media_key_when_a_video_is_playing(setup):
    r = setup(assertions=PLAYING)
    assert "pressed, state unknown" in ht.transport({"action": "pause"})  # no tab state to read back
    assert len(r.keys()) == 1 and "(16 << 16)" not in r.keys()[0][-1] and "post(16, true)" in r.keys()[0][-1]


def test_play_resumes_a_paused_youtube_tab_without_opening_sonora(setup):
    r = setup(arc="https://www.youtube.com/watch?v=abc\nhttps://mail.google.com/\n")
    assert "pressed, state unknown" in ht.transport({"action": "resume"})
    assert len(r.keys()) == 1 and not [c for c in r.calls if c[0] == "open"]


def test_play_does_not_toggle_something_already_playing(setup):
    r = setup(assertions=PLAYING, arc="https://www.youtube.com/watch?v=abc")
    assert ht.transport({"action": "resume"}) == "already playing"
    assert r.keys() == []


def test_resume_with_nothing_to_resume_never_opens_sonora(setup):
    """Step 3: only the play tool launches Sonora. A bare resume says there is nothing to resume."""
    r = setup(arc="https://mail.google.com/")  # Arc open, no video page
    assert "Sonora is not running" in ht.transport({"action": "resume"})
    assert r.keys() == [] and not [c for c in r.calls if c[0] == "open"]


def test_arc_is_never_started_just_to_look(setup):
    r = setup(arc=None)
    assert hands_media.browser_video_open(r) is False
    assert not [c for c in r.calls if c[0] == "osascript"]


def test_next_and_prev_use_the_matching_keys(setup):
    r = setup(assertions=PLAYING)
    ht.transport({"action": "next"})
    ht.transport({"action": "prev"})
    assert "post(17, true)" in r.keys()[0][-1] and "post(18, true)" in r.keys()[1][-1]


def test_sonora_running_means_sonora_not_the_media_key(setup):
    r = setup(assertions=PLAYING, sonora_up=True)
    ht.transport({"action": "pause"})
    assert r.keys() == [] and ["/fake/sonora", "pause"] in r.calls


def test_sonora_own_audio_does_not_count_as_a_browser_video():
    run = lambda argv: subprocess.CompletedProcess(
        argv, 0, 'pid 9(Sonora): [0x1] 00:01:00 NoIdleSleepAssertion named: "Playing audio"\n', "")
    assert hands_media.audio_playing(run) is False


def test_pause_with_nothing_playing_changes_nothing(setup):
    r = setup()
    assert "nothing to pause" in ht.transport({"action": "pause"})
    assert r.keys() == []


def acts(r):
    return [c for c in r.calls if c[0] == "osascript" and "execute (tab" in c[2]]


def test_paused_youtube_tab_is_played_by_the_page_not_the_key(setup):
    r = setup(arc="https://www.youtube.com/watch?v=abc", js="1,2,paused\n")
    assert ht.transport({"action": "resume"}) == "browser video: pressed, but it is still paused"  # the stub never flips
    assert len(acts(r)) == 1 and "tab 2 of window 1" in acts(r)[0][2] and ".play()" in acts(r)[0][2]
    assert r.keys() == []


def test_playing_tab_is_paused_by_the_page(setup):
    r = setup(arc="x", js="1,1,playing\n1,3,paused\n")
    assert ht.transport({"action": "pause"}) == "browser video: pressed, but it is still playing"  # the stub never flips
    assert len(acts(r)) == 1 and ".pause()" in acts(r)[0][2] and r.keys() == []


def test_play_when_a_tab_is_already_playing_does_nothing(setup):
    r = setup(arc="x", js="1,1,playing\n")
    assert ht.transport({"action": "resume"}) == "already playing"
    assert acts(r) == [] and r.keys() == []


def test_javascript_off_falls_back_to_the_media_key(setup):
    r = setup(assertions=PLAYING, arc="https://www.youtube.com/watch?v=abc", js=None)  # Arc refuses the script
    assert "pressed, state unknown" in ht.transport({"action": "pause"})
    assert len(r.keys()) == 1 and acts(r) == []


def test_tab_state_parser_ignores_junk_lines(setup):
    r = setup(arc="x", js="1,1,paused\nweird\n2,x,playing\n1,2,none\n")
    from agentic_os import hands_media as m
    assert m.browser_tabs(r) == [(1, 1, "paused")]


def test_arc_quoted_result_is_understood(setup):
    r = setup(arc="x", js='2,1,"paused"\n')
    from agentic_os import hands_media as m
    assert m.browser_tabs(r) == [(2, 1, "paused")]
