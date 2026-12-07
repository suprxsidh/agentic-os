"""hands_ardia: every `ardia` call is a stub that returns the JSON shapes measured 2026-12-06."""
import json
import subprocess

import pytest

from agentic_os import hands_ardia, hands_media, hands_tools, hands_verify

PROFILES = [{"id": "default", "name": "Suprasidh"}, {"id": "p-c", "name": "Extra"},
            {"id": "p-j", "name": "IITM"}, {"id": "p-s", "name": "EEN"}]


def tab(id, url, title="", **kw):
    return {"type": "tab", "id": id, "url": url, "title": title, "customTitle": None, "pinned": False,
            "active": False, "muted": False, "asleep": False, **kw}


def tree(extra_tabs=()):
    return {"profiles": PROFILES, "windows": [
        {"profile": "default", "spaces": [{
            "profile": "default", "profileName": "Suprasidh",
            "topApps": [tab("tab-1", "https://mail.google.com/mail/u/0/#inbox", "Re: secret subject - Gmail", pinned=True)],
            "pinned": [{"type": "group", "id": "g-1", "name": "Research", "items": [
                tab("tab-2", "https://apply.example.org/x", "Apply", pinned=True)]}],
            "tabs": [tab("tab-3", ""), *extra_tabs]}]},
        {"profile": "p-s", "spaces": [{
            "profile": "p-s", "profileName": "EEN", "topApps": [], "pinned": [tab("tab-4", "https://auth.een.com/login", "Eagle Eye", customTitle="Eagle Eye")],
            "tabs": []}]}]}


class Fake:
    """A runner. `routes` maps a tuple of leading args (after the binary) to (code, stdout)."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, argv, timeout=10):
        self.calls.append(argv)
        args = tuple(argv[1:])
        for key, (code, out) in self.routes.items():
            if args[:len(key)] == key:
                return subprocess.CompletedProcess(argv, code, out() if callable(out) else out, "")
        return subprocess.CompletedProcess(argv, 1, "", "no route")


@pytest.fixture
def on(monkeypatch, tmp_path):
    sock = tmp_path / "ArdiaControl.sock"
    sock.write_text("")
    monkeypatch.delenv("HANDS_ARDIA", raising=False)
    monkeypatch.setenv("HANDS_ARDIA_SOCK", str(sock))
    monkeypatch.setenv("HANDS_ARDIA_BIN", "ardia")
    return sock


def test_down_when_no_socket(monkeypatch, tmp_path):
    monkeypatch.delenv("HANDS_ARDIA", raising=False)
    monkeypatch.setenv("HANDS_ARDIA_SOCK", str(tmp_path / "none.sock"))
    run = Fake({})
    assert hands_ardia.list_tabs(run) is None
    assert hands_ardia.tab_urls(run) is None
    assert run.calls == []  # never asks Ardia when the socket is missing


def test_off_switch(on, monkeypatch):
    monkeypatch.setenv("HANDS_ARDIA", "off")
    assert hands_ardia.list_tabs(Fake({("tabs", "--json"): (0, json.dumps(tree()))})) is None


def test_list_tabs_flattens_groups_and_profiles(on):
    run = Fake({("tabs", "--json"): (0, json.dumps(tree()))})
    tabs = hands_ardia.list_tabs(run)
    assert {t["id"]: (t["profile"], t["kind"]) for t in tabs} == {
        "tab-1": ("Suprasidh", "top"), "tab-2": ("Suprasidh", "pinned"),
        "tab-3": ("Suprasidh", "tab"), "tab-4": ("EEN", "pinned")}


def test_pinned_and_top_apps_use_site_names_not_page_titles(on):
    run = Fake({("tabs", "--json"): (0, json.dumps(tree()))})
    got = hands_ardia.list_pinned_and_top_apps(run)
    top = [e for e in got if e["kind"] == "top"]
    assert top == [{"space": "Suprasidh", "title": "Gmail", "url": "https://mail.google.com/mail/u/0/#inbox", "kind": "top"}]
    assert {"space": "EEN", "title": "Eagle Eye", "url": "https://auth.een.com/login", "kind": "pinned"} in got
    assert all(e["url"].startswith("http") for e in got)  # the blank tab is left out
    assert "secret" not in json.dumps(top)


def test_bad_json_means_none(on):
    assert hands_ardia.list_tabs(Fake({("tabs", "--json"): (0, "not json")})) is None
    assert hands_ardia.list_tabs(Fake({("tabs", "--json"): (1, "")})) is None


def test_profile_for_space_exact_case_insensitive(on):
    run = Fake({("tabs", "--json"): (0, json.dumps(tree()))})
    assert hands_ardia.profile_for_space(run, "een")["id"] == "p-s"
    assert hands_ardia.profile_for_space(run, "Work") is None
    assert hands_ardia.profile_for_space(run, "EE") is None  # no guessing


def test_open_url_in_profile_reads_back(on):
    url = "https://example.com/"
    opened = tree([tab("tab-9", url, "Example")])
    run = Fake({("tabs", "open"): (0, json.dumps({"ok": True, "results": [{"op": "open", "tabs": ["tab-9"]}]})),
                ("tabs", "--json"): (0, json.dumps(opened))})
    got = hands_ardia.open_url(run, url, profile="IITM", sleep=lambda s: None)
    assert got["id"] == "tab-9"
    opencall = next(c for c in run.calls if c[1:3] == ["tabs", "open"])
    assert opencall[opencall.index("--profile") + 1] == "p-j"
    assert opencall[-1] == url
    assert "--activate" in opencall  # the opened page must come to the front


def test_open_url_unknown_profile_raises_before_opening(on):
    run = Fake({("tabs", "--json"): (0, json.dumps(tree()))})
    with pytest.raises(hands_ardia.ArdiaError, match="no Ardia profile"):
        hands_ardia.open_url(run, "https://example.com/", profile="Work")
    assert not any(c[1:3] == ["tabs", "open"] for c in run.calls)


def test_open_url_fails_when_tab_never_appears(on):
    run = Fake({("tabs", "open"): (0, json.dumps({"results": [{"tabs": ["tab-9"]}]})),
                ("tabs", "--json"): (0, json.dumps(tree()))})
    with pytest.raises(hands_ardia.ArdiaError, match="not in"):
        hands_ardia.open_url(run, "https://example.com/", sleep=lambda s: None)


def test_ensure_up_starts_ardia_and_waits(on):
    state = {"n": 0}

    def tabs_out():
        state["n"] += 1
        return json.dumps(tree())

    # first two reads fail (down), then it answers
    class Run(Fake):
        def __call__(self, argv, timeout=10):
            if argv[1:3] == ["tabs", "--json"] and state["n"] < 2:
                state["n"] += 1
                return subprocess.CompletedProcess(argv, 2, "", "Ardia isn't running")
            return super().__call__(argv, timeout)

    run = Run({("tabs", "--json"): (0, tabs_out), ("-a",): (0, "")})
    run.routes[("-a",)] = (0, "")
    waits = []
    assert hands_ardia.ensure_up(run, sleep=waits.append) is True
    assert ["open", "-a", "Ardia"] in run.calls


def test_ensure_up_gives_up_and_never_starts_when_off(on, monkeypatch):
    run = Fake({("tabs", "--json"): (2, "")})
    assert hands_ardia.ensure_up(run, sleep=lambda s: None, wait_s=3) is False
    assert ["open", "-a", "Ardia"] in run.calls
    monkeypatch.setenv("HANDS_ARDIA", "off")
    run2 = Fake({})
    assert hands_ardia.ensure_up(run2, sleep=lambda s: None) is False
    assert run2.calls == []


def test_tab_urls_http_only(on):
    run = Fake({("tabs", "--json"): (0, json.dumps(tree()))})
    assert "https://mail.google.com/mail/u/0/#inbox" in hands_ardia.tab_urls(run)
    assert "" not in hands_ardia.tab_urls(run)


def _video_run(state):
    t = tree([tab("tab-v", "https://www.youtube.com/watch?v=abc", "Video"),
              tab("tab-z", "https://www.youtube.com/watch?v=zzz", "Sleeping", asleep=True)])
    evals = []

    def eval_out():
        return json.dumps({"success": True, "data": {"origin": "x", "result": state["v"]}, "error": None})

    run = Fake({("tabs", "--json"): (0, json.dumps(t)), ("browse", "--session"): (0, eval_out)})
    run.evals = evals
    return run


def test_video_tabs_reads_state_and_skips_sleeping(on):
    run = _video_run({"v": "playing"})
    got = hands_ardia.video_tabs(run, hands_media.VIDEO_PAGES, hands_media._STATE_JS)
    assert got == [("ardia", "tab-v", "playing")]
    picked = [c for c in run.calls if "tab" in c and "tab-v" in c]
    assert picked and not any("tab-z" in c for c in run.calls)  # the sleeping tab is never touched


def test_media_browser_tabs_prefers_ardia(on):
    run = _video_run({"v": "paused"})
    assert hands_media.browser_tabs(run) == [("ardia", "tab-v", "paused")]
    assert hands_media.browser_video_open(run) is True


def test_media_pause_acts_through_ardia_and_reads_back(on):
    state = {"v": "playing"}
    run = _video_run(state)
    base = run.__call__

    def call(argv, timeout=10):
        if "eval" in argv and "v.pause()" in argv[-1]:
            state["v"] = "paused"
            return subprocess.CompletedProcess(argv, 0, json.dumps({"success": True, "data": {"result": "ok"}}), "")
        return base(argv, timeout)

    assert hands_media.handle("pause", call) == "paused the browser video"


def test_media_falls_back_to_arc_when_ardia_down(monkeypatch):
    monkeypatch.setenv("HANDS_ARDIA", "off")
    calls = []

    def run(argv, timeout=10):
        calls.append(argv[0])
        return subprocess.CompletedProcess(argv, 1, "", "")  # pgrep fails: Arc not running

    assert hands_media.browser_tabs(run) is None
    assert calls == ["pgrep"]


def test_verify_tab_urls_prefers_ardia(on, monkeypatch):
    run = Fake({("tabs", "--json"): (0, json.dumps(tree([tab("tab-9", "https://example.com/")])))})
    monkeypatch.setattr(hands_tools, "RUNNER", run)
    assert "https://example.com/" in hands_verify._arc_tab_urls()
    assert hands_verify.open_url({"url": "https://example.com/", "normal": True}, "") is None


def test_tools_open_url_goes_to_ardia_profile(on, monkeypatch):
    url = "https://example.com/"
    opened = tree([tab("tab-9", url)])
    run = Fake({("tabs", "open"): (0, json.dumps({"results": [{"tabs": ["tab-9"]}]})),
                ("tabs", "--json"): (0, json.dumps(opened))})
    monkeypatch.setattr(hands_tools, "RUNNER", run)
    monkeypatch.setattr(hands_tools, "SLEEP", lambda s: None)
    monkeypatch.setenv("HANDS_PREFS", "/nonexistent/prefs.json")
    out = hands_tools.open_url({"url": url, "normal": False})
    assert "IITM profile tab" in out
    assert not any(c[0] == "osascript" for c in run.calls)  # Arc is never touched


def test_tools_arc_entries_from_ardia(on, monkeypatch):
    monkeypatch.setattr(hands_tools, "RUNNER", Fake({("tabs", "--json"): (0, json.dumps(tree()))}))
    spaces, top = hands_tools.arc_context()
    assert spaces == ["Suprasidh", "EEN"] and top == ["Gmail"]


def _gesture_run(states, clicks):
    """A runner: eval answers `states` in order (a list), click is recorded, close and tab succeed."""
    def run(argv, timeout=10):
        args = argv[1:]
        out = ""
        if "eval" in args:
            out = json.dumps({"success": True, "data": {"result": states.pop(0) if len(states) > 1 else states[0]}})
        elif "click" in args:
            clicks.append(args[args.index("click") + 1])
        return subprocess.CompletedProcess(argv, 0, out, "")
    return run


def test_click_in_tab_uses_first_selector_that_works():
    clicks = []
    assert hands_ardia.click_in_tab(_gesture_run(["x"], clicks), "tab-9", (".a", "video")) is True
    assert clicks == [".a"]


def test_click_in_tab_tries_next_selector_then_gives_up():
    def run(argv, timeout=10):
        return subprocess.CompletedProcess(argv, 1 if "click" in argv else 0, "", "")
    assert hands_ardia.click_in_tab(run, "tab-9", (".a", "video")) is False


def test_resume_clicks_when_javascript_play_is_refused():
    clicks = []
    # after JS play(): still paused, so a click follows
    run = _gesture_run(["paused"], clicks)
    hands_media._do_in_tab(run, "resume", "ardia", "tab-9")
    assert clicks == [".ytp-play-button"]


def test_resume_skips_click_when_javascript_play_worked():
    clicks = []
    run = _gesture_run(["playing"], clicks)
    hands_media._do_in_tab(run, "resume", "ardia", "tab-9")
    assert clicks == []


def test_pause_clicks_when_still_playing_and_next_never_clicks():
    clicks = []
    hands_media._do_in_tab(_gesture_run(["playing"], clicks), "pause", "ardia", "tab-9")
    assert clicks == [".ytp-play-button"]
    clicks.clear()
    hands_media._do_in_tab(_gesture_run(["playing"], clicks), "next", "ardia", "tab-9")
    assert clicks == []
