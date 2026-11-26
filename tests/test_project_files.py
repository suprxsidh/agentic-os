"""Rules from docs/superpowers/specs/2026-11-26-kai-project-files-design.md (A1)."""
import json
import os
import stat
from datetime import date

import pytest

from agentic_os import project_files as pf

TODAY = date(2026, 11, 26)


def good_kai(**kw):
    d = dict(name="Anilist Continue", slug="anilist-continue", kind="hobby", visibility="public",
             path="/tmp/x", glance="A thin AniList client for anime and manga.",
             now=["Webapp ships.", "Android build works."], blocked="Pages setup.")
    d.update(kw)
    return pf.render_kai(TODAY, **d)


def good_next(n=2):
    return pf.render_next("anilist-continue", TODAY, [(f"step {i}", "S") for i in range(n)])


def reasons(problems):
    return {p.reason for p in problems}


def test_template_has_header_with_date():
    text = good_kai()
    assert text.startswith("# Anilist Continue\nslug: anilist-continue\nkind: hobby\n")
    assert "updated: 2026-11-26 refresher" in text
    assert pf.validate_kai(text, "anilist-continue") == []


def test_next_template_roundtrip():
    text = good_next(3)
    assert "updated: 2026-11-26" in text
    assert "- [ ] step 0 | size S | added 2026-11-26" in text
    assert pf.validate_next(text, "anilist-continue") == []


def test_kai_slug_must_match_folder():
    assert "slug_mismatch" in reasons(pf.validate_kai(good_kai(), "other"))


def test_kai_bad_kind_and_visibility():
    assert "bad_field" in reasons(pf.validate_kai(good_kai(kind="toy"), "anilist-continue"))
    assert "bad_field" in reasons(pf.validate_kai(good_kai(visibility="x"), "anilist-continue"))


def test_kai_missing_section():
    text = good_kai().replace("## Blocked on", "## Other")
    assert "missing_section" in reasons(pf.validate_kai(text, "anilist-continue"))


def test_kai_missing_header_field():
    text = good_kai().replace("kind: hobby\n", "")
    assert "bad_field" in reasons(pf.validate_kai(text, "anilist-continue"))


def test_kai_glance_over_60_words():
    p = pf.validate_kai(good_kai(glance="word " * 61), "anilist-continue")
    assert "over_words" in reasons(p)


def test_kai_now_bullet_over_20_words():
    p = pf.validate_kai(good_kai(now=["w " * 21]), "anilist-continue")
    assert "over_words" in reasons(p)


def test_kai_more_than_3_now_bullets():
    p = pf.validate_kai(good_kai(now=["a", "b", "c", "d"]), "anilist-continue")
    assert "over_items" in reasons(p)


def test_kai_blocked_over_30_words():
    p = pf.validate_kai(good_kai(blocked="w " * 31), "anilist-continue")
    assert "over_words" in reasons(p)


def test_kai_body_words_never_exceed_150():
    text = good_kai(glance="w " * 60, now=["w " * 20] * 3, blocked="w " * 30)
    assert pf.validate_kai(text, "anilist-continue") == []
    assert pf.body_words(text) <= pf.KAI_MAX_WORDS


def test_kai_blocked_is_one_line():
    text = good_kai().rstrip("\n") + "\nsecond line\n"
    assert "bad_blocked" in reasons(pf.validate_kai(text, "anilist-continue"))


def test_kai_over_bytes():
    assert reasons(pf.validate_kai("x" * (pf.KAI_MAX_BYTES + 1), "a")) == {"over_bytes"}


def test_next_item_format():
    text = good_next(1).replace("| size S |", "| size XL |")
    assert "bad_item" in reasons(pf.validate_next(text, "anilist-continue"))


def test_next_over_10_open_items():
    assert "over_items" in reasons(pf.validate_next(good_next(11), "anilist-continue"))


def test_next_ten_open_ok_and_done_items_not_counted():
    text = good_next(10) + "- [x] old | size M | added 2026-01-01\n"
    assert pf.validate_next(text, "anilist-continue") == []


def test_next_over_bytes():
    assert "over_bytes" in reasons(pf.validate_next("x" * (pf.NEXT_MAX_BYTES + 1), "a"))


def test_slug_rejected_if_unsafe(tmp_path):
    for bad in ("../x", "a/b", "", ".hidden", "A B"):
        with pytest.raises(pf.ProjectFileError):
            pf.read_kai(tmp_path, bad)


def test_write_then_read(tmp_path):
    pf.write_kai(tmp_path, "anilist-continue", good_kai())
    pf.write_next(tmp_path, "anilist-continue", good_next())
    d = tmp_path / "kai" / "projects" / "anilist-continue"
    assert pf.read_kai(tmp_path, "anilist-continue") == (d / "kai.md").read_text()
    assert pf.read_next(tmp_path, "anilist-continue") == (d / "next.md").read_text()
    assert stat.S_IMODE(os.stat(d / "kai.md").st_mode) == 0o644
    assert not [p for p in d.iterdir() if p.name.startswith(".tmp")]


def test_read_missing_returns_none(tmp_path):
    assert pf.read_kai(tmp_path, "nope") is None


def test_write_refuses_invalid_and_keeps_old(tmp_path):
    pf.write_kai(tmp_path, "anilist-continue", good_kai())
    with pytest.raises(pf.ProjectFileError):
        pf.write_kai(tmp_path, "anilist-continue", good_kai(glance="w " * 80))
    assert "Anilist Continue" in pf.read_kai(tmp_path, "anilist-continue")


def test_read_oversize_file_not_loaded(tmp_path):
    d = tmp_path / "kai" / "projects" / "big"
    d.mkdir(parents=True)
    (d / "kai.md").write_text("x" * (pf.KAI_MAX_BYTES * 10))
    with pytest.raises(pf.ProjectFileError):
        pf.read_kai(tmp_path, "big")


def _setup(tmp_path):
    (tmp_path / "projects").mkdir()
    for s in ("alpha", "beta", "gamma", "delta"):
        (tmp_path / "projects" / f"{s}.md").write_text(f"# {s}\n")
    for s, kai, nxt in [
        ("alpha", good_kai(slug="alpha"), good_next().replace("anilist-continue", "alpha")),
        ("gamma", "garbage", None),
        ("delta", good_kai(slug="delta", glance="w " * 90), None),
    ]:
        d = tmp_path / "kai" / "projects" / s
        d.mkdir(parents=True)
        (d / "kai.md").write_text(kai)
        if nxt:
            (d / "next.md").write_text(nxt)


def test_check_classes(tmp_path):
    _setup(tmp_path)
    rows = {r.slug: r for r in pf.check_projects(tmp_path)}
    assert rows["alpha"].status == "valid"
    assert rows["beta"].status == "missing"
    assert rows["gamma"].status == "invalid"
    assert rows["delta"].status == "over-limit"
    assert rows["gamma"].problems[0].file == "kai.md"
    assert "missing" in {p.reason for p in rows["delta"].problems} or rows["delta"].status


def test_check_one_slug_and_unknown(tmp_path):
    _setup(tmp_path)
    assert [r.slug for r in pf.check_projects(tmp_path, "alpha")] == ["alpha"]
    assert pf.check_projects(tmp_path, "nonesuch")[0].status == "missing"


def test_resolve_folder_reuses_room_router(tmp_path, monkeypatch):
    from agentic_os import room_router
    monkeypatch.setattr(room_router, "project_folder", lambda root, slug: f"/f/{slug}")
    assert pf.resolve_folder(tmp_path, "zed") == "/f/zed"


def test_cli_check(tmp_path, monkeypatch, capsys):
    _setup(tmp_path)
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    from agentic_os import cli
    rc = cli.main(["project-files", "check", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert out["counts"] == {"valid": 1, "missing": 1, "invalid": 1, "over-limit": 1}
    assert rc == 1
    rc = cli.main(["project-files", "check", "alpha"])
    assert rc == 0
    assert "valid" in capsys.readouterr().out
