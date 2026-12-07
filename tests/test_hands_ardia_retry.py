"""Ardia-only browser hand: 3 tries, no duplicate tab, one alert on failure, Arc only with HANDS_ARC_FALLBACK=1."""
import json
import subprocess

import pytest

from agentic_os import hands_media, hands_tools as ht
from agentic_os.hands_store import ArgError, HandsError

URL = "https://example.com/?kai=retry"
PROFILES = [{"id": "default", "name": "Suprasidh"}]


class Ardia:
    """Fake runner. `plan` has one entry per `tabs open`: ok, fail, ghost (id, no tab), wrong (wrong host) or
    err_tab (tab appears, command errors). `down` = number of `tabs --json` calls that fail first."""

    def __init__(self, plan, down=0):
        self.plan, self.down, self.calls, self.tabs, self.n = list(plan), down, [], [], 0

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        if argv[0] == "osascript":
            return subprocess.CompletedProcess(argv, 0, "", "")
        a = argv[1:]
        if a[:2] == ["tabs", "--json"]:
            if self.down:
                self.down -= 1
                return subprocess.CompletedProcess(argv, 1, "", "down")
            tree = {"profiles": PROFILES, "windows": [{"spaces": [{"profileName": "Suprasidh", "topApps": [],
                    "pinned": [], "tabs": self.tabs}]}]}
            return subprocess.CompletedProcess(argv, 0, json.dumps(tree), "")
        if a[:2] == ["tabs", "open"]:
            how = self.plan.pop(0) if self.plan else "fail"
            self.n += 1
            tid = f"t-{self.n}"
            tab = {"type": "tab", "id": tid, "url": URL, "title": ""}
            if how == "ok":
                self.tabs.append(tab)
            elif how == "wrong":
                self.tabs.append({**tab, "url": "https://other.example.org/"})
            elif how == "err_tab":
                self.tabs.append(tab)
                return subprocess.CompletedProcess(argv, 1, "", "boom")
            if how == "fail":
                return subprocess.CompletedProcess(argv, 1, "", "boom")
            return subprocess.CompletedProcess(argv, 0, json.dumps({"results": [{"tabs": [tid]}]}), "")
        if a[:2] == ["tabs", "close"]:
            self.tabs[:] = [t for t in self.tabs if t["id"] != a[2]]
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def opens(self):
        return [c for c in self.calls if c[1:3] == ["tabs", "open"]]

    def closes(self):
        return [c[-1] for c in self.calls if c[1:3] == ["tabs", "close"]]

    def osa(self):
        return [c for c in self.calls if c[0] == "osascript"]


@pytest.fixture
def env(tmp_path, monkeypatch):
    sock = tmp_path / "ArdiaControl.sock"
    sock.write_text("")
    monkeypatch.delenv("HANDS_ARDIA", raising=False)
    monkeypatch.delenv("HANDS_ARC_FALLBACK", raising=False)
    monkeypatch.setenv("HANDS_ARDIA_SOCK", str(sock))
    monkeypatch.setenv("HANDS_ARDIA_BIN", "ardia")
    monkeypatch.setenv("HANDS_PREFS", str(tmp_path / "none.json"))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "p.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "a.json"))
    sleeps, alerts = [], []
    monkeypatch.setattr(ht, "SLEEP", sleeps.append)
    monkeypatch.setattr(ht, "NOTIFY", alerts.append)

    def use(r):
        monkeypatch.setattr(ht, "RUNNER", r)
        return r
    return use, sleeps, alerts


def test_success_on_attempt_2(env):
    use, sleeps, alerts = env
    r = use(Ardia(["fail", "ok"]))
    assert ht.open_url({"url": URL, "normal": True}).startswith("opened")
    assert len(r.opens()) == 2 and sleeps == [1] and alerts == []


def test_success_on_attempt_3(env):
    use, sleeps, alerts = env
    r = use(Ardia(["fail", "ghost", "ok"]))
    assert ht.open_url({"url": URL, "normal": True}).startswith("opened")
    assert len(r.opens()) == 3 and [x for x in sleeps if x >= 1] == [1, 2] and alerts == []


def test_three_failures_raise_once_and_alert_once(env):
    use, sleeps, alerts = env
    r = use(Ardia(["fail", "fail", "fail"]))
    with pytest.raises(HandsError) as ei:
        ht.open_url({"url": URL, "normal": True})
    msg = str(ei.value)
    assert "Try 1:" in msg and "Try 2:" in msg and "Try 3:" in msg
    assert len(r.opens()) == 3 and sleeps == [1, 2]
    assert alerts == [ht.ALERT_TEXT] and "http" not in alerts[0]
    assert not r.osa()  # Arc is off


def test_ardia_down_each_try_calls_ensure_up(env, monkeypatch, tmp_path):
    use, sleeps, alerts = env
    monkeypatch.setenv("HANDS_ARDIA_SOCK", str(tmp_path / "missing.sock"))
    r = use(Ardia(["ok"]))
    with pytest.raises(HandsError) as ei:
        ht.open_url({"url": URL, "normal": True})
    assert str(ei.value).count("Ardia is down") == 3
    assert len([c for c in r.calls if c[:3] == ["open", "-a", "Ardia"]]) == 3
    assert alerts == [ht.ALERT_TEXT] and not r.osa() and not r.opens()


def test_retry_reuses_tab_it_already_opened(env):
    use, sleeps, alerts = env
    r = use(Ardia(["err_tab", "ok"]))  # try 1 made a tab but errored
    ht.open_url({"url": URL, "normal": True})
    assert len(r.opens()) == 1 and len(r.tabs) == 1  # no second tab


def test_unverified_wrong_host_tab_is_closed_before_retry(env):
    use, sleeps, alerts = env
    r = use(Ardia(["wrong", "ok"]))
    ht.open_url({"url": URL, "normal": True})
    assert r.closes() == ["t-1"] and len(r.opens()) == 2
    assert [t["id"] for t in r.tabs] == ["t-2"]


def test_no_arc_call_when_fallback_off(env, monkeypatch, tmp_path):
    use, sleeps, alerts = env
    monkeypatch.setenv("HANDS_ARDIA_SOCK", str(tmp_path / "missing.sock"))
    r = use(Ardia([]))
    for call in (lambda: ht.open_url({"url": URL, "normal": True}),
                 lambda: ht.web_search({"query": "x"}),
                 lambda: ht._tab_in_space("Suprasidh", URL)):
        with pytest.raises(HandsError):
            call()
    assert not r.osa()


def test_arc_used_only_when_flag_on(env, monkeypatch, tmp_path):
    use, sleeps, alerts = env
    monkeypatch.setenv("HANDS_ARDIA_SOCK", str(tmp_path / "missing.sock"))
    monkeypatch.setenv("HANDS_ARC_FALLBACK", "1")
    r = use(Ardia([]))
    ht.open_url({"url": URL, "normal": True})
    assert r.osa() and alerts == []


def test_alert_failure_is_swallowed(env, monkeypatch):
    use, sleeps, alerts = env

    def boom(text):
        raise OSError("no notifier")
    monkeypatch.setattr(ht, "NOTIFY", boom)
    use(Ardia(["fail", "fail", "fail"]))
    with pytest.raises(HandsError, match="after 3 tries"):
        ht.open_url({"url": URL, "normal": True})


def test_bad_url_not_retried(env):
    use, sleeps, alerts = env
    r = use(Ardia([]))
    with pytest.raises(ArgError):
        ht.open_url({"url": "ftp://example.com/x"})
    assert not r.opens() and sleeps == [] and alerts == []


def test_unknown_profile_not_retried(env):
    use, sleeps, alerts = env
    r = use(Ardia(["ok"]))
    with pytest.raises(HandsError, match="no Ardia profile"):
        ht._tab_in_space("Nope", URL)
    assert not r.opens() and sleeps == [] and alerts == []


def test_media_state_retries_then_succeeds(env):
    use, sleeps, alerts = env
    r = use(Ardia([], down=1))
    assert hands_media.browser_tabs(ht._run) == []  # 1st read fails, 2nd answers: no video tab
    assert sleeps == [1] and alerts == []


def test_media_state_three_failures_alert_once_and_no_arc(env):
    use, sleeps, alerts = env
    r = use(Ardia([], down=99))
    assert hands_media.browser_tabs(ht._run) is None
    assert sleeps and alerts == [ht.ALERT_TEXT] and not r.osa()
