import os
import subprocess
import sys

import pytest

from agentic_os import builds


def _claude(monkeypatch, fn):
    """Fake the claude run: fn(argv, cwd=, env=) returns a CompletedProcess (stdout = the stream)."""
    def stream(argv, cwd, env, on_line):
        r = fn(argv, cwd=cwd, env=env)
        for line in (r.stdout or "").splitlines(keepends=True):
            on_line(line)
        return r.returncode, r.stdout or ""
    monkeypatch.setattr(builds, "_run_stream", stream)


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


# ---- Task 2: start, run, stop, ready ----
from collections import namedtuple

from agentic_os import dispatch, managers

_Usage = namedtuple("_Usage", "total used free")


@pytest.fixture
def env(tmp_path, monkeypatch):
    wt_calls = []
    monkeypatch.setattr(managers, "is_een", lambda root, p: p == "work")
    monkeypatch.setattr(managers, "project_paths",
                        lambda root: {"proj": str(tmp_path / "proj"), "other": "/x/o",
                                      "third": "/x/t", "work": "/x/w", "bad": "/x/bad"})
    monkeypatch.setattr(dispatch, "is_allowed_project_path", lambda p: "bad" not in str(p))
    monkeypatch.setattr(builds.shutil, "disk_usage", lambda p: _Usage(0, 0, 100 * 10**9))

    def fake_wt(path, job_id, branch=None):
        wt_calls.append((path, job_id, branch))
        return tmp_path / f"wt-{job_id}"
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", fake_wt)
    return tmp_path, wt_calls


def _spawn_rec():
    calls = []

    class P:
        pid = os.getpid()

    def spawn(argv, **kw):
        calls.append((argv, kw))
        return P()
    return spawn, calls


def test_build_command_flags():
    argv = builds.build_command(_job(model="opus"), "do it")
    assert os.path.basename(argv[0]) == "claude" and argv[1:3] == ["-p", "do it"]
    assert argv[argv.index("--model") + 1] == "opus"
    assert argv[argv.index("--max-budget-usd") + 1] == "10"
    assert argv[argv.index("--permission-mode") + 1] == "acceptEdits"
    assert argv[argv.index("--allowedTools") + 1] == "Read"
    assert "Bash(git *)" in argv
    assert argv[-3:] == ["--output-format", "stream-json", "--verbose"]
    assert not any("skip-permissions" in a for a in argv)
    assert builds.build_command(_job(), "x")[builds.build_command(_job(), "x").index("--max-budget-usd") + 1] == "5"


def test_start_job_good(env):
    root, wt = env
    spawn, calls = _spawn_rec()
    job = builds.start_job(root, "proj", "Add Dark Mode!", "sonnet", "2026-11-09T10:00:00", spawn)
    assert job.status == "running" and job.cap_usd == 5
    assert job.branch == f"kai/add-dark-mode-{job.id}" and "-" not in job.id
    assert wt[0][2] == job.branch
    assert len(calls) == 1 and calls[0][1]["start_new_session"] is True
    assert calls[0][0][-4:-1] == ["agentic_os.builds", "run", "proj"] or "run" in calls[0][0]
    saved = builds.open_jobs(root, "proj")
    assert len(saved) == 1 and saved[0].pid == os.getpid()


def test_start_waiting_closes_the_plans_stage_file(env):
    root, _ = env
    spawn, _c = _spawn_rec()
    plan = builds.propose_job(root, "proj", "add dark mode", "plan text", "2026-11-28T10:00:00")
    plan_file = builds.status_root() / f"{builds._stage_key(plan)}.json"
    assert plan_file.exists()
    job = builds.start_waiting(root, "proj", "2026-11-28T10:01:00", spawn=spawn)
    assert not plan_file.exists()
    open_files = [f.stem for f in builds.status_root().glob("kai-*.json")]
    assert plan.id not in "".join(open_files)
    assert builds._stage_key(job) in builds.live_stage_keys(root)
    assert builds._stage_key(plan) not in builds.live_stage_keys(root)


def test_live_stage_keys_skip_finished_jobs(env):
    root, _ = env
    spawn, _c = _spawn_rec()
    job = builds.start_job(root, "proj", "a", "sonnet", "t", spawn)
    assert builds._stage_key(job) in builds.live_stage_keys(root)
    job.status = "finished"
    builds.save_job(root, job)
    assert builds.live_stage_keys(root) == set()


def test_start_job_refusals(env):
    root, _ = env
    spawn, _c = _spawn_rec()
    with pytest.raises(PermissionError):
        builds.start_job(root, "work", "x", "sonnet", "t", spawn)
    with pytest.raises(PermissionError):
        builds.start_job(root, "bad", "x", "sonnet", "t", spawn)
    with pytest.raises(ValueError):
        builds.start_job(root, "nowhere", "x", "sonnet", "t", spawn)
    builds.start_job(root, "proj", "a", "sonnet", "t", spawn)
    with pytest.raises(RuntimeError):
        builds.start_job(root, "proj", "b", "sonnet", "t", spawn)
    builds.start_job(root, "other", "a", "sonnet", "t", spawn)
    with pytest.raises(RuntimeError):
        builds.start_job(root, "third", "a", "sonnet", "t", spawn)


def test_start_job_low_disk(env, monkeypatch):
    root, _ = env
    monkeypatch.setattr(builds.shutil, "disk_usage", lambda p: _Usage(0, 0, 5 * 10**9))
    spawn, calls = _spawn_rec()
    with pytest.raises(RuntimeError):
        builds.start_job(root, "proj", "a", "sonnet", "t", spawn)
    assert calls == []


def test_run_job_missing_claude(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))

    def boom(*a, **k):
        raise FileNotFoundError("claude")
    _claude(monkeypatch, boom)
    sent = []
    rc = builds.run_job(root, "proj", "ab", lambda t, b: sent.append((t, b)))
    assert rc != 0
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "failed" and "claude" in j.summary
    assert sent[0][0] == "Kai: proj" and sent[0][1].startswith("Build failed: ")


def test_run_job_proxy_down_names_cause(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))

    def down():
        raise builds.ProxyDown("proxy down: :8787 (headroom proxy) still not answering after start-proxy.sh exit 0")
    monkeypatch.setattr(builds, "ensure_proxies", down)
    assert builds.run_job(root, "proj", "ab", lambda t, b: None) == 124
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "failed" and ":8787" in j.summary


def test_run_job_success_and_notify_error(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    out = '{"result": "' + "x" * 400 + 'done"}'
    _claude(monkeypatch,
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, out, ""))

    def bad(t, b):
        raise OSError("no")
    assert builds.run_job(root, "proj", "ab", bad) == 0
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "finished" and j.summary.endswith("done") and len(j.summary) == 300


def test_run_job_nonzero_and_plain_stdout(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    _claude(monkeypatch,
                        lambda *a, **k: subprocess.CompletedProcess(a, 3, "not json", "err"))
    assert builds.run_job(root, "proj", "ab", lambda t, b: None) == 3
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "failed" and "3" in j.summary


def test_mark_ready(env):
    root, _ = env
    assert builds.mark_ready(root, "proj") == "no build job to mark ready"
    builds.save_job(root, _job(project="proj", id="r1"))
    assert "running" in builds.mark_ready(root, "proj")
    builds.save_job(root, _job(project="proj", id="r1", status="finished"))
    builds.mark_ready(root, "proj")
    assert builds.list_jobs(root, "proj")[0].status == "ready"
    builds.save_job(root, _job(project="other", id="f1", status="failed"))
    assert "failed" in builds.mark_ready(root, "other")


def test_stop_job(env, monkeypatch):
    root, _ = env
    assert builds.stop_job(root, "proj") == "no running build for proj"
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                         start_new_session=True)
    monkeypatch.setattr(builds, "_command_of", lambda pid: "python -m agentic_os.builds run")
    builds.save_job(root, _job(project="proj", id="s1", pid=p.pid))
    msg = builds.stop_job(root, "proj")
    p.wait(timeout=5)
    assert "proj" in msg and builds.list_jobs(root, "proj")[0].status == "stopped"


@pytest.mark.parametrize("which", ["zero", "one", "self", "group"])
def test_stop_job_guards_send_no_signal(env, monkeypatch, which):
    root, _ = env
    pid = {"zero": 0, "one": 1, "self": os.getpid(), "group": os.getpgrp()}[which]
    sent = []
    monkeypatch.setattr(builds.os, "killpg", lambda *a: sent.append(a))
    monkeypatch.setattr(builds, "_alive", lambda p: True)
    builds.save_job(root, _job(project="proj", id="g1", pid=pid))
    msg = builds.stop_job(root, "proj")
    assert sent == [] and msg


def test_stop_job_not_group_leader(env, monkeypatch):
    root, _ = env
    sent = []
    monkeypatch.setattr(builds.os, "killpg", lambda *a: sent.append(a))
    monkeypatch.setattr(builds.os, "getpgid", lambda p: p + 1)
    monkeypatch.setattr(builds, "_alive", lambda p: True)
    builds.save_job(root, _job(project="proj", id="g2", pid=4242))
    builds.stop_job(root, "proj")
    assert sent == []


def test_stop_job_wrong_identity(env, monkeypatch):
    root, _ = env
    sent = []
    monkeypatch.setattr(builds.os, "killpg", lambda *a: sent.append(a))
    monkeypatch.setattr(builds.os, "getpgid", lambda p: p)
    monkeypatch.setattr(builds, "_alive", lambda p: True)
    monkeypatch.setattr(builds.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, "/bin/vim file\n", ""))
    builds.save_job(root, _job(project="proj", id="g3", pid=4242))
    msg = builds.stop_job(root, "proj")
    j = builds.list_jobs(root, "proj")[0]
    assert sent == [] and j.status == "failed" and j.summary == "pid no longer our runner"
    assert msg


def test_start_job_spawn_failure_cleans_up(env, monkeypatch):
    root, _ = env
    git_calls = []
    monkeypatch.setattr(builds.subprocess, "run",
                        lambda argv, **k: git_calls.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))

    def bad_spawn(argv, **kw):
        raise OSError("nope")
    with pytest.raises(OSError):
        builds.start_job(root, "proj", "a", "sonnet", "t", bad_spawn)
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "failed" and "OSError" in j.summary
    assert builds.open_jobs(root, "proj")[0].status == "failed"
    flat = [" ".join(map(str, c)) for c in git_calls]
    assert any("worktree remove --force" in c for c in flat)
    assert any("branch -D" in c for c in flat)


def test_start_job_does_not_overwrite_child_result(env):
    root, _ = env

    def spawn(argv, **kw):
        j = builds.list_jobs(root, "proj")[0]
        j.status, j.summary = "finished", "quick"
        builds.save_job(root, j)

        class P:
            pid = 999
        return P()
    job = builds.start_job(root, "proj", "a", "sonnet", "t", spawn)
    saved = builds.list_jobs(root, "proj")[0]
    assert saved.status == "finished" and saved.summary == "quick" and job.status == "finished"


def test_start_job_spawn_gets_devnull_stdin(env):
    root, _ = env
    spawn, calls = _spawn_rec()
    builds.start_job(root, "proj", "a", "sonnet", "t", spawn)
    assert calls[0][1]["stdin"] == subprocess.DEVNULL


def test_build_command_falls_back_to_local_bin(tmp_path, monkeypatch):
    fake = tmp_path / ".local" / "bin" / "claude"
    fake.parent.mkdir(parents=True)
    fake.write_text("")
    monkeypatch.setattr(builds.shutil, "which", lambda name: None)
    monkeypatch.setattr(builds.Path, "home", classmethod(lambda cls: tmp_path))
    assert builds.build_command(_job(), "x")[0] == str(fake)


def test_run_job_env_has_local_bin_first(env, monkeypatch, tmp_path):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    monkeypatch.setattr(builds.Path, "home", classmethod(lambda cls: tmp_path))
    seen = {}

    def fake(*a, **k):
        seen.update(k)
        return subprocess.CompletedProcess(a, 0, "{}", "")
    _claude(monkeypatch, fake)
    builds.run_job(root, "proj", "ab", lambda t, b: None)
    parts = seen["env"]["PATH"].split(os.pathsep)
    assert parts[0] == str(tmp_path / ".local" / "bin") and parts[1] == "/opt/homebrew/bin"


def test_stop_job_dismisses_failed(env):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="f9", status="failed"))
    assert builds.stop_job(root, "proj") == "proj: failed build dismissed."
    assert builds.list_jobs(root, "proj")[0].status == "stopped"
    assert builds.open_jobs(root, "proj") == []


def test_stop_job_leaves_finished(env):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="g9", status="finished"))
    assert "no running build" in builds.stop_job(root, "proj")
    assert builds.list_jobs(root, "proj")[0].status == "finished"


def test_build_command_denies_dangerous_git():
    argv = builds.build_command(_job(), "x")
    assert "--disallowedTools" in argv
    for pat in ("Bash(git push*)", "Bash(git checkout main*)", "Bash(git switch main*)",
                "Bash(git branch -f*)", "Bash(git reset --hard*)", "Bash(git worktree*)",
                "Bash(rm -rf*)"):
        assert pat in argv
    assert "Bash(git *)" in argv
    assert "--dangerously-skip-permissions" not in argv


def test_run_job_env_is_allowlist(env, monkeypatch, tmp_path):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    monkeypatch.setattr(builds.Path, "home", classmethod(lambda cls: tmp_path))
    for k in list(os.environ):
        monkeypatch.delenv(k)
    for k, v in {"ANTHROPIC_API_KEY": "a", "GEMINI_API_KEY": "b", "OPENAI_COMPAT_API_KEY": "c",
                 "SUPABASE_KEY": "d", "HOME": "/h", "USER": "u", "PATH": "/usr/bin::/bin"}.items():
        monkeypatch.setenv(k, v)
    seen = {}

    def fake(*a, **k):
        seen.update(k)
        return subprocess.CompletedProcess(a, 0, "{}", "")
    _claude(monkeypatch, fake)
    builds.run_job(root, "proj", "ab", lambda t, b: None)
    e = seen["env"]
    for bad in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "OPENAI_COMPAT_API_KEY", "SUPABASE_KEY"):
        assert bad not in e
    assert e["HOME"] == "/h" and e["USER"] == "u"
    assert e["PATH"] == f"{tmp_path}/.local/bin:/opt/homebrew/bin:/usr/bin:/bin"


def test_run_job_sends_ntfy_alert(env, monkeypatch):
    from agentic_os import ntfy
    root, _ = env
    got = []
    monkeypatch.setattr(ntfy, "alert_done", lambda: got.append("done"))
    monkeypatch.setattr(ntfy, "alert_ask", lambda: got.append("ask"))
    for text, want in (("all good", "done"), ("DOUBT: which db?", "ask")):
        builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
        out = '{"result": "' + text + '"}'
        _claude(monkeypatch,
                            lambda *a, _o=out, **k: subprocess.CompletedProcess(a, 0, _o, ""))
        builds.run_job(root, "proj", "ab", lambda t, b: None)
        assert got[-1] == want


def test_failed_job_sends_the_failed_text_not_done(env, monkeypatch):
    from agentic_os import ntfy
    root, _ = env
    got = []
    monkeypatch.setattr(ntfy, "alert_done", lambda: got.append("done"))
    monkeypatch.setattr(ntfy, "alert_ask", lambda: got.append("ask"))
    monkeypatch.setattr(ntfy, "alert_failed", lambda: got.append("failed"))
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    _claude(monkeypatch,
                        lambda *a, **k: subprocess.CompletedProcess(a, 1, '{"result": "it broke"}', ""))
    builds.run_job(root, "proj", "ab", lambda t, b: None)
    assert got == ["failed"]


def _cmd_runs(monkeypatch, replies):
    calls = []

    def fake(argv, **k):
        if "Rules:" in " ".join(map(str, argv)):  # claude runs only, not git stat calls
            calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, '{"result": "%s"}' % replies[min(len(calls) - 1, len(replies) - 1)], "")
    _claude(monkeypatch, fake)
    return calls


def test_bad_needs_command_makes_no_card_and_build_is_told(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    calls = _cmd_runs(monkeypatch, ["NEEDS_COMMAND: rm -rf /\\nWHY: x", "all done"])
    builds.run_job(root, "proj", "ab", lambda t, b: None)
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "finished" and not j.pending_command
    assert len(calls) == 2 and "refused" in " ".join(calls[1])


def test_bad_needs_command_twice_fails_with_reason(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    calls = _cmd_runs(monkeypatch, ["NEEDS_COMMAND: rm -rf /\\nWHY: x"])
    builds.run_job(root, "proj", "ab", lambda t, b: None)
    j = builds.list_jobs(root, "proj")[0]
    assert j.status == "failed" and "not allowed" in j.summary and len(calls) == 2


def test_refusal_retry_keeps_the_earlier_brief(env, monkeypatch):
    root, _ = env
    builds.save_job(root, _job(project="proj", id="ab", worktree=str(root)))
    calls = _cmd_runs(monkeypatch, ["NEEDS_COMMAND: rm -rf /\\nWHY: x", "all done"])
    builds.run_job(root, "proj", "ab", lambda t, b: None, brief="Rules: x EARLIER OUTPUT: 9 passed")
    assert "EARLIER OUTPUT: 9 passed" in " ".join(map(str, calls[1]))


def test_project_python_env_uses_venv_and_worktree_src(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / ".venv" / "bin" / "python").write_text("")
    wt = repo / ".claude" / "worktrees" / "d1"
    (wt / "src").mkdir(parents=True)
    env = builds.project_python_env(wt, {"PATH": "/usr/bin"})
    assert env["PATH"].startswith(str(repo / ".venv" / "bin"))
    assert env["PYTHONPATH"].split(":")[0] == str(wt / "src")


def test_project_python_env_without_venv_changes_nothing(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    assert builds.project_python_env(wt, {"PATH": "/usr/bin"}) == {"PATH": "/usr/bin"}


def test_project_python_read_rules_allow_venv_and_its_python_read_only(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / ".venv" / "bin" / "python").write_text("")
    (repo / ".venv" / "pyvenv.cfg").write_text(f"home = {tmp_path}/py/bin\\n")
    (tmp_path / "py" / "bin").mkdir(parents=True)
    wt = repo / ".claude" / "worktrees" / "d1"
    wt.mkdir(parents=True)
    rules = builds.project_python_read_rules(wt)
    assert len(rules) == 2 and all(r.startswith("(allow file-read* (subpath") and "write" not in r for r in rules)
    assert builds.project_python_read_rules(tmp_path / "none") == []
