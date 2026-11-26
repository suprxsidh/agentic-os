"""Rules of A6: project_refresh (facts, one call, validation, lock, ledger undo, skips)."""
import json
import os
import subprocess
import threading
from datetime import date, datetime, timedelta

import pytest

from agentic_os import managers, project_files as pf, project_refresh as pr, record

TODAY = date(2026, 11, 26)
REPLY = json.dumps({"glance": "A thin AniList client for anime and manga.",
                    "now": ["Offline service worker in progress."], "blocked": "nothing",
                    "next": [{"text": "Add offline service worker", "size": "M"}]})


class Chain:
    def __init__(self, reply=REPLY):
        self.reply, self.calls = reply, 0

    def complete(self, tier, system, messages):
        self.calls += 1
        assert tier == "cheap"
        return self.reply


def git(repo, *a, when="2026-11-25T10:00:00"):
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, env=env)


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "--allow-empty", "-qm", "ship pages")
    b = tmp_path / "brain"
    (b / "projects").mkdir(parents=True)
    (b / "tasks").mkdir()
    (b / "projects" / "anime.md").write_text(f"# Anime App\n\n**Path:** {repo}\n\nShipped.\n")
    (b / "tasks" / "personal.md").write_text("- [ ] fix cache #anime\n- [x] old #anime\n- [ ] other #deck\n")
    managers.save_manager(b, managers.Manager(project="anime", band="active", last_contact=TODAY))
    return b


def old_files(b, day="2026-11-01"):
    pf.write_kai(b, "anime", pf.render_kai(date.fromisoformat(day), name="Anime App", slug="anime",
                 kind="hobby", visibility="public", path="/x", glance="Old.", now=["Old."], blocked="nothing"))
    pf.write_next(b, "anime", pf.render_next("anime", date.fromisoformat(day), [("old step", "S")]))


def test_refresh_writes_both_files_and_logs(brain):
    old_files(brain)
    c = Chain()
    r = pr.refresh_project(brain, "anime", TODAY, c)
    assert r.action == "refreshed" and c.calls == 1 and r.tokens > 0
    kai = pf.read_kai(brain, "anime")
    assert "kind: hobby" in kai and "visibility: public" in kai and "A thin AniList client" in kai
    assert "updated: 2026-11-26 refresher" in kai
    assert "Add offline service worker | size M" in pf.read_next(brain, "anime")
    assert r.receipt == "Updated: anime kai, anime next. Undo?"
    assert record.read_ledger(brain)[-1]["kind"] == "refresh"


def test_undo_restores_old_text(brain):
    old_files(brain)
    before = pf.read_kai(brain, "anime"), pf.read_next(brain, "anime")
    pr.refresh_project(brain, "anime", TODAY, Chain())
    assert record.undo(brain, TODAY).startswith("Undone")
    assert (pf.read_kai(brain, "anime"), pf.read_next(brain, "anime")) == before


def test_no_new_facts_no_call(brain):
    old_files(brain, "2026-11-26")
    os.utime(brain / "projects" / "anime.md", (0, 0))      # note old, commit 2026-11-25 is older
    c = Chain()
    r = pr.refresh_project(brain, "anime", TODAY, c)
    assert (r.action, r.reason, c.calls) == ("skipped", "no new facts", 0)


def test_same_day_commit_after_write_counts(brain):
    old_files(brain, "2026-11-25")
    os.utime(brain / "projects" / "anime.md", (0, 0))
    p = pf.file_path(brain, "anime", "kai.md")
    os.utime(p, (1, 1))                                    # file older than the 10:00 commit
    r = pr.refresh_project(brain, "anime", TODAY, Chain())
    assert r.action == "refreshed"


def test_bad_reply_writes_nothing(brain):
    old_files(brain)
    before = pf.read_kai(brain, "anime")
    r = pr.refresh_project(brain, "anime", TODAY, Chain("sorry, no json"))
    assert r.action == "failed" and pf.read_kai(brain, "anime") == before
    assert record.read_ledger(brain) == []


def test_long_reply_is_trimmed_to_limits(brain):
    old_files(brain)
    long = " ".join(["word"] * 200)
    reply = json.dumps({"glance": long, "now": [long] * 5, "blocked": long,
                        "next": [{"text": long, "size": "Z"}] * 15})
    r = pr.refresh_project(brain, "anime", TODAY, Chain(reply))
    assert r.action == "refreshed"
    assert pf.validate_kai(pf.read_kai(brain, "anime"), "anime") == []
    assert pf.validate_next(pf.read_next(brain, "anime"), "anime") == []


def test_dry_run_writes_nothing(brain):
    old_files(brain)
    before = pf.read_kai(brain, "anime")
    r = pr.refresh_project(brain, "anime", TODAY, Chain(), dry_run=True)
    assert r.action == "dry-run" and "AniList" in r.kai and pf.read_kai(brain, "anime") == before
    assert record.read_ledger(brain) == []


def test_missing_file_needs_named_project(brain):
    assert pr.refresh_project(brain, "anime", TODAY, Chain()).action == "skipped"
    r = pr.refresh_project(brain, "anime", TODAY, Chain(), create=True)
    assert r.action == "created" and "visibility: private" in pf.read_kai(brain, "anime")


def test_skips_work_meta_and_done(brain):
    old_files(brain)
    (brain / "projects" / "meta1.md").write_text("Type: meta\n# M\n")
    (brain / "projects" / "videosearch.md").write_text("# V\n")
    for slug, why in (("meta1", "meta note"), ("videosearch", "work project")):
        r = pr.refresh_project(brain, slug, TODAY, Chain(), create=True)
        assert (r.action, r.reason) == ("skipped", why)
    managers.save_manager(brain, managers.Manager(project="anime", band="completed", last_contact=TODAY))
    assert pr.refresh_project(brain, "anime", TODAY, Chain()).reason == "done"


def test_open_tasks_for_project_only(brain):
    assert pr._open_tasks(brain, "anime") == ["fix cache"]


def test_daily_limit(brain):
    old_files(brain)
    for _ in range(pr.DAILY_LIMIT):
        record.log_changes  # noqa: B018 (api exists)
        record._append_entries(brain, [{"id": "x", "kind": "refresh", "t": f"{TODAY}T01:00:00"}])
    c = Chain()
    r = pr.refresh_project(brain, "anime", TODAY, c)
    assert r.action == "skipped" and c.calls == 0


def test_writer_changed_during_draft_is_not_clobbered(brain):
    old_files(brain)

    class Racing(Chain):
        def complete(self, tier, system, messages):
            pf.write_kai(brain, "anime", pf.render_kai(TODAY, name="Anime App", slug="anime", kind="hobby",
                         visibility="public", path="/x", glance="Chat wrote this.", now=["x"], blocked="nothing"))
            return super().complete(tier, system, messages)

    r = pr.refresh_project(brain, "anime", TODAY, Racing())
    assert r.action == "failed" and "Chat wrote this." in pf.read_kai(brain, "anime")


def test_file_lock_excludes_second_writer(brain, monkeypatch):
    monkeypatch.setattr(pr, "LOCK_WAIT_S", 0.2)
    with pr.file_lock(brain, "anime", "kai.md"):
        with pytest.raises(TimeoutError):
            with pr.file_lock(brain, "anime", "kai.md"):
                pass
        with pr.file_lock(brain, "anime", "next.md"):     # other file is free
            pass
    with pr.file_lock(brain, "anime", "kai.md"):
        pass


def test_file_lock_serialises_threads(brain):
    order = []

    def w(n):
        with pr.file_lock(brain, "anime", "kai.md"):
            order.append(("in", n))
            order.append(("out", n))

    ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert all(order[i][0] == "in" and order[i + 1] == ("out", order[i][1]) for i in range(0, 8, 2))
