"""Block A3: readers use kai.md; newest entry; index; evening; stale reminder cap.
Temp brain dirs only. Slugs are fake so the folder resolver never finds a real repo."""
from __future__ import annotations

import subprocess
from datetime import date, datetime, timedelta

from agentic_os import evening, managers, project_files as pf, room_index, room_router

TODAY = date(2026, 11, 26)


def _brain(tmp_path, notes: dict[str, str]):
    (tmp_path / "projects").mkdir(parents=True, exist_ok=True)
    for n, t in notes.items():
        (tmp_path / "projects" / f"{n}.md").write_text(t)
        managers.save_manager(tmp_path, managers.Manager(project=n, band="active", last_contact=TODAY))
    return tmp_path


def _kai(root, slug, updated=TODAY, glance="A tiny test tool for anime.", blocked="nothing",
         items=("Ship the offline worker",)):
    pf.write_kai(root, slug, pf.render_kai(updated, name=slug, slug=slug, kind="hobby",
                                           visibility="private", path="none", glance=glance,
                                           now=["Builds fine", "Tests pass"], blocked=blocked))
    if items:
        pf.write_next(root, slug, pf.render_next(slug, updated, [(i, "S") for i in items]))


def _long_note(slug, newest="NEWEST-ENTRY-MARKER"):
    log = "".join(f"## 2026-0{1 + i % 9}-1{i % 9} entry {i}\n" + "filler words here " * 25 + "\n"
                  for i in range(30))
    return f"# {slug}\nPath: none\nStatus: active\n{log}## 2026-11-25 last\n{newest}\n"


def _git_repo(path, day: date):
    path.mkdir(parents=True)
    env = {"GIT_AUTHOR_DATE": f"{day}T10:00:00", "GIT_COMMITTER_DATE": f"{day}T10:00:00",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    (path / "f").write_text("x")
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(path), "commit", "-qm", "c"], check=True, env=env)


# ---- 1. readers ----

def test_old_head_cut_hid_newest_entry(tmp_path):
    root = _brain(tmp_path, {"zz-long": _long_note("zz-long")})
    note = (root / "projects" / "zz-long.md").read_text()
    assert len(note) > 3000 and "NEWEST-ENTRY-MARKER" not in note[:3000]  # the old bug
    facts = managers.project_facts(root, "zz-long", TODAY)
    assert "NEWEST-ENTRY-MARKER" in facts
    assert "as of 2026-11-25" in facts
    assert len(facts) <= managers.NOTE_CAP + 400  # cap plus the as-of line


def test_short_note_is_whole(tmp_path):
    root = _brain(tmp_path, {"zz-short": "# zz-short\nStatus: active\nSmall.\n"})
    assert "Small." in managers.project_facts(root, "zz-short", TODAY)


def test_kai_md_wins_over_note(tmp_path):
    root = _brain(tmp_path, {"zz-app": _long_note("zz-app", "NOTE-ONLY-TEXT")})
    _kai(root, "zz-app", items=("Ship the offline worker", "Write docs"))
    facts = managers.project_facts(root, "zz-app", TODAY)
    assert "kai.md, as of 2026-11-26" in facts
    assert "Ship the offline worker | Write docs" in facts
    assert "NOTE-ONLY-TEXT" not in facts


def test_invalid_kai_md_falls_back_to_note(tmp_path):
    root = _brain(tmp_path, {"zz-bad": _long_note("zz-bad", "FALLBACK-NOTE")})
    d = root / "kai" / "projects" / "zz-bad"
    d.mkdir(parents=True)
    (d / "kai.md").write_text("# broken\nno fields\n")
    facts = managers.project_facts(root, "zz-bad", TODAY)
    assert "FALLBACK-NOTE" in facts and "kai.md, as of" not in facts


def test_file_older_than_last_commit_is_flagged(tmp_path):
    repo = tmp_path / "repo"
    _git_repo(repo, date(2026, 11, 20))
    root = _brain(tmp_path / "b", {"zz-old": f"# zz-old\nPath: `{repo}`\n"})
    _kai(root, "zz-old", updated=date(2026, 11, 1))
    facts = managers.project_facts(root, "zz-old", TODAY)
    assert facts.startswith("WARNING: kai.md (2026-11-01) is older than the last commit (2026-11-20)")
    _kai(root, "zz-old", updated=date(2026, 11, 22))
    assert "WARNING" not in managers.project_facts(root, "zz-old", TODAY)


def test_note_older_than_last_commit_is_flagged(tmp_path):
    repo = tmp_path / "repo"
    _git_repo(repo, date(2026, 11, 20))
    root = _brain(tmp_path / "b", {"zz-n": f"# zz-n\nPath: `{repo}`\n## 2026-10-02 old\nx\n"})
    facts = managers.project_facts(root, "zz-n", TODAY)
    assert "WARNING" in facts and "as of 2026-10-02" in facts


def test_project_context_uses_facts_and_skips_about_when_kai(tmp_path):
    root = _brain(tmp_path, {"zz-ctx": _long_note("zz-ctx", "CTX-NEWEST")})
    ctx = room_router.project_context(root, "zz-ctx", TODAY)
    assert "CTX-NEWEST" in ctx
    _kai(root, "zz-ctx")
    ctx = room_router.project_context(root, "zz-ctx", TODAY)
    assert "kai.md, as of" in ctx and "CTX-NEWEST" not in ctx and "About:" not in ctx


def test_detail_block_shows_newest_entry(tmp_path):
    root = _brain(tmp_path, {"zz-d": _long_note("zz-d", "DETAIL-NEWEST")})
    assert "DETAIL-NEWEST" in room_router.detail_block(root, TODAY, ["zz-d"])


# ---- 2. index ----

def test_index_rows_and_kai_presence(tmp_path):
    root = _brain(tmp_path, {"zz-a": "# zz-a\nA thing.\n", "zz-b": "# zz-b\nOther.\n"})
    _kai(root, "zz-a")
    rows = {r["slug"]: r for r in room_index.index_rows(root, TODAY)}
    assert set(rows["zz-a"]) == {"slug", "band", "kind", "path", "kai"}
    assert rows["zz-a"]["kai"] is True and rows["zz-b"]["kai"] is False
    assert rows["zz-a"]["kind"] == "hobby"
    lines = room_index.build_index(root, TODAY)
    a = next(x for x in lines if x.startswith("zz-a "))
    b = next(x for x in lines if x.startswith("zz-b "))
    assert "kai.md as of 2026-11-26" in a and "next: Ship the offline worker" in a
    assert "kai.md" not in b


def test_kai_project_costs_no_summary_call(tmp_path):
    root = _brain(tmp_path, {"zz-a": "# zz-a\nA thing.\n"})
    _kai(root, "zz-a")

    class Boom:
        def complete(self, *a, **k):
            raise AssertionError("model called")

    room_index.refresh(root, TODAY, Boom())


# ---- 3. evening ----

def test_evening_reads_kai_and_next_not_note(tmp_path):
    root = _brain(tmp_path, {"zz-e": "# zz-e\n**Status:** active\n**Next 3 actions:** 1. Note step.\n"})
    _kai(root, "zz-e", items=("Wire the screen",), blocked="needs user to approve the toggle")
    info, _ = evening._eligible(root, TODAY)
    row = next(r for r in evening._rank(root, TODAY, info) if r["project"] == "zz-e")
    assert row["step"] == "Wire the screen"
    assert row["why"] == "blocked" or "blocked" in row["reason"]


def test_graveyard_about_ignores_about_dir(tmp_path):
    root = _brain(tmp_path, {"zz-g": "# zz-g\nNote sentence here.\n"})
    (root / "kai" / "about").mkdir(parents=True)
    (root / "kai" / "about" / "zz-g.md").write_text("ABOUT-DIR-TEXT\n")
    assert "ABOUT-DIR-TEXT" not in managers.glance(root, "zz-g")
    _kai(root, "zz-g", glance="The kai glance.")
    assert managers.glance(root, "zz-g") == "The kai glance."


# ---- 4. stale reminder cap ----

class _Notes:
    def __init__(self):
        self.sent = []

    def __call__(self, title, body):
        self.sent.append(title)


def _stale_brain(tmp_path, n=5):
    names = [f"zz-s{i}" for i in range(n)]
    root = _brain(tmp_path, {x: f"# {x}\n" for x in names})
    for i, x in enumerate(names):
        m = managers.load_manager(root, x, TODAY)
        m.band = "stale"
        m.last_contact = TODAY - timedelta(days=100 - 10 * i)  # zz-s0 is the stalest
        m.last_reminded = None
        managers.save_manager(root, m)
    return root, names


def _tick(root, notes, day=TODAY):
    when = datetime(day.year, day.month, day.day, 10, 0)
    managers.tick(root, when, lambda: None, notes, lambda: "other", present_fn=lambda: True)


def test_stale_reminders_cap_two_longest_first(tmp_path, monkeypatch):
    root, names = _stale_brain(tmp_path)
    monkeypatch.setattr(managers, "band_evidence", lambda r, m: m.last_contact)
    monkeypatch.setattr(managers, "seed", lambda r, t: [])
    notes = _Notes()
    _tick(root, notes)
    assert notes.sent == ["Kai: zz-s0", "Kai: zz-s1"]
    _tick(root, notes)  # same day: nothing more
    assert len(notes.sent) == 2
    _tick(root, notes, TODAY + timedelta(days=1))  # next day: the next two wait their turn
    assert [t for t in notes.sent[2:] if t.startswith("Kai: ")] == ["Kai: zz-s2", "Kai: zz-s3"]


def test_stale_cap_counts_only_stale(tmp_path, monkeypatch):
    root, names = _stale_brain(tmp_path, 3)
    monkeypatch.setattr(managers, "band_evidence", lambda r, m: m.last_contact)
    monkeypatch.setattr(managers, "seed", lambda r, t: [])
    m = managers.load_manager(root, names[2], TODAY)
    m.last_reminded = TODAY  # already reminded today: uses 1 of 2 stale slots
    managers.save_manager(root, m)
    managers.add_usage(root, TODAY, 0, 1)
    notes = _Notes()
    _tick(root, notes)
    assert notes.sent == ["Kai: zz-s0"]
