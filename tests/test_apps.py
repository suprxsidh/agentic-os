"""Kai app updater: stubbed brew/gh/pgrep, temp app plists. No installs, no network."""
import json
import plistlib
from datetime import date
from pathlib import Path

import pytest

from agentic_os import apps, record
from test_record import Chain, brain  # noqa: F401

TODAY = date(2026, 11, 11)


def make_app(base: Path, name: str, version: str) -> Path:
    p = base / f"{name}.app" / "Contents"
    p.mkdir(parents=True, exist_ok=True)
    (p / "Info.plist").write_bytes(plistlib.dumps(
        {"CFBundleShortVersionString": version, "CFBundleIdentifier": f"com.x.{name.lower()}"}))
    return base / f"{name}.app"


class Stub:
    """Fake RUN: scripted outputs by command prefix; records every call."""
    def __init__(self):
        self.calls: list[list[str]] = []
        self.rules: list[tuple[list[str], tuple[int, str, str], object]] = []

    def on(self, prefix, rc=0, out="", err="", effect=None):
        self.rules.append((prefix, (rc, out, err), effect))

    def __call__(self, cmd, timeout=0):
        self.calls.append(list(cmd))
        for prefix, res, effect in self.rules:
            if cmd[:len(prefix)] == prefix:
                if effect:
                    effect()
                return res
        return (1, "", "")  # pgrep: not running; unknown: failure

    def ran(self, *prefix):
        return any(c[:len(prefix)] == list(prefix) for c in self.calls)


@pytest.fixture
def env(tmp_path, monkeypatch, brain):
    monkeypatch.setenv("KAI_APPS_FILE", str(tmp_path / "apps.json"))
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path / "state"))
    sonora = make_app(tmp_path, "Sonora", "0.47.0")
    vor = make_app(tmp_path, "Vorssaint", "3.4.4")
    gh = make_app(tmp_path, "Ghapp", "1.0.0")
    reg = [
        {"name": "Sonora", "aliases": ["sonora"], "method": "brew", "cask": "sonora",
         "repo": "sonorahq/sonora", "app_path": str(sonora), "bundle_id": ""},
        {"name": "Vorssaint", "aliases": ["vorssaint"], "method": "manual", "repo": "",
         "app_path": str(vor), "bundle_id": "com.vorssaint.utils"},
        {"name": "Ghapp", "aliases": ["ghapp"], "method": "github", "repo": "me/ghapp",
         "app_path": str(gh), "bundle_id": ""},
    ]
    (tmp_path / "apps.json").write_text(json.dumps(reg))
    stub = Stub()
    monkeypatch.setattr(apps, "RUN", stub)
    return brain, stub, tmp_path


def ask(brain, text):
    """The room router picks the kind and the app. These tests call the apps functions it
    calls, with the same plain inputs, so the apps code stays checked."""
    if text in ("yes", "no"):
        return apps.answer_pending(brain, text, TODAY)
    if text.startswith("update "):
        return apps.start_update(brain, text[7:], text)
    return apps.check_all(brain)


def add(brain, name, how="", value=""):
    return apps.add_app(brain, name, how, value)


def test_seed_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_APPS_FILE", str(tmp_path / "new" / "apps.json"))
    got = apps.load_apps(tmp_path)
    assert [a["name"] for a in got] == ["Sonora", "Vorssaint"]
    assert got[1]["method"] == "manual" and got[0]["cask"] == "sonora"
    assert (tmp_path / "new" / "apps.json").exists()


def test_version_compare():
    assert apps.is_newer("0.48.1", "0.47.0") and apps.is_newer("v1.10", "1.9")
    assert not apps.is_newer("0.47.0", "0.47.0") and not apps.is_newer("0.9", "0.47.0")
    assert not apps.is_newer("", "1.0")


def test_installed_version_from_plist(env):
    brain, stub, tmp = env
    assert apps.installed_version(apps.load_apps(brain)[0]) == "0.47.0"
    assert apps.installed_version({"app_path": str(tmp / "nope.app")}) == ""


def test_outdated_check(env):
    brain, stub, tmp = env
    stub.on(["brew", "outdated", "--cask", "--verbose"], out="sonora (0.47.0) != 0.48.1\n")
    stub.on(["brew", "outdated", "--cask", "--greedy"], out="sonora\nfoo\nbar\n")
    stub.on(["gh", "release", "view"], out=json.dumps(
        {"tagName": "v1.0.0", "publishedAt": "x", "assets": []}))
    note = apps.check_all(brain)["note"]
    assert "Sonora: 0.47.0 installed, 0.48.1 available." in note
    assert "Vorssaint: check Vorssaint yourself." in note
    assert "Ghapp: current at 1.0.0." in note
    assert "2 other casks are outdated." in note
    assert not stub.ran("brew", "update") and not stub.ran("brew", "upgrade")


def test_check_phrases(env):
    brain, stub, _ = env
    for t in ("any app updates", "check my apps"):
        assert "Sonora" in ask(brain, t)["note"]


def test_brew_error_is_reported(env):
    brain, stub, _ = env
    stub.on(["brew", "outdated", "--cask", "--verbose"], rc=2, err="boom\n")
    assert "could not check. brew failed (exit 2): boom" in ask(brain, "check my apps")["note"]


def test_update_confirm_flow_success(env):
    brain, stub, tmp = env
    stub.on(["brew", "outdated", "--cask", "--verbose"], out="sonora (0.47.0) != 0.48.1\n")
    stub.on(["pgrep"], rc=0, out="123\n")
    r = ask(brain, "update sonora")
    assert "0.47.0 installed, 0.48.1 available." in r["note"] and "running" in r["note"]
    assert r["note"].endswith("Update now? yes/no")
    assert not stub.ran("brew", "upgrade")  # nothing before the yes

    def bump():
        make_app(tmp, "Sonora", "0.48.1")
    stub.on(["brew", "upgrade", "--cask", "sonora"], rc=0, effect=bump)
    r2 = ask(brain, "yes")
    assert "Sonora is now 0.48.1 (was 0.47.0)" in r2["note"] and "Reopen Sonora? yes/no" in r2["note"]
    rows = record.read_ledger(brain)
    assert rows[-1]["kind"] == "fact" and rows[-1]["quote"] == "update sonora"
    log = (brain / "kai" / "apps.md").read_text()
    assert "Sonora 0.47.0 -> 0.48.1" in log
    stub.on(["open", "-a"], rc=0)
    r3 = ask(brain, "yes")
    assert r3["note"] == "Sonora reopened." and stub.ran("open", "-a")


def test_update_failure_exit_code(env):
    brain, stub, _ = env
    stub.on(["brew", "outdated", "--cask", "--verbose"], out="sonora (0.47.0) != 0.48.1\n")
    ask(brain, "update sonora")
    stub.on(["brew", "upgrade", "--cask", "sonora"], rc=1, err="Error: download failed\n")
    note = ask(brain, "yes")["note"]
    assert "failed (exit 1)" in note and "stays at 0.47.0" in note and "is now" not in note
    assert record.read_ledger(brain) == []


def test_exit_zero_but_version_unchanged_is_not_success(env):
    brain, stub, _ = env
    stub.on(["brew", "outdated", "--cask", "--verbose"], out="sonora (0.47.0) != 0.48.1\n")
    ask(brain, "update sonora")
    stub.on(["brew", "upgrade", "--cask", "sonora"], rc=0)
    note = ask(brain, "yes")["note"]
    assert "I do not call that updated" in note and "is now" not in note
    assert record.read_ledger(brain) == []


def test_no_drops_the_update(env):
    brain, stub, _ = env
    stub.on(["brew", "outdated", "--cask", "--verbose"], out="sonora (0.47.0) != 0.48.1\n")
    ask(brain, "update sonora")
    assert ask(brain, "no")["note"] == "Okay, I leave it."
    assert not stub.ran("brew", "upgrade")
    assert apps.pending_load(brain) is None


def test_current_app_asks_nothing(env):
    brain, stub, _ = env
    r = ask(brain, "update sonora")
    assert "current at 0.47.0" in r["note"] and apps.pending_load(brain) is None


def test_manual_app_message(env):
    brain, stub, _ = env
    r = ask(brain, "update vorssaint")
    assert "check Vorssaint yourself" in r["note"].lower().replace("check vorssaint", "check Vorssaint")
    assert apps.pending_load(brain) is None and not stub.ran("brew", "upgrade")


def test_github_two_yes_flow(env):
    brain, stub, tmp = env
    rel = {"tagName": "v1.2.0", "publishedAt": "x",
           "assets": [{"name": "notes.txt"}, {"name": "Ghapp.zip"}]}
    stub.on(["gh", "release", "view"], out=json.dumps(rel))
    r = ask(brain, "update ghapp")
    assert "1.0.0 installed, 1.2.0 available" in r["note"]

    def download():
        d = Path(stub.calls[-1][stub.calls[-1].index("--dir") + 1])
        (d / "Ghapp.zip").write_bytes(b"x" * 2_000_000)
    stub.on(["gh", "release", "download"], effect=download)
    r2 = ask(brain, "yes")
    assert "Ghapp.zip (2.0 MB)" in r2["note"] and "yes/no" in r2["note"]
    assert not (tmp / "_app-backup").exists()

    def unzip():
        out = Path(stub.calls[-1][-1])
        make_app(out, "Ghapp", "1.2.0")
    stub.on(["ditto", "-x", "-k"], effect=unzip)
    stub.on(["open", "-a"], rc=0)
    stub.on(["codesign"], rc=0)
    r3 = ask(brain, "yes")
    assert "Ghapp is now 1.2.0 (was 1.0.0)" in r3["note"]
    backups = list((brain / "_app-backup").rglob("Ghapp.app"))
    assert len(backups) == 1  # old app kept, never deleted


def test_github_no_asset(env):
    brain, stub, _ = env
    stub.on(["gh", "release", "view"], out=json.dumps(
        {"tagName": "v2.0", "publishedAt": "x", "assets": [{"name": "src.tar.gz"}]}))
    r = ask(brain, "update ghapp")
    assert "no .dmg or .zip" in r["note"] and apps.pending_load(brain) is None


def test_add_manual(env):
    brain, stub, tmp = env
    r = add(brain, "Foo")
    assert r["note"].startswith("How does Foo update?")
    r2 = add(brain, "Foo", "manual")
    assert "added as manual" in r2["note"]
    foo = [a for a in apps.load_apps(brain) if a["name"] == "Foo"][0]
    assert foo["method"] == "manual" and not stub.ran("gh", "search")


def test_add_brew_and_repo(env):
    brain, stub, _ = env
    add(brain, "Bar")
    assert "Homebrew cask barcask" in add(brain, "Bar", "brew", "barcask")["note"]
    add(brain, "Baz")
    assert "GitHub repo me/baz" in add(brain, "Baz", "github", "me/baz")["note"]
    got = {a["name"]: a for a in apps.load_apps(brain)}
    assert got["Bar"]["cask"] == "barcask" and got["Baz"]["repo"] == "me/baz"


def test_add_by_name_searches_then_confirms(env):
    brain, stub, _ = env
    stub.on(["gh", "search", "repos"], out=json.dumps([{"fullName": "me/qux", "description": "d"}]))
    add(brain, "Qux")
    r = add(brain, "Qux", "github", "qux")
    assert "me/qux" in r["note"] and "yes/no" in r["note"]
    assert "GitHub repo me/qux" in ask(brain, "yes")["note"]


def test_update_of_unlisted_app_changes_nothing(env):
    brain, stub, _ = env
    r = apps.start_update(brain, "the board", "update the board")
    assert "not on my app list" in r["note"] and apps.pending_load(brain) is None
    assert not stub.ran("brew", "upgrade")


def test_find_app_is_exact_not_a_text_search(env):
    brain, _, _ = env
    reg = apps.load_apps(brain)
    assert apps.find_app(reg, "Sonora")["name"] == "Sonora"
    assert apps.find_app(reg, "update sonora please") is None


# ---- signature check before the swap ----
def _to_replace(env):
    brain, stub, tmp = env
    rel = {"tagName": "v1.2.0", "publishedAt": "x", "assets": [{"name": "Ghapp.zip"}]}
    stub.on(["gh", "release", "view"], out=json.dumps(rel))
    ask(brain, "update ghapp")

    def download():
        d = Path(stub.calls[-1][stub.calls[-1].index("--dir") + 1])
        (d / "Ghapp.zip").write_bytes(b"x" * 1000)
    stub.on(["gh", "release", "download"], effect=download)
    ask(brain, "yes")
    stub.on(["ditto", "-x", "-k"], effect=lambda: make_app(Path(stub.calls[-1][-1]), "Ghapp", "1.2.0"))
    stub.on(["open", "-a"], rc=0)
    return brain, stub, tmp


class SigStub(Stub):
    def __init__(self, old_id, new_id, verify_rc=0):
        super().__init__()
        self.old_id, self.new_id, self.verify_rc = old_id, new_id, verify_rc

    def __call__(self, cmd, timeout=0):
        if cmd[:2] == ["codesign", "-dv"]:
            self.calls.append(list(cmd))
            i = self.new_id if "kai-app-new-" in cmd[-1] else self.old_id
            return (0, "", f"TeamIdentifier={i or 'not set'}\n")
        if cmd[:2] == ["codesign", "--verify"]:
            self.calls.append(list(cmd))
            return (self.verify_rc, "", "bad" if self.verify_rc else "")
        return super().__call__(cmd, timeout)


def _setup(env, monkeypatch, old_id, new_id, verify_rc=0):
    brain, stub, tmp = env
    sig = SigStub(old_id, new_id, verify_rc)
    sig.rules = stub.rules
    sig.calls = stub.calls
    monkeypatch.setattr(apps, "RUN", sig)
    return _to_replace((brain, sig, tmp))


def test_sig_same_team_passes(env, monkeypatch):
    brain, stub, tmp = _setup(env, monkeypatch, "TEAM1", "TEAM1")
    r = ask(brain, "yes")
    assert "Ghapp is now 1.2.0" in r["note"] and "ad-hoc" not in r["note"]


def test_sig_bad_verify_refuses_and_keeps_app(env, monkeypatch):
    brain, stub, tmp = _setup(env, monkeypatch, "TEAM1", "TEAM1", verify_rc=1)
    r = ask(brain, "yes")
    assert r["note"] == "The new version failed the signature check. Nothing changed."
    assert installed_ver(tmp) == "1.0.0" and not (brain / "_app-backup").exists()


def test_sig_team_mismatch_refuses(env, monkeypatch):
    brain, stub, tmp = _setup(env, monkeypatch, "TEAM1", "EVIL2")
    r = ask(brain, "yes")
    assert "TEAM1" in r["note"] and "EVIL2" in r["note"] and "Nothing changed" in r["note"]
    assert installed_ver(tmp) == "1.0.0" and not (brain / "_app-backup").exists()


def test_sig_adhoc_installed_passes_with_note(env, monkeypatch):
    brain, stub, tmp = _setup(env, monkeypatch, "", "TEAM9")
    r = ask(brain, "yes")
    assert "Ghapp is now 1.2.0" in r["note"] and "ad-hoc signed" in r["note"]


def test_sig_check_runs_before_swap(env, monkeypatch):
    brain, stub, tmp = _setup(env, monkeypatch, "TEAM1", "TEAM1")
    seen = []
    real = apps.shutil.move
    monkeypatch.setattr(apps.shutil, "move",
                        lambda a, b: (seen.append(any(c[:2] == ["codesign", "--verify"] for c in stub.calls)),
                                      real(a, b))[1])
    ask(brain, "yes")
    assert seen and all(seen)


def installed_ver(tmp):
    return apps.installed_version({"app_path": str(tmp / "Ghapp.app")})
