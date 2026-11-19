"""Room v2 block R1: the router kinds that came back after block E: open, inbox_answer, tonight,
alias, app_check, app_update, app_add, open_app, and the app confirm. Plus the honesty output
check and the one-line status reply. A fake model, fake launchers and fake commands only."""
import json
import plistlib
from datetime import date

import pytest

from agentic_os import apps, evening, inbox, managers, meeting, record, room_actions, room_router
from test_apps import Stub, make_app
from test_room_v2_jobs import Model, T, brain, logdir, say, spawns  # noqa: F401


def router_user(m):
    """The user text of the router call (the first call is the index summarizer)."""
    return next(c[2] for c in m.calls if c[1].startswith("You are Kai, Suprasidh's companion"))


def router_calls(m):
    return [c for c in m.calls if c[1].startswith("You are Kai, Suprasidh's companion")]


def ledger(brain, kind=None):
    return [r for r in record.read_ledger(brain) if kind is None or r["kind"] == kind]


# ---- 1. open ---------------------------------------------------------------------------------
@pytest.fixture
def opened(monkeypatch):
    calls = []
    monkeypatch.setattr(room_actions, "LAUNCHER", lambda path, prompt="": calls.append((path, prompt)) or (True, ""))
    return calls


def test_open_launches_the_project_folder(brain, opened, tmp_path):
    res, _ = say(brain, [{"project": "alpha", "kind": "open", "text": "open alpha"}], "open alpha")
    assert "Opened alpha in a WezTerm window" in res["answers"]["alpha"]
    assert len(opened) == 1 and str(tmp_path / "alpha") in opened[0][1] + opened[0][0]


def test_open_unknown_project_and_missing_folder_open_nothing(brain, opened, monkeypatch, tmp_path):
    res, _ = say(brain, [{"project": "nope", "kind": "open", "text": "open nope"}], "open nope")
    assert "unknown project" in res["note"] and opened == []  # the router retries, then gives up
    monkeypatch.setattr(managers, "project_paths", lambda r: {"alpha": str(tmp_path / "gone")})
    res, _ = say(brain, [{"project": "alpha", "kind": "open", "text": "open alpha"}], "open alpha")
    assert "no folder" in res["answers"]["alpha"] and opened == []


def test_open_work_project_never_launches(brain, opened):
    res, _ = say(brain, [{"project": "videosearch", "kind": "open", "text": "open it"}], "x")
    assert "work" in res["note"] and opened == []


def test_open_launch_failure_is_told(brain, monkeypatch):
    monkeypatch.setattr(room_actions, "LAUNCHER", lambda path, prompt="": (False, "no wezterm"))
    res, _ = say(brain, [{"project": "alpha", "kind": "open", "text": "open alpha"}], "x")
    assert "could not open it (no wezterm)" in res["answers"]["alpha"]


# ---- 2. just do it = confirm of the newest waiting plan -------------------------------------
def test_prompt_maps_just_do_it_to_newest_confirm(brain):
    system, user = room_router.build_prompt(brain, T, "just do it", Model())
    assert "just do it" in system and "NEWEST" in system
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}], "q")
    say(brain, [{"project": "beta", "kind": "plan_job", "text": "add a sail"}], "q")
    _, user = room_router.build_prompt(brain, T, "just do it", Model())
    rows = [ln for ln in user.splitlines() if "[build]" in ln]
    assert len(rows) == 2 and rows[-1].startswith("- beta")  # oldest first, newest last


def test_just_do_it_starts_only_the_newest_plan(brain, spawns):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}], "q")
    say(brain, [{"project": "beta", "kind": "plan_job", "text": "add a sail"}], "q")
    say(brain, [{"project": "beta", "kind": "confirm", "what": "build", "text": "yes"}], "just do it")
    assert len(spawns.argv) == 1 and "beta" in str(spawns.argv[0])


def test_just_do_it_with_no_plan_does_nothing(brain, spawns):
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}], "just do it")
    assert "Nothing was waiting" in res["answers"]["alpha"] and spawns.argv == []


# ---- 3. inbox answers --------------------------------------------------------------------------
OPTS = {"A": "merge", "B": "keep"}


def test_inbox_answer_by_id(brain):
    iid = inbox.add(brain, "alpha", "decide", "Merge the branch?", OPTS, default="B")
    _, m = say(brain, [{"project": "alpha", "kind": "inbox_answer", "id": iid, "text": "A"}], "a")
    assert inbox.get(brain, iid)["status"] == "answered" and inbox.get(brain, iid)["answer"] == "A"
    assert iid in router_user(m) and "Merge the branch?" in router_user(m)  # the router saw the item
    assert [r["kind"] for r in ledger(brain)] == ["answer"]


def test_inbox_answer_unknown_id_bad_option_or_nothing_open(brain):
    res, _ = say(brain, [{"project": None, "kind": "inbox_answer", "id": "dead", "text": "A"}], "x")
    assert "No open approval item dead" in res["note"]
    iid = inbox.add(brain, "alpha", "decide", "Merge?", OPTS)
    res, _ = say(brain, [{"project": None, "kind": "inbox_answer", "id": iid, "text": "Z"}], "x")
    assert "not an option" in res["note"] and inbox.get(brain, iid)["status"] == "pending"
    res, _ = say(brain, [{"project": None, "kind": "inbox_answer", "id": "nothex!", "text": "A"}], "x")
    assert "needs the item id" in res["note"]  # the router is told and gives up


def test_inbox_answer_is_not_a_second_time_and_no_item_means_no_change(brain):
    iid = inbox.add(brain, "alpha", "decide", "Merge?", OPTS)
    say(brain, [{"project": None, "kind": "inbox_answer", "id": iid, "text": "B"}], "x")
    res, _ = say(brain, [{"project": None, "kind": "inbox_answer", "id": iid, "text": "A"}], "x")
    assert "No open approval item" in res["note"] and inbox.get(brain, iid)["answer"] == "B"


def test_work_inbox_text_never_reaches_the_model(brain, monkeypatch):
    monkeypatch.setattr(inbox, "pending", lambda r: [
        {"id": "ab12", "project": "videosearch", "question": "SECRET work question", "options": {"A": "x"}}])
    m = Model([{"project": None, "kind": "chat", "text": "ok"}])
    room_router.route(brain, "hi", m, T)
    assert "ab12" in router_user(m) and all("SECRET" not in c[2] for c in m.calls)


# ---- 4. tonight --------------------------------------------------------------------------------
def test_tonight_shows_the_evening_card_and_makes_no_change(brain, monkeypatch):
    seen = []
    monkeypatch.setattr(evening, "opening", lambda root, t=None, force=False: seen.append(force) or
                        {"text": "Tonight: alpha first.", "choices": ["Revive", "Park"]})
    res, m = say(brain, [{"project": None, "kind": "tonight", "text": "what's tonight"}], "what's tonight")
    assert res["note"] == "Tonight: alpha first." and res["choices"] == ["Revive", "Park"]
    assert seen == [True] and ledger(brain) == []
    assert len(router_calls(m)) == 1 and len(m.calls) <= 2  # the router call and the index, no manager


def test_tonight_with_an_empty_card_says_so(brain, monkeypatch):
    monkeypatch.setattr(evening, "opening", lambda root, t=None, force=False: {"text": "", "choices": []})
    res, _ = say(brain, [{"project": None, "kind": "tonight", "text": "tonight"}], "x")
    assert "Nothing is lined up" in res["note"] and "choices" not in res


def test_tonight_runs_the_real_card_code(brain):
    res, _ = say(brain, [{"project": None, "kind": "tonight", "text": "tonight"}], "x")
    assert res["note"].strip()


# ---- 5. honesty filter -------------------------------------------------------------------------
def test_honest_replaces_a_claimed_action():
    assert meeting.honest("Done. I've closed it for you.") == meeting.NO_POWER_LINE
    assert meeting.honest("I marked alpha done.") == meeting.NO_POWER_LINE
    assert meeting.honest("I pushed the branch.") == meeting.NO_POWER_LINE
    assert meeting.honest("alpha is a boat tool and half done.") == "alpha is a boat tool and half done."
    assert meeting.honest("The last commit changed the parser.") == "The last commit changed the parser."


def test_manager_answer_is_checked_before_the_user_sees_it(brain):
    def fn(system, user):
        if system.startswith("You are Kai"):
            return json.dumps([{"project": "alpha", "kind": "answer", "text": "close alpha?"}])
        return "I've closed alpha for you."
    res = room_router.route(brain, "close alpha?", _Fn(fn), T)
    assert meeting.NO_POWER_LINE in res["answers"]["alpha"] and "closed alpha" not in res["answers"]["alpha"]
    assert managers.load_manager(brain, "alpha", T).band == "active"


class _Fn:
    def __init__(self, fn):
        self.fn = fn

    def complete(self, tier, system, messages):
        from agentic_os import room_index
        user = messages[0].content
        if system == room_index._SYSTEM:
            names = [ln[3:] for ln in user.splitlines() if ln.startswith("## ")]
            return json.dumps({n: f"Summary of {n}." for n in names})
        return self.fn(system, user)


def test_broadcast_answers_are_checked_too(brain):
    m = _Fn(lambda s, u: json.dumps({"alpha": "I pushed it.", "beta": "beta is fine."}))
    out = meeting.say_many(brain, ["alpha", "beta"], "status?", m, T)
    assert out["alpha"] == meeting.NO_POWER_LINE and out["beta"] == "beta is fine."


# ---- 6. alias ------------------------------------------------------------------------------------
def test_alias_asks_first_and_saves_only_after_a_yes(brain):
    res, _ = say(brain, [{"project": "alpha", "kind": "alias", "text": "Al"}], "call alpha al")
    assert res["answers"]["alpha"].endswith("Save al as a nickname for alpha? yes/no")
    assert not (brain / "kai" / "aliases.json").exists() and ledger(brain) == []
    _, m = say(brain, [{"project": "alpha", "kind": "confirm", "what": "save", "text": "yes"}], "yes")
    assert json.loads((brain / "kai" / "aliases.json").read_text())["al"] == "alpha"
    assert [r["kind"] for r in ledger(brain)] == ["alias"]
    assert managers.aliases(brain)["al"] == "alpha"


def test_alias_waiting_line_is_shown_to_the_router(brain):
    say(brain, [{"project": "alpha", "kind": "alias", "text": "al"}], "x")
    _, user = room_router.build_prompt(brain, T, "yes", Model())
    assert "alpha [save]: save this nickname al" in user


def test_alias_no_drops_it_and_bad_nicknames_are_refused(brain):
    say(brain, [{"project": "alpha", "kind": "alias", "text": "al"}], "x")
    say(brain, [{"project": "alpha", "kind": "confirm", "what": "save", "text": "no"}], "no")
    assert not (brain / "kai" / "aliases.json").exists() and meeting.save_pending_load(brain) is None
    res, _ = say(brain, [{"project": "alpha", "kind": "alias", "text": "beta"}], "x")  # a project name
    assert "already a project name" in res["answers"]["alpha"] and meeting.save_pending_load(brain) is None
    res, _ = say(brain, [{"project": "alpha", "kind": "alias", "text": "a/b"}], "x")
    assert "Which nickname" in res["answers"]["alpha"]
    res, _ = say(brain, [{"project": "ghost", "kind": "alias", "text": "g"}], "x")
    assert "unknown project" in res["note"]


def test_alias_for_a_work_project_never_saves(brain):
    res, _ = say(brain, [{"project": "videosearch", "kind": "alias", "text": "vs"}], "x")
    assert "work" in res["note"] and meeting.save_pending_load(brain) is None


# ---- 7. apps -----------------------------------------------------------------------------------
@pytest.fixture
def appenv(brain, tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_APPS_FILE", str(tmp_path / "apps.json"))
    sonora = make_app(tmp_path, "Sonora", "0.47.0")
    reg = [{"name": "Sonora", "aliases": ["sonora"], "method": "brew", "cask": "sonora",
            "repo": "", "app_path": str(sonora), "bundle_id": ""}]
    (tmp_path / "apps.json").write_text(json.dumps(reg))
    stub = Stub()
    stub.on(["brew", "outdated", "--cask", "--verbose"], out="sonora (0.47.0) != 0.48.1\n")
    monkeypatch.setattr(apps, "RUN", stub)
    monkeypatch.setattr(apps, "APP_DIRS", (str(tmp_path / "Apps"),))
    return stub, tmp_path


def test_app_check_reads_only(brain, appenv):
    stub, _ = appenv
    res, _m = say(brain, [{"project": None, "kind": "app_check", "text": "outdated?"}], "what's outdated")
    assert "Sonora" in res["note"] and "0.48.1" in res["note"]
    assert not stub.ran("brew", "upgrade")


def test_app_update_needs_a_yes_and_runs_nothing_before(brain, appenv):
    stub, tmp = appenv
    res, _ = say(brain, [{"project": None, "kind": "app_update", "text": "Sonora"}], "update sonora")
    assert "Update now? yes/no" in res["note"] and not stub.ran("brew", "upgrade")
    _, user = room_router.build_prompt(brain, T, "yes", Model())
    assert "[app] update Sonora 0.47.0 to 0.48.1" in user

    def bump():
        make_app(tmp, "Sonora", "0.48.1")
    stub.on(["brew", "upgrade", "--cask", "sonora"], rc=0, effect=bump)
    res, _ = say(brain, [{"project": None, "kind": "confirm", "what": "app", "text": "yes"}], "yes")
    assert "Sonora is now 0.48.1 (was 0.47.0)" in res["note"] and stub.ran("brew", "upgrade")
    assert ledger(brain)[-1]["kind"] == "fact" and ledger(brain)[-1]["quote"] == "update sonora"


def test_app_update_no_unknown_app_and_nothing_waiting(brain, appenv):
    stub, _ = appenv
    res, _ = say(brain, [{"project": None, "kind": "app_update", "text": "Nothing"}], "update nothing")
    assert "not on my app list" in res["note"] and apps.pending_load(brain) is None
    say(brain, [{"project": None, "kind": "app_update", "text": "sonora"}], "update sonora")
    res, _ = say(brain, [{"project": None, "kind": "confirm", "what": "app", "text": "no"}], "no")
    assert res["note"] == "Okay, I leave it." and not stub.ran("brew", "upgrade")
    res, _ = say(brain, [{"project": None, "kind": "confirm", "what": "app", "text": "yes"}], "yes")
    assert "Nothing was waiting" in res["note"] and not stub.ran("brew", "upgrade")


def test_app_add_asks_then_saves_on_the_second_turn(brain, appenv):
    res, _ = say(brain, [{"project": None, "kind": "app_add", "text": "Foo", "how": "manual"}], "add foo")
    assert res["note"].startswith("How does Foo update?")  # a method on turn 1 saves nothing
    assert [a["name"] for a in apps.load_apps(brain)] == ["Sonora"]
    _, user = room_router.build_prompt(brain, T, "manual", Model())
    assert "[app] add Foo to the list" in user
    res, _ = say(brain, [{"project": None, "kind": "app_add", "text": "Foo", "how": "brew", "value": "foocask"}], "brew foocask")
    assert "Homebrew cask foocask" in res["note"]
    assert [a["name"] for a in apps.load_apps(brain)] == ["Sonora", "Foo"]


def test_app_add_bad_method_duplicate_and_empty(brain, appenv):
    say(brain, [{"project": None, "kind": "app_add", "text": "Foo"}], "add foo")
    res, _ = say(brain, [{"project": None, "kind": "app_add", "text": "Foo", "how": "banana"}], "x")
    assert "did not get how Foo updates" in res["note"] and len(apps.load_apps(brain)) == 1
    res, _ = say(brain, [{"project": None, "kind": "app_add", "text": "sonora"}], "add sonora")
    assert "already on the list" in res["note"]
    res, _ = say(brain, [{"project": None, "kind": "app_add", "text": "a/b"}], "x")
    assert "Which app" in res["note"]


def test_open_app_runs_open_dash_a_for_an_installed_app(brain, appenv):
    stub, tmp = appenv
    make_app(tmp / "Apps", "Notes Pad", "1.0")
    stub.on(["open", "-a"], rc=0)
    res, _ = say(brain, [{"project": None, "kind": "open_app", "text": "notes pad"}], "open notes pad")
    assert res["note"] == "Opened Notes Pad." and stub.ran("open", "-a", str(tmp / "Apps" / "Notes Pad.app"))
    res, _ = say(brain, [{"project": None, "kind": "open_app", "text": "Sonora"}], "open sonora")
    assert res["note"] == "Opened Sonora."  # a registry app


def test_open_app_unknown_or_unsafe_name_opens_nothing(brain, appenv):
    stub, _ = appenv
    for name in ("Ghost", "../../bin/sh", "-a evil", ""):
        res, _ = say(brain, [{"project": None, "kind": "open_app", "text": name or " "}], "x")
        assert not stub.ran("open") and ("do not find an app" in res["note"] or "empty" in res["note"])


def test_no_regex_entry_points_left_in_apps():
    assert not hasattr(apps, "route") and not hasattr(apps, "is_apps_turn")
    assert not hasattr(apps, "confirm_route") and not hasattr(apps, "_UPDATE")


# ---- 8. one line per status, not two ----------------------------------------------------------
def test_status_reply_has_each_line_once(brain):
    res, _ = say(brain, [{"project": "alpha", "kind": "set_status", "text": "stale"}], "alpha stale")
    flat = " ".join(str(v) for v in [res["note"], *res["answers"].values(),
                                     *[x for a in res["actions"] for x in a.values() if isinstance(x, str)]])
    assert flat.count("band is now stale") == 1 and "alpha stale" not in flat
    assert res["actions"] == []


def test_failed_status_is_one_action_line_and_not_in_the_answers(brain, monkeypatch):
    from agentic_os import builds
    monkeypatch.setattr(builds, "open_jobs", lambda r, p: [type("J", (), {"request": "x", "status": "running"})()])
    res, _ = say(brain, [{"project": "alpha", "kind": "set_status", "text": "done"}], "alpha done")
    assert len(res["actions"]) == 1 and res["actions"][0]["ok"] is False
    assert res["answers"] == {} and res["note"] == ""
