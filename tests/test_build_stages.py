"""Kai build stage file (block 3 of the shared progress tracker)."""
import json
import os

import pytest

from agentic_os import builds, progress


def _job(**kw):
    base = dict(id="a1", project="proj", request="add dark mode", status="running",
                model="sonnet", cap_usd=5.0, branch="kai/a1", worktree="/tmp/wt",
                pid=os.getpid(), started="2026-11-27T10:00:00", summary="")
    base.update(kw)
    return builds.Job(**base)


def _use(call):
    return json.dumps({"type": "assistant", "message": {"content": [call]}})


def _stream(*calls, result="all done"):
    lines = [json.dumps({"type": "system", "subtype": "init"})]
    lines += [_use(c) for c in calls]
    lines.append(json.dumps({"type": "result", "subtype": "success", "result": result, "total_cost_usd": 0.5}))
    return "\n".join(lines) + "\n"


def _tool(name, **inp):
    return {"type": "tool_use", "name": name, "input": inp}


def _fake_stream(monkeypatch, out, code=0):
    def stream(argv, cwd, env, on_line):
        for line in out.splitlines(keepends=True):
            on_line(line)
        return code, out
    monkeypatch.setattr(builds, "_run_stream", stream)
    monkeypatch.setattr(builds, "sandboxed_build_command", lambda *a, **k: (["claude"], {}))


def _stages(job):
    st = progress.load(builds.status_root(), f"kai-{job.project}-{job.id}")
    return st, [e["stage"] for e in st["events"]]


def test_status_root_follows_env(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_RUN_STATUS_DIR", str(tmp_path / "x"))
    assert builds.status_root() == tmp_path / "x"
    monkeypatch.delenv("KAI_RUN_STATUS_DIR")
    assert builds.status_root() == progress.DEFAULT_ROOT


def test_classify():
    c = builds._classify
    assert c("Edit", "") == "Code" and c("Write", "") == "Code" and c("NotebookEdit", "") == "Code"
    assert c("Bash", "uv run pytest -q tests/x.py") == "Test"
    assert c("Bash", "python -m pytest") == "Test"
    assert c("Bash", "npm test") == "Test" and c("Bash", "node tests/a.test.js") == "Test"
    assert c("Bash", 'git commit -m "x"') == "Commit"
    assert c("Bash", "git status") is None and c("Read", "") is None and c("Bash", "ls") is None


def test_stream_gives_plan_code_test_commit_done(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job())
    _fake_stream(monkeypatch, _stream(
        _tool("Read", file_path="a.py"), _tool("Edit", file_path="a.py"),
        _tool("Bash", command="uv run pytest -q"), _tool("Bash", command='git commit -am "x"')))
    builds._stage(_job(), "Plan")
    assert builds.run_job(tmp_path, "proj", "a1", lambda t, b: None) == 0
    st, names = _stages(_job())
    assert names == ["Plan", "Code", "Test", "Commit", "Done"]
    assert st["result"] == "done" and st["kind"] == "kai-build"
    assert builds.list_jobs(tmp_path, "proj")[0].summary == "all done"


def test_commit_then_test_again_keeps_both(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job())
    _fake_stream(monkeypatch, _stream(_tool("Bash", command="git commit -m x"),
                                      _tool("Bash", command="pytest")))
    builds.run_job(tmp_path, "proj", "a1", lambda t, b: None)
    assert _stages(_job())[1] == ["Commit", "Test", "Done"]


def test_needs_approval_shows_waiting_for_you(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(tmp_path)))
    _fake_stream(monkeypatch, _stream(_tool("Edit", file_path="a.py"),
                                      result="NEEDS_COMMAND: git status\nWHY: look"))
    builds.run_job(tmp_path, "proj", "a1", lambda t, b: None)
    st, names = _stages(_job())
    assert builds.list_jobs(tmp_path, "proj")[0].status == builds.NEEDS_APPROVAL
    assert names[-1] == "Waiting for you" and st["result"] is None


def test_failed_run_ends_done_failed(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job())
    _fake_stream(monkeypatch, _stream(), code=1)
    builds.run_job(tmp_path, "proj", "a1", lambda t, b: None)
    st, names = _stages(_job())
    assert names[-1] == "Done" and st["result"] == "failed"


def test_propose_and_stop_write_stages(tmp_path):
    j = builds.propose_job(tmp_path, "proj", "dark mode", "do it", "2026-11-27T10:00:00")
    st, names = _stages(j)
    assert names == ["Plan"]  # a waiting plan shows as Plan
    assert builds.drop_proposal(tmp_path, "proj")
    st, names = _stages(j)
    assert st["result"] == "stopped"


def test_stage_write_error_never_breaks(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(builds.progress, "start", boom)
    monkeypatch.setattr(builds.progress, "move", boom)
    builds._stage(_job(), "Code")  # logs, does not raise
    builds.save_job(tmp_path, _job())
    _fake_stream(monkeypatch, _stream(_tool("Edit", file_path="a.py")))
    assert builds.run_job(tmp_path, "proj", "a1", lambda t, b: None) == 0


def test_card_line_shows_timeline_and_old_jobs_have_none(tmp_path, monkeypatch):
    j = _job(status="finished", summary="did it")
    root, key = builds.status_root(), "kai-proj-a1"
    progress.start(root, key, "kai-build", "x", builds.STAGES, "Plan", 1000)
    progress.move(root, key, "Code", 1060)
    progress.move(root, key, "Test", 1420)
    progress.move(root, key, "Done", 1540)
    progress.finish(root, key, "done", 1540)
    ready = builds.card_text(j, "build_ready")
    assert "Plan 1 min, Code 6 min, Test 2 min" in ready and "Done" not in ready
    assert "Plan 1 min, Code 6 min, Test 2 min" in builds.card_text(j, "build_info")
    old = _job(id="zz", status="finished", summary="did it")
    assert "min" not in builds.card_text(old, "build_ready")
    assert builds.card_text(old, "build_info") == "Build stopped, nothing committed."


def test_approved_step_moves_to_test_and_failure_ends_failed(tmp_path, monkeypatch):
    import subprocess
    wt = tmp_path / "wt"
    wt.mkdir()
    job = _job(status=builds.NEEDS_APPROVAL, worktree=str(wt), pending_command="pytest")
    builds.save_job(tmp_path, job)
    monkeypatch.setattr(builds.dispatch, "confined_argv", lambda argv, *a, **k: (argv, tmp_path))
    monkeypatch.setattr(builds.shutil, "which", lambda n, path=None: f"/bin/{n}")
    monkeypatch.setattr(builds, "validate_steps", lambda c, w: ([["pytest"]], ""))
    monkeypatch.setattr(builds, "split_steps", lambda c: (["pytest"], ""))
    builds._stage(job, "Waiting for you")
    ok, _ = builds.run_approved_command(
        tmp_path, job, "pytest", runner=lambda argv, **k: subprocess.CompletedProcess(argv, 0, "ok", ""))
    assert ok and _stages(job)[1] == ["Waiting for you", "Test"]
    monkeypatch.setattr(builds, "run_approved_command", lambda *a, **k: (False, "git is not installed."))
    builds.approve_and_resume(tmp_path, "proj", "a1", lambda *a: None)
    st, names = _stages(job)
    assert names[-1] == "Done" and st["result"] == "failed"
