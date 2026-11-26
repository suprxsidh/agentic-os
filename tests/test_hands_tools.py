import json
import subprocess
from pathlib import Path

import pytest

from agentic_os import hands, hands_tools as ht, mac_apps, meeting

FIXTURE = Path(__file__).parent / "fixtures" / "arc_sidebar_synthetic.json"
APPS = ["Sonora", "Arc", "Finder", "WezTerm", "System Settings", "Antigravity", "Dock"]


class Runner:
    """Stub for hands_tools.RUNNER: records argv, answers from `replies` (argv prefix -> result)."""

    def __init__(self):
        self.calls, self.replies, self.default = [], [], (0, "", "")

    def on(self, *prefix, rc=0, out="", err=""):
        self.replies.append((list(prefix), (rc, out, err)))

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        rc, out, err = next((r for p, r in reversed(self.replies) if argv[:len(p)] == p), self.default)
        return subprocess.CompletedProcess(argv, rc, out, err)

    def osa(self):
        return [c[2] for c in self.calls if c[0] == "osascript"]


@pytest.fixture(autouse=True)
def no_real_tools(monkeypatch):
    """No test may reach subprocess, osascript, open, mdfind, sonora or wezterm."""
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(ht, "RUNNER", no_real)
    monkeypatch.setattr(ht._launcher, "wezterm_launch", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", no_real)
    monkeypatch.setattr(mac_apps, "open_app", no_real)
    monkeypatch.setattr(subprocess, "run", no_real)
    monkeypatch.setattr(subprocess, "Popen", no_real)


def test_guard_blocks_real_calls():
    for fn in (lambda: ht._run(["osascript", "-e", "x"]), lambda: mac_apps._index_applications(),
               lambda: mac_apps.open_app("Arc"), lambda: ht._launcher.wezterm_launch("/x"),
               lambda: subprocess.run(["open", "-a", "Arc"])):
        with pytest.raises(AssertionError, match="real tool call"):
            fn()


@pytest.fixture
def run(tmp_path, monkeypatch):
    r = Runner()
    monkeypatch.setattr(ht, "RUNNER", r)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: list(APPS))
    monkeypatch.setenv("HANDS_ARC_SIDEBAR", str(FIXTURE))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_PREFS", str(tmp_path / "no_prefs.json"))  # none unless a test writes one
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("HANDS_SONORA_BIN", "/fake/sonora")
    monkeypatch.delenv("KAI_SPOTIFY_USER", raising=False)
    monkeypatch.setenv("HANDS_PROJECT_ROOTS", str(tmp_path / "proj"))
    (tmp_path / "proj" / "agentic-os").mkdir(parents=True)
    return r


S = ["/fake/sonora"]


# ---- apps ----
def test_open_app_uses_open_dash_a(run):
    assert ht.open_app({"name": "sonora"}) == "opened Sonora."
    assert run.calls == [["open", "-a", "Sonora"]]


def test_open_app_failure_names_the_app(run):
    run.on("open", rc=1, err="Unable to find application")
    with pytest.raises(hands.HandsError, match="open Sonora failed"):
        ht.open_app({"name": "Sonora"})


@pytest.mark.parametrize("name", ["a", "Sonor", "Sonoraa", "Aarc"])
def test_open_app_exact_only(run, monkeypatch, name):
    monkeypatch.setattr(mac_apps, "open_app", lambda n: pytest.fail("must not open"))
    with pytest.raises(hands.HandsError, match="not on the installed list"):
        ht.open_app({"name": name})


def test_open_app_not_on_list(run, monkeypatch):
    monkeypatch.setattr(mac_apps, "open_app", lambda n: pytest.fail("must not open"))
    with pytest.raises(hands.HandsError, match="not on the installed list"):
        ht.open_app({"name": "Totally Fake Thing"})


def test_close_app_script(run):
    ht.close_app({"name": "sonora"})
    assert run.calls == [["osascript", "-e", 'tell application "Sonora" to quit']]


def test_close_app_quotes_name(run, monkeypatch):
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ['Evil "App"'])
    ht.close_app({"name": 'evil "app"'})
    assert run.osa() == ['tell application "Evil \\"App\\"" to quit']


@pytest.mark.parametrize("name", ["Finder", "finder", "System Settings", "Dock", "loginwindow",
                                  "SystemUIServer"])
def test_close_app_refuses_protected(run, name):
    with pytest.raises(hands.HandsError, match="protected"):
        ht.close_app({"name": name})
    assert run.calls == []


def test_close_app_wezterm_allowed_and_unknown_rejected(run):
    ht.close_app({"name": "WezTerm"})
    assert run.osa() == ['tell application "WezTerm" to quit']
    with pytest.raises(hands.HandsError, match="not on the installed list"):
        ht.close_app({"name": "Sonor"})  # no fuzzy match when quitting


# ---- Arc ----
def test_sidebar_parse():
    import os
    os.environ["HANDS_ARC_SIDEBAR"] = str(FIXTURE)
    e = ht.arc_entries()
    assert {(x["space"], x["title"], x["kind"]) for x in e} == {
        ("Suprasidh", "Inbox (5) - me@example.com - Gmail", "top"),
        ("Suprasidh", "Google Calendar", "top"),
        ("EEN", "Gmail", "top"), ("IITM", "Notes", "pinned")}
    assert ht.arc_context() == (["Suprasidh", "IITM", "EEN"],
                                 ["Gmail", "Google Calendar", "Inbox (5) - me@example.com - Gmail"])


def test_arc_open_exact_script(run):
    out = ht.arc_open({"space": "EEN", "item": "gmail"})
    assert run.calls == [["osascript", "-e", "\n".join([
        'tell application "Arc"', "activate", ht.NEED_NORMAL_WINDOW,
        f"tell {ht.NORMAL_WINDOW}", 'tell space "EEN" to focus',
        'make new tab with properties {URL:"https://mail.google.com/mail/u/1/"}',
        "end tell", "end tell"])]]
    assert "EEN" in out


def test_arc_open_pinned_in_folder(run):
    ht.arc_open({"space": "iitm", "item": "notes"})
    assert 'tell space "IITM" to focus' in run.osa()[0]
    assert "https://notes.example.com/" in run.osa()[0]


def _prefs(tmp_path, monkeypatch, data):
    f = tmp_path / "prefs.json"
    f.write_text(json.dumps(data))
    monkeypatch.setenv("HANDS_PREFS", str(f))


def test_bare_mail_uses_the_sites_default_space(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"mail.google.com": {"space": "Suprasidh"}})
    ht.arc_open({"space": "", "item": "mail"})
    assert 'tell space "Suprasidh" to focus' in run.osa()[0]
    assert "mail/u/0/" in run.osa()[0]
    assert hands.take_pending() is None


def test_default_space_matches_by_parent_domain(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"google.com": {"space": "EEN"}})  # a parent domain covers its sites
    ht.arc_open({"space": "", "item": "mail"})
    assert 'tell space "EEN" to focus' in run.osa()[0]


def test_named_space_beats_the_default(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"mail.google.com": {"space": "Suprasidh"}})
    ht.arc_open({"space": "EEN", "item": "mail"})
    assert 'tell space "EEN" to focus' in run.osa()[0]


def test_old_personal_space_env_is_gone(run, monkeypatch):
    monkeypatch.setenv("HANDS_PERSONAL_SPACE", "Suprasidh")  # the mail-only branch was removed
    with pytest.raises(hands.HandsError, match="ambiguous"):
        ht.arc_open({"space": "", "item": "mail"})


def test_ambiguous_asks_pending_question(run, monkeypatch):
    with pytest.raises(hands.HandsError, match="ambiguous"):
        ht.arc_open({"space": "", "item": "mail"})
    assert hands.take_pending() == "Which mail: Suprasidh or EEN?"
    assert run.calls == []


def test_arc_open_not_found(run):
    with pytest.raises(hands.HandsError, match="not found"):
        ht.arc_open({"space": "", "item": "netflix"})
    with pytest.raises(hands.HandsError, match="not found"):
        ht.arc_open({"space": "Bogus", "item": "mail"})
    assert run.calls == [] and hands.take_pending() is None


def test_arc_open_missing_sidebar(run, monkeypatch):
    monkeypatch.setenv("HANDS_ARC_SIDEBAR", "/nonexistent/x.json")
    with pytest.raises(hands.HandsError, match="Arc sidebar"):
        ht.arc_open({"space": "EEN", "item": "mail"})


# ---- web search ----
INC = "make new window with properties {incognito:true}"


def new_window(make: str, url: str) -> list[str]:
    """Expected lines: make the window, then put the tab in THAT window (found by new id)."""
    return ["set oldIds to {}", "repeat with i from 1 to (count of windows)",
            "set end of oldIds to (get id of window i)", "end repeat", make, "set j to 0",
            "repeat with i from 1 to (count of windows)",
            "if (get id of window i) is not in oldIds then set j to i", "end repeat",
            'if j = 0 then error "new Arc window not found"',
            f'tell window j to make new tab with properties {{URL:"{url}"}}', "end tell"]


def test_web_search_incognito_default(run):
    ht.web_search({"query": "swift speech & analyzer?"})
    assert run.osa() == ["\n".join([
        'tell application "Arc"', "activate",
        ht.NEED_NORMAL_WINDOW,
        f'tell {ht.NORMAL_WINDOW} to tell space "IITM" to focus',
        *new_window(INC, "https://www.google.com/search?q=swift+speech+%26+analyzer%3F")])]


def test_new_tab_never_goes_to_front_window(run):
    """Bug 2026-11-20: the tab went into an older personal incognito window in front,
    and the new IITM incognito window stayed empty."""
    ht.web_search({"query": "x"})
    ht.web_search({"query": "x", "normal": True})
    ht.open_url({"url": "https://www.youtube.com/@mrwhosetheboss"})
    for s in run.osa():
        assert "front window" not in s
        assert "tell window j to make new tab" in s


def test_space_steps_never_target_front_window(run):
    """Bug 2026-11-20: after an incognito search, 'tell front window ... space' failed."""
    ht.web_search({"query": "x"})
    ht.arc_open({"space": "EEN", "item": "gmail"})
    for script in run.osa():
        for line in script.splitlines():
            if "space" in line and "focus" in line:
                assert "front window" not in line
    assert "incognito is false" in ht.NORMAL_WINDOW


# ---- profiles (any site with a profile_url) ----
NF = {"netflix.com": {"space": "Suprasidh", "profile": "Parents",
                      "profiles": {"Parents": "PAR1", "Kids": "KID2", "Bum": "BUM3"},
                      "profile_url": "https://www.netflix.com/SwitchProfile?tkn={id}"}}


@pytest.fixture
def netflix(run, monkeypatch, tmp_path):
    _prefs(tmp_path, monkeypatch, NF)
    monkeypatch.setattr(ht, "arc_entries", lambda: [
        {"space": "Suprasidh", "title": "Home - Netflix", "url": "https://www.netflix.com/", "kind": "top"}])
    return tmp_path / "prefs.json"


def test_netflix_opens_usual_profile_in_its_space(netflix, run):
    out = ht.arc_open({"space": "", "item": "netflix"})
    s = run.osa()[0]
    assert 'tell space "Suprasidh" to focus' in s
    assert 'make new tab with properties {URL:"https://www.netflix.com/SwitchProfile?tkn=PAR1"}' in s
    assert "Parents" in out and "PAR1" not in out


def test_old_netflix_prefs_shape_still_works(netflix, run):
    netflix.write_text(json.dumps({"netflix": {"default_profile": "Parents", "profiles": {"Parents": "PAR1"}}}))
    ht.arc_open({"space": "", "item": "netflix"})
    assert "tkn=PAR1" in run.osa()[0]


def test_netflix_named_profile_case_insensitive(netflix, run):
    ht.arc_open({"space": "", "item": "Home - Netflix", "profile": "kids"})
    assert "tkn=KID2" in run.osa()[0]


def test_netflix_unknown_profile_does_not_open(netflix, run):
    with pytest.raises(hands.HandsError, match="no profile 'Grandma'") as e:
        ht.arc_open({"space": "", "item": "netflix", "profile": "Grandma"})
    assert "KID2" not in str(e.value)
    assert run.calls == []


def test_profiles_work_for_another_site(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"hotstar.com": {"profile": "Dad", "profiles": {"Dad": "d9", "Me": "m1"},
                                                    "profile_url": "https://www.hotstar.com/switch/{id}"}})
    monkeypatch.setattr(ht, "arc_entries", lambda: [
        {"space": "Suprasidh", "title": "Hotstar", "url": "https://www.hotstar.com/in", "kind": "top"}])
    out = ht.arc_open({"space": "", "item": "hotstar", "profile": "me"})
    assert 'URL:"https://www.hotstar.com/switch/m1"' in run.osa()[0] and "Me" in out


def test_site_without_profile_url_opens_plain(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"mail.google.com": {"space": "Suprasidh"}})
    ht.arc_open({"space": "", "item": "mail", "profile": "Kids"})
    assert "SwitchProfile" not in run.osa()[0]


def test_without_prefs_netflix_opens_its_saved_page(netflix, run, monkeypatch, tmp_path):
    monkeypatch.setenv("HANDS_PREFS", str(tmp_path / "missing.json"))
    ht.arc_open({"space": "", "item": "netflix"})
    assert 'URL:"https://www.netflix.com/"' in run.osa()[0]


def test_build_context_has_defaults_never_ids(netflix, monkeypatch):
    monkeypatch.setattr(ht, "arc_context", lambda: ([], []))
    monkeypatch.setattr(ht, "project_folders", lambda: {})
    monkeypatch.setattr(ht, "_apps", lambda: [])
    ctx = hands.build_context()
    assert "netflix_profiles" not in ctx
    assert ctx["defaults"]["netflix.com"]["profiles"] == ["Bum", "Kids", "Parents"]
    assert "PAR1" not in json.dumps(ctx) and "tkn" not in json.dumps(ctx)


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "file:///etc/passwd", "youtube.com", "https://"])
def test_open_url_rejects_non_web(run, bad):
    with pytest.raises(hands.HandsError):
        ht.open_url({"url": bad})
    assert run.calls == []


def test_open_url_quote_cannot_break_script(run):
    ht.open_url({"url": 'https://x.com/a" & (do shell script "y") & "'})
    assert '\\"' in run.osa()[0]  # quote is escaped inside the AppleScript string


def test_web_search_normal_only_when_asked(run):
    ht.web_search({"query": "x", "normal": True})
    ht.web_search({"query": "x", "normal": False})
    normal, inc = run.osa()
    assert normal == "\n".join([
        'tell application "Arc"', "activate",
        *new_window("make new window", "https://www.google.com/search?q=x")])  # no incognito, no forced Space
    assert "make new window with properties {incognito:true}" in inc
    assert all("mode" not in o for o in run.osa())


def test_incognito_space_comes_from_prefs(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"incognito_space": "EEN"})
    ht.web_search({"query": "x"})
    assert 'tell space "EEN" to focus' in run.osa()[0]


def test_incognito_space_env_beats_prefs(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"incognito_space": "EEN"})
    monkeypatch.setenv("HANDS_INCOGNITO_SPACE", "iitm")
    ht.web_search({"query": "x"})
    assert 'tell space "IITM" to focus' in run.osa()[0]


def test_incognito_space_empty_in_prefs_means_no_focus(run, tmp_path, monkeypatch):
    _prefs(tmp_path, monkeypatch, {"incognito_space": ""})
    ht.web_search({"query": "x"})
    assert "to focus" not in run.osa()[0]


def test_incognito_space_env_override_case_insensitive(run, monkeypatch):
    monkeypatch.setenv("HANDS_INCOGNITO_SPACE", "een")
    ht.web_search({"query": "x"})
    assert 'tell space "EEN" to focus' in run.osa()[0]


def test_incognito_space_name_is_escaped(run, monkeypatch, tmp_path):
    side = json.loads(FIXTURE.read_text())
    side["sidebar"]["containers"][1]["spaces"][4]["title"] = 'EEN "x" \\y'
    f = tmp_path / "side.json"
    f.write_text(json.dumps(side))
    monkeypatch.setenv("HANDS_ARC_SIDEBAR", str(f))
    monkeypatch.setenv("HANDS_INCOGNITO_SPACE", 'een "x" \\y')
    ht.web_search({"query": "x"})
    assert 'tell space "EEN \\"x\\" \\\\y" to focus' in run.osa()[0]


@pytest.mark.parametrize("sidebar", ["fixture", "missing"])
def test_unresolvable_incognito_space_falls_back_with_warning(run, monkeypatch, caplog, sidebar):
    if sidebar == "missing":
        monkeypatch.setenv("HANDS_ARC_SIDEBAR", "/nonexistent/x.json")
    else:
        monkeypatch.setenv("HANDS_INCOGNITO_SPACE", "Nope")
    with caplog.at_level("WARNING"):
        ht.web_search({"query": "x"})
    assert "searching without it" in caplog.text
    assert run.osa() == ["\n".join([
        'tell application "Arc"', "activate", *new_window(INC, "https://www.google.com/search?q=x")])]


def test_web_search_query_quote_cannot_break_script(run):
    ht.web_search({"query": 'a" & (do shell script "x") & "'})
    assert "do shell script" not in run.osa()[0].replace("%22", "")  # quote is URL-encoded


# ---- Sonora ----
@pytest.fixture
def clock(monkeypatch):
    t = [0.0]
    sleeps = []
    monkeypatch.setattr(ht, "CLOCK", lambda: t[0])
    monkeypatch.setattr(ht, "SLEEP", lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)))
    return sleeps


def test_play_song_argv_running(run, clock):
    ht.play({"query": "closer by august moon", "type": "song"})
    assert run.calls == [S + ["--json", "current"],
                         S + ["play", "--search", "closer by august moon", "--type", "song"]]
    assert clock == []


def test_sonora_launch_and_poll(run, clock):
    state = {"n": 0}

    def current(argv, timeout=10):
        if argv[1:] == ["--json", "current"]:
            state["n"] += 1
            return subprocess.CompletedProcess(argv, 0 if state["n"] >= 4 else 1, "", "down")
        return subprocess.CompletedProcess(argv, 0, "", "")
    ht.RUNNER = lambda argv, timeout=10: (run.calls.append(list(argv)), current(argv))[1]
    ht.play({"query": "x", "type": "artist"})
    assert run.calls[1] == ["open", "-g", "-a", "Sonora"]
    assert clock == [1, 1, 1] and run.calls[-1][:2] == S + ["play"]


def test_sonora_never_starts_times_out(run, clock):
    run.on(*S, "--json", "current", rc=1)
    with pytest.raises(hands.HandsError, match="did not start within 15 s"):
        ht.play({"query": "x"})
    assert sum(clock) == 15 and not any(c[1:2] == ["play"] for c in run.calls)


def test_playlist_existing_alias(run, clock):
    hands.set_alias("English", "spotify:playlist:abc")
    ht.play({"query": "english", "type": "playlist"})
    assert run.calls[-1] == S + ["play", "spotify:playlist:abc"]
    assert not any("search" in c for c in run.calls)


def test_playlist_own_hit_saved_and_played(run, clock):
    run.on(*S, "--json", "search", out=json.dumps(
        [{"kind": "playlist", "title": "English", "by": "Suprxsidh", "link": "spotify:playlist:z"}]))
    out = ht.play({"query": "English", "type": "playlist"})
    assert S + ["--json", "search", "-t", "playlist", "-n", "5", "English"] in run.calls
    assert run.calls[-1] == S + ["play", "spotify:playlist:z"]
    assert hands.get_alias("english") == "spotify:playlist:z" and "saved" in out


def test_playlist_someone_elses_asks(run, clock):
    run.on(*S, "--json", "search", out=json.dumps(
        {"results": [{"title": "English Hits", "by": "Stranger", "link": "spotify:playlist:q"}]}))
    ht.play({"query": "English", "type": "playlist"})
    assert hands.take_pending() == "Save English as English Hits by Stranger?"
    assert hands.get_alias("english") is None
    assert not any(c[1:2] == ["play"] for c in run.calls)


def test_playlist_user_env(run, clock, monkeypatch):
    monkeypatch.setenv("KAI_SPOTIFY_USER", "Other")
    run.on(*S, "--json", "search", out=json.dumps([{"title": "T", "by": "other", "link": "l1"}]))
    ht.play({"query": "t", "type": "playlist"})
    assert run.calls[-1] == S + ["play", "l1"]


def test_play_query_cannot_look_like_option(run, clock):
    with pytest.raises(hands.HandsError, match="cannot start"):
        ht.play({"query": "--volume"})


@pytest.mark.parametrize("args,argv", [
    ({"action": "next"}, ["next"]), ({"action": "prev"}, ["prev"]),
    ({"action": "resume"}, ["play"]),
    ({"action": "volume", "value": 40}, ["volume", "40"])])
def test_transport_argv(run, clock, args, argv):
    ht.transport(args)
    cur = [S + ["--json", "current"]]
    extra = cur if args["action"] in ("next", "prev", "resume") else []  # act-on-what-plays reads Sonora state
    if args["action"] == "prev":  # prev goes to the start first, so it lands one real song back
        assert run.calls == cur + extra + [S + ["seek", "0"], S + ["prev"]]
        return
    if args["action"] == "volume":  # an absolute level reads the level before and after (undo needs both)
        assert run.calls == cur + [S + ["volume"], S + argv, S + ["volume"]]
        return
    assert run.calls == cur + extra + [S + argv]


def test_transport_pause_does_not_launch(run, clock):
    run.on(*S, "--json", "current", rc=1)
    assert "not running" in ht.transport({"action": "pause"})
    assert run.calls[0] == S + ["--json", "current"] and ["pmset", "-g", "assertions"] in run.calls  # looked, found nothing
    assert not [c for c in run.calls if c[0] == "open"]  # and launched nothing
    run.replies.clear()
    ht.transport({"action": "pause"})
    assert run.calls[-1] == S + ["pause"]


def test_transport_volume_range(run, clock):
    with pytest.raises(hands.HandsError, match="0 to 100"):
        ht.transport({"action": "volume", "value": 400})


def test_transport_volume_never_opens_sonora(run, clock, monkeypatch):
    """Bug 2026-11-20: "volume 100" opened Sonora over YouTube and left the Mac volume alone."""
    from agentic_os import hands_mac
    monkeypatch.setattr(hands_mac, "RUNNER", run)
    run.on(*S, "--json", "current", rc=1)  # Sonora closed
    out = ht.transport({"action": "volume", "value": 100})
    assert not [c for c in run.calls if c[0] == "open"]
    assert any(c[0] == "osascript" and "set volume output volume 100\n" in c[2] for c in run.calls)
    assert "Mac volume" in out
    with pytest.raises(hands.HandsError, match="0 to 100"):
        ht.transport({"action": "volume", "value": 400})


# ---- projects ----
def test_antigravity_argv(run, tmp_path):
    ht.antigravity_open({"project": "Agentic OS"})
    assert run.calls == [["open", "-a", "Antigravity IDE", str(tmp_path / "proj" / "agentic-os")]]


def test_project_not_on_list(run):
    with pytest.raises(hands.HandsError, match="not on the list"):
        ht.antigravity_open({"project": "../../etc"})
    assert run.calls == []


def test_wezterm_spawns_in_running_window(run, monkeypatch, tmp_path):
    monkeypatch.setattr("agentic_os.builds._claude_binary", lambda: "/fake/claude")
    monkeypatch.setattr(ht._launcher, "wezterm_launch", lambda *a: pytest.fail("slow path used"))
    ht.claude_in_wezterm({"project": "agentic-os", "prompt": "run the tests", "_confirmed": True})
    folder = str(tmp_path / "proj" / "agentic-os")
    assert run.calls[0] == ["wezterm", "cli", "spawn", "--new-window", "--cwd", folder, "--",
                            "/fake/claude", "run the tests"]
    assert run.calls[1] == ["open", "-a", "WezTerm"]


def test_wezterm_uses_launcher(run, monkeypatch, tmp_path):
    run.on("wezterm", rc=1, err="no running instance")  # not running: fall back to the slow start
    got = []
    monkeypatch.setattr(ht._launcher, "wezterm_launch", lambda p, pr="": got.append((p, pr)) or (True, ""))
    ht.claude_in_wezterm({"project": "agentic-os", "prompt": "run the tests", "_confirmed": True})
    ht.claude_in_wezterm({"project": ""})
    assert got == [(str(tmp_path / "proj" / "agentic-os"), "run the tests"), (str(Path.home()), "")]
    with pytest.raises(hands.HandsError, match="cannot start"):
        ht.claude_in_wezterm({"project": "agentic-os", "prompt": "--dangerous"})


def test_wezterm_failure_raises(run, monkeypatch):
    run.on("wezterm", rc=1)
    monkeypatch.setattr(ht._launcher, "wezterm_launch", lambda p, pr="": (False, "boom"))
    with pytest.raises(hands.HandsError, match="boom"):
        ht.claude_in_wezterm({"project": "agentic-os"})


# ---- allowlist, validation, context ----
def test_context_lists_are_real(run):
    ctx = hands.build_context()
    assert ctx["apps"] == sorted(APPS)
    assert ctx["arc_spaces"] == ["Suprasidh", "IITM", "EEN"]
    assert ctx["top_apps"] == ["Gmail", "Google Calendar", "Inbox (5) - me@example.com - Gmail"]
    assert ctx["projects"] == ["agentic-os"]
    hands.set_alias("English", "l")
    assert hands.build_context()["aliases"] == ["english"]


@pytest.mark.parametrize("bad", ["a" * 201, "line\nbreak", "tab\there", "nul\x00", "del\x7f"])
def test_text_rejected(bad):
    with pytest.raises(hands.HandsError):
        hands.parse_reply(json.dumps({"steps": [{"tool": "open_app", "args": {"name": bad}}], "actions_heard": 1}))


def test_text_200_ok_and_prompt_longer_ok():
    hands.parse_reply(json.dumps({"steps": [{"tool": "open_app", "args": {"name": "a" * 200}}], "actions_heard": 1}))
    hands.parse_reply(json.dumps({"steps": [{"tool": "claude_in_wezterm",
                                             "args": {"project": "x", "prompt": "p" * 900}}],
                                  "actions_heard": 1}))


def test_run_allowlist_failure_is_one_line(run, monkeypatch, capsys):
    monkeypatch.setenv("KAI_STUB_BIN", "/nonexistent")
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps(
        {"steps": [{"tool": "open_app", "args": {"name": "Evil Thing"}}], "actions_heard": 1}))
    assert hands.run("open evil") == 0  # bad argument: one retry, then one question
    assert "not on the installed list" in capsys.readouterr().out


# ---- sonora_running and poll budget ----
def test_sonora_running_exit_codes(run):
    run.on(*S, "--json", "current", rc=0)
    assert ht.sonora_running() is True
    run.replies.clear()
    run.on(*S, "--json", "current", rc=1)
    assert ht.sonora_running() is False


def test_sonora_running_timeout_is_false(monkeypatch):
    def boom(argv, timeout=10):
        raise subprocess.TimeoutExpired(argv, timeout)
    monkeypatch.setattr(ht, "RUNNER", boom)
    assert ht.sonora_running() is False


def test_sonora_running_os_error_is_false(monkeypatch):
    def boom(argv, timeout=10):
        raise FileNotFoundError(2, "no such file")
    monkeypatch.setattr(ht, "RUNNER", boom)
    assert ht.sonora_running() is False


def test_poll_never_overruns_budget(monkeypatch):
    t = [0.0]
    log = []  # (clock at call, timeout) for each `current` call
    started = []

    def runner(argv, timeout=10):
        if argv[:2] == ["open", "-g"]:
            started.append(t[0])
            return subprocess.CompletedProcess(argv, 0, "", "")
        log.append((t[0], timeout))
        t[0] += timeout  # worst case: each call uses its whole timeout
        raise subprocess.TimeoutExpired(argv, timeout)
    monkeypatch.setattr(ht, "RUNNER", runner)
    monkeypatch.setattr(ht, "CLOCK", lambda: t[0])
    monkeypatch.setattr(ht, "SLEEP", lambda s: t.__setitem__(0, t[0] + s))
    with pytest.raises(hands.HandsError, match="did not start"):
        ht.ensure_sonora()
    polls = [(at, to) for at, to in log if at >= started[0]]
    assert polls and all(at + to <= started[0] + 15 + 1e-9 for at, to in polls)
    assert t[0] - started[0] <= 15 + 1e-9


# ---- Arc live-test fixes: home URLs and host match ----
@pytest.mark.parametrize("raw,home", [
    ("https://mail.google.com/mail/u/0/#inbox/FMfcgzXYZ", "https://mail.google.com/mail/u/0/"),
    ("https://mail.google.com/mail/u/2/?tab=rm", "https://mail.google.com/mail/u/2/"),
    ("https://mail.google.com/", "https://mail.google.com/mail/u/0/"),
    ("https://calendar.google.com/calendar/u/1/r/week/2026/1/1", "https://calendar.google.com/calendar/u/1/r"),
    ("https://calendar.google.com/", "https://calendar.google.com/calendar/u/0/r"),
    ("https://gemini.google.com/app/abc123?x=1", "https://gemini.google.com/"),
    ("http://www.netflix.com/watch/81234", "http://www.netflix.com/"),
])
def test_home_url(raw, home):
    assert ht.home_url(raw) == home


def test_top_app_deep_link_opens_home(run):
    ht.arc_open({"space": "Suprasidh", "item": "gmail"})  # saved URL is a deep email link
    assert 'make new tab with properties {URL:"https://mail.google.com/mail/u/0/"}' in run.osa()[0]
    assert "FMfcgz" not in run.osa()[0]


def test_calendar_home_url(run):
    ht.arc_open({"space": "", "item": "calendar"})
    assert 'tell space "Suprasidh" to focus' in run.osa()[0]
    assert '{URL:"https://calendar.google.com/calendar/u/0/r"}' in run.osa()[0]


def test_host_match_when_title_changes(run):
    # personal Gmail title is "Inbox (5) - ... - Gmail": item "mail" still finds it by host
    ht.arc_open({"space": "Suprasidh", "item": "mail"})
    assert "mail/u/0/" in run.osa()[0]


def test_sites_table_unknown_host_no_match(run):
    with pytest.raises(hands.HandsError, match="not found"):
        ht.arc_open({"space": "", "item": "gemini"})  # fixture has no Gemini


# ---- Sonora not ready after launch ----
NOT_SIGNED = "sonora: no provider is signed in"


def test_not_ready_twice_then_success(run, clock):
    seq = [(1, NOT_SIGNED), (1, NOT_SIGNED), (0, "")]
    ht.RUNNER = lambda argv, timeout=10: _seq_runner(run, seq, argv)
    assert ht._sonora_do("play", "x") == ""
    assert clock == [1, 1] and len(run.calls) == 3


def _seq_runner(run, seq, argv):
    run.calls.append(list(argv))
    rc, err = seq.pop(0)
    return subprocess.CompletedProcess(argv, rc, "", err)


def test_not_ready_forever_gives_clear_message_at_deadline(run, clock, monkeypatch):
    t = [0.0]
    monkeypatch.setattr(ht, "CLOCK", lambda: t[0])
    monkeypatch.setattr(ht, "SLEEP", lambda s: t.__setitem__(0, t[0] + s))
    run.on(*S, "play", rc=1, err=NOT_SIGNED)
    with pytest.raises(hands.HandsError, match="open but not signed in yet. Try again in a few seconds."):
        ht._sonora_do("play", "x")
    assert 19 <= t[0] <= 20 and len(run.calls) <= 21


def test_did_not_answer_also_retries(run, clock):
    seq = [(1, "sonora: Sonora did not answer"), (0, "")]
    ht.RUNNER = lambda argv, timeout=10: _seq_runner(run, seq, argv)
    ht._sonora_do("next")
    assert clock == [1]


def test_unrelated_error_does_not_retry(run, clock):
    run.on(*S, "play", rc=1, err="sonora: boom\nmore")
    with pytest.raises(hands.HandsError, match="sonora play failed: sonora: boom"):
        ht._sonora_do("play", "x")
    assert len(run.calls) == 1 and clock == []


@pytest.mark.parametrize("action", ["pause", "next"])
def test_transport_retries_not_ready(run, clock, action):
    seq = [(1, NOT_SIGNED), (0, "")]

    def runner(argv, timeout=10):
        run.calls.append(list(argv))
        if argv[1:] == [action]:
            rc, err = seq.pop(0)
            return subprocess.CompletedProcess(argv, rc, "", err)
        return subprocess.CompletedProcess(argv, 0, "", "")
    ht.RUNNER = runner
    ht.transport({"action": action})
    assert clock == [1] and sum(1 for c in run.calls if c[1:] == [action]) == 2


# ---- playlist pick rule ----
def hit(title, by, link):
    return {"kind": "playlist", "title": title, "by": by, "link": link}


def play_pl(run, hits, query="Discover Weekly"):
    run.on(*S, "--json", "search", out=json.dumps(hits))
    return ht.play({"query": query, "type": "playlist"})


def test_own_playlist_beats_spotify_with_same_title(run, clock):
    play_pl(run, [hit("Discover Weekly", "Spotify", "l-sp"), hit("discover weekly", "Suprxsidh", "l-me")])
    assert run.calls[-1] == S + ["play", "l-me"]


def test_spotify_beats_stranger(run, clock):
    out = play_pl(run, [hit("Discover Weekly", "Stranger", "l-x"), hit("Discover Weekly", "Spotify", "l-sp")])
    assert run.calls[-1] == S + ["play", "l-sp"]
    assert out == "playing Discover Weekly by Spotify (saved as alias 'discover weekly')"
    assert hands.get_alias("discover weekly") == "l-sp"  # alias saved on take


def test_single_exact_stranger_is_taken(run, clock):
    play_pl(run, [hit("Discover Weekly", "Stranger", "l-x"), hit("Discover Weekly Mix", "Other", "l-y")])
    assert run.calls[-1] == S + ["play", "l-x"]


def test_two_exact_strangers_ask(run, clock):
    play_pl(run, [hit("Discover Weekly", "A", "l1"), hit("Discover Weekly", "B", "l2")])
    assert hands.take_pending() == "Save Discover Weekly as Discover Weekly by A?"
    assert not any(c[1:2] == ["play"] for c in run.calls) and hands.get_alias("discover weekly") is None


def test_no_exact_title_asks(run, clock):
    play_pl(run, [hit("Discover Weekly Mix", "Spotify", "l1")])
    assert hands.take_pending() == "Save Discover Weekly as Discover Weekly Mix by Spotify?"
    assert not any(c[1:2] == ["play"] for c in run.calls)


def test_title_compare_ignores_case_and_punctuation(run, clock):
    play_pl(run, [hit("Discover  Weekly!", "Spotify", "l-sp")], query="discover, weekly")
    assert run.calls[-1] == S + ["play", "l-sp"]


# ---- sites with saved defaults open logged in, whichever tool (2026-11-20) ----
def test_open_url_site_with_defaults_opens_in_its_space_on_profile(run, monkeypatch, tmp_path):
    """Netflix fell off the sidebar; open_url sent it to a logged-out incognito window."""
    prefs = tmp_path / "prefs.json"
    prefs.write_text(json.dumps({"incognito_space": "IITM", "netflix.com": {
        "space": "Suprasidh", "profile": "Parents", "profiles": {"Parents": "PAR1", "Kids": "KID2"},
        "profile_url": "https://www.netflix.com/SwitchProfile?tkn={id}"}}))
    monkeypatch.setenv("HANDS_PREFS", str(prefs))
    out = ht.open_url({"url": "https://www.netflix.com"})
    s = run.osa()[0]
    assert "incognito:true" not in s and 'tell space "Suprasidh" to focus' in s
    assert "SwitchProfile?tkn=PAR1" in s and "Parents" in out
    ht.open_url({"url": "https://www.netflix.com", "profile": "kids"})
    assert "tkn=KID2" in run.osa()[1]


def test_open_url_without_defaults_stays_incognito(run):
    ht.open_url({"url": "https://www.youtube.com/@mkbhd"})
    assert "incognito:true" in run.osa()[0]


def test_transport_next_repeats_value_times(run, clock, monkeypatch):
    monkeypatch.setattr(ht.time, "sleep", lambda s: None)
    ht.transport({"action": "next", "value": 2})
    assert run.calls.count(S + ["next"]) == 2


def test_transport_next_count_range(run, clock):
    with pytest.raises(hands.HandsError, match="1 to 10"):
        ht.transport({"action": "next", "value": 50})
