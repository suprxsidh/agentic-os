"""I11: build jobs run inside the dispatch sandbox. Real sandbox-exec runs where possible."""
import os
import subprocess
from pathlib import Path

import pytest

from agentic_os import builds, dispatch

needs_sandbox = pytest.mark.skipif(not Path(dispatch.SANDBOX_EXEC).exists(),
                                   reason="sandbox-exec not available")


def _job(wt):
    return builds.Job(id="t1", project="p", request="r", status="running", model="sonnet",
                      cap_usd=5, branch="b", worktree=str(wt), pid=0, started="t")


def _run(argv, wt, env=None):
    return subprocess.run(argv, cwd=wt, env=env, capture_output=True, text=True, timeout=60)


@pytest.fixture
def wt(tmp_path):
    w = tmp_path / "wt"
    w.mkdir()
    subprocess.run(["git", "init", "-q", str(w)], check=True)
    return w


def test_network_rules_modes():
    assert dispatch._network_rules("open") == ["(allow network*)"]
    web = "\n".join(dispatch._network_rules("web"))
    assert '"*:443"' in web and "network*)" not in web.replace("(allow network* (remote ip", "")
    with pytest.raises(ValueError):
        dispatch._network_rules("nope")


def test_extra_rules_land_before_hook_denies(wt):
    prof = dispatch._seatbelt_profile(wt, [], extra_rules=["(allow file-read* (subpath \"/zzz\"))"])
    assert prof.index("/zzz") < prof.index("hooks")


def test_claude_rules_keychains_are_read_only():
    rules = builds.claude_sandbox_rules()
    kc = [r for r in rules if "Library/Keychains" in r]
    assert len(kc) == 1
    assert kc[0].startswith("(allow file-read* ")
    assert "file-write" not in kc[0]


def test_claude_rules_protect_settings_and_hooks():
    rules = "\n".join(builds.claude_sandbox_rules())
    home = Path.home().resolve()
    assert f'(deny file-write* (literal "{home}/.claude/settings.json"))' in rules
    assert f'(deny file-write* (subpath "{home}/.claude/hooks"))' in rules


def test_sandboxed_build_command_shape(wt):
    argv, env = builds.sandboxed_build_command(_job(wt), "brief")
    assert argv[0] == dispatch.SANDBOX_EXEC and argv[1] == "-p"
    assert os.path.basename(argv[3]) == "claude" and "brief" in argv
    assert env["TMPDIR"].startswith(str(wt.resolve()))
    assert env["GIT_CONFIG_KEY_0"] == "credential.helper" and env["GIT_CONFIG_VALUE_0"] == ""
    assert "SSH_AUTH_SOCK" not in env


def test_git_option_first_push_is_denied():
    for pat in ("Bash(git -*)", "Bash(git *push*)", "Bash(git config*)", "Bash(git remote*)"):
        assert pat in builds.DENIED_TOOLS


def test_run_job_fails_closed_without_sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "SANDBOX_EXEC", str(tmp_path / "missing"))
    monkeypatch.setattr(builds.managers, "is_een", lambda r, p: False)
    builds.save_job(tmp_path, _job(tmp_path).__class__(**{**_job(tmp_path).__dict__, "project": "proj", "id": "ab"}))
    called = []
    monkeypatch.setattr(builds.subprocess, "run", lambda *a, **k: called.append(a))
    rc = builds.run_job(tmp_path, "proj", "ab", lambda t, b: None)
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert rc == 125 and j.status == "failed" and "not confined" in j.summary
    assert called == []


@needs_sandbox
def test_real_sandbox_write_inside_ok_outside_refused(wt, tmp_path):
    argv, tmp = dispatch.confined_argv(
        ["/bin/sh", "-c", f"echo a > {wt}/in.txt; echo b > {tmp_path}/out.txt"], wt,
        network=dispatch.NETWORK_WEB)
    _run(argv, wt, dispatch.sandboxed_env(tmp))
    assert (wt / "in.txt").exists()
    assert not (tmp_path / "out.txt").exists()


@needs_sandbox
def test_real_sandbox_web_network_refuses_odd_port_allows_loopback(wt):
    code = ("import socket;l=socket.socket();l.bind(('127.0.0.1',0));l.listen();"
            "socket.create_connection(l.getsockname());print('LOOP_OK');"
            "\ntry:\n socket.create_connection(('1.1.1.1',853),3);print('ODD_OK')\n"
            "except PermissionError:\n print('ODD_REFUSED')\nexcept OSError:\n print('ODD_REFUSED')")
    argv, tmp = dispatch.confined_argv(["/usr/bin/python3", "-c", "import socket\n" + code], wt,
                                       network=dispatch.NETWORK_WEB)
    out = _run(argv, wt, dispatch.sandboxed_env(tmp)).stdout
    assert "LOOP_OK" in out and "ODD_REFUSED" in out


@needs_sandbox
def test_real_sandbox_git_commit_works_and_config_push_cannot_reach_outside(wt, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    sh = (f"cd {wt} && echo x > f && git add f && git -c user.name=a -c user.email=a@b commit -qm m"
          f" && echo COMMIT_OK; git -c x=y push {remote} HEAD:refs/heads/x 2>&1 | tail -1")
    argv, tmp = dispatch.confined_argv(["/bin/sh", "-c", sh], wt, network=dispatch.NETWORK_WEB)
    out = _run(argv, wt, dispatch.sandboxed_env(tmp)).stdout
    assert "COMMIT_OK" in out
    refs = subprocess.run(["git", "-C", str(remote), "branch", "--list"], capture_output=True, text=True)
    assert refs.stdout.strip() == ""
