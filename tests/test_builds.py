import os
import subprocess
import sys

import pytest

from agentic_os import builds


def _job(**kw):
    base = dict(id="a1", project="proj", request="add dark mode", status="running",
                model="sonnet", cap_usd=2.0, branch="kai/a1", worktree="/tmp/wt",
                pid=os.getpid(), started="2026-11-09T10:00:00", summary="")
    base.update(kw)
    return builds.Job(**base)


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_parse_build_default_model():
    assert builds.parse_build("BUILD: add dark mode") == ("sonnet", "add dark mode")


def test_parse_build_opus():
    assert builds.parse_build("BUILD opus: redo auth") == ("opus", "redo auth")


def test_parse_build_plain_text_is_none():
    assert builds.parse_build("just chatting about builds") is None
    assert builds.parse_build("BUILD:") is None


def test_roundtrip(tmp_path):
    j = _job(summary="did it")
    builds.save_job(tmp_path, j)
    assert (tmp_path / "kai" / "builds" / "proj-a1.md").exists()
    assert builds.list_jobs(tmp_path, "proj") == [j]


def test_open_jobs_skips_ready_and_stopped(tmp_path):
    for i, s in enumerate(("running", "finished", "failed", "ready", "stopped")):
        builds.save_job(tmp_path, _job(id=f"j{i}", status=s))
    got = {j.status for j in builds.open_jobs(tmp_path, "proj")}
    assert got == {"running", "finished", "failed"}


def test_open_jobs_filters_by_project(tmp_path):
    builds.save_job(tmp_path, _job(id="x1", project="other"))
    assert builds.open_jobs(tmp_path, "proj") == []


def test_corrupt_file_counts_as_open(tmp_path):
    d = builds.builds_dir(tmp_path)
    d.mkdir(parents=True)
    (d / "proj-bad.md").write_bytes(b"\xff\x00garbage")
    jobs = builds.open_jobs(tmp_path, "proj")
    assert len(jobs) == 1 and jobs[0].status == "failed"
    assert "proj-bad.md" in jobs[0].summary


def test_dead_pid_running_becomes_failed_and_saved(tmp_path):
    builds.save_job(tmp_path, _job(pid=_dead_pid()))
    jobs = builds.open_jobs(tmp_path, "proj")
    assert [j.status for j in jobs] == ["failed"]
    assert builds.list_jobs(tmp_path, "proj")[0].status == "failed"


def test_live_pid_stays_running(tmp_path):
    builds.save_job(tmp_path, _job())
    assert builds.open_jobs(tmp_path, "proj")[0].status == "running"


def test_bad_project_name_rejected(tmp_path):
    with pytest.raises(ValueError):
        builds.open_jobs(tmp_path, "../x")
