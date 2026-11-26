"""Build approval with several commands: ordered steps, one signed Approve, stop at first failure.
Also the build prompt/permission fixes. No real claude, no network."""
import subprocess

import pytest

from agentic_os import builds

COMMIT = ('git commit -m "webapp: add PWA manifest, service worker and icons" '
          '-m "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"')
STEPS = ["node --check webapp/sw.js", "git add webapp tools", COMMIT]
CHAIN = " && ".join(STEPS)


@pytest.fixture
def wt(tmp_path):
    w = tmp_path / "wt"
    (w / "webapp").mkdir(parents=True)
    (w / "tools").mkdir()
    (w / "webapp" / "sw.js").write_text("x")
    return w


def _job(wt, cmd=CHAIN, **kw):
    base = dict(id="a1", project="proj", request="r", status="needs approval", model="sonnet",
                cap_usd=5.0, branch="kai/a1", worktree=str(wt), started="t", pending_command=cmd,
                pending_why="w", round=1)
    base.update(kw)
    return builds.Job(**base)


# ---- permissions and prompt -----------------------------------------------------------
def test_allowed_tools_cover_check_and_git():
    assert "Bash(node --check*)" in builds.ALLOWED_TOOLS and "Bash(git *)" in builds.ALLOWED_TOOLS
    for deny in ("Bash(git -*)", "Bash(git *push*)", "Bash(git config*)", "Bash(git remote*)"):
        assert deny in builds.DENIED_TOOLS


def test_rules_say_separate_calls():
    assert "own simple call" in builds.RULES and "Never chain" in builds.RULES


def test_sandbox_allows_claude_cwd_file():
    assert any("claude-[0-9a-f]+-cwd" in r for r in builds.claude_sandbox_rules())


# ---- splitting and validation ----------------------------------------------------------
def test_split_accepts_chain_and_quoted_ampersands():
    steps, why = builds.split_steps('node a.js && git commit -m "a && b"')
    assert steps == ["node a.js", 'git commit -m "a && b"'] and not why


def test_commit_with_two_messages_is_valid(wt):
    argv, why = builds.validate_command(COMMIT, wt)
    assert argv and not why and argv[-1].endswith("<noreply@anthropic.com>")
    argvs, why = builds.validate_steps(CHAIN, wt)
    assert argvs and len(argvs) == 3 and argvs[0] == ["node", "--check", "webapp/sw.js"]


def test_single_validate_still_refuses_chain(wt):
    assert builds.validate_command("node --check webapp/sw.js && git status", wt)[0] is None


@pytest.mark.parametrize("cmd", [
    "git status && git diff; ls", "git status && node a.js; node b.js", "git status || git diff",
    "git status | cat", "git status && node $(id)", "git status && node `id`", "git status & git diff",
    "git status && && git diff", "&& git status", "git status &&", "git status && git push",
    "git status && git push origin main", "git status && node ../x.js", "git status && node /etc/passwd",
    "git status && git -c a=b log", "git status && node -e 1", "git status && node --check",
    "git status && git config user.name x", "git status && bash -c ls",
    "git status && git commit -m 'a\nb'", "git status && node 'a.js", "git status && node a.js > x",
    "git status && git commit -m x -m 'y' ; ls",
    " && ".join(["git status"] * 6),
])
def test_chain_negatives(cmd, wt):
    argvs, why = builds.validate_steps(cmd, wt)
    assert argvs is None and why


def test_five_steps_ok_six_refused(wt):
    assert builds.validate_steps(" && ".join(["git status"] * 5), wt)[0]
    assert builds.validate_steps(" && ".join(["git status"] * 6), wt)[0] is None


def test_quoted_meta_only_in_commit_message(wt):
    assert builds.validate_command('git commit -m "a;b"', wt)[0]
    assert builds.validate_command('node "a;b.js"', wt)[0] is None
    assert builds.validate_command('git add "a;b"', wt)[0] is None


def test_node_check_only_one_file(wt):
    assert builds.validate_command("node --check webapp/sw.js", wt)[0]
    assert builds.validate_command("node --check ../x.js", wt)[0] is None
    assert builds.validate_command("node --inspect webapp/sw.js", wt)[0] is None


# ---- markers ---------------------------------------------------------------------------
def test_markers_several_lines_make_an_ordered_list():
    t = "done\nNEEDS_COMMAND: node --check webapp/sw.js\nNEEDS_COMMAND: git add webapp\nWHY: no node"
    assert builds.parse_markers(t) == ("node --check webapp/sw.js && git add webapp", "no node", "")


def test_markers_one_chained_line_kept():
    t = f"NEEDS_COMMAND: {CHAIN}\nWHY: x"
    assert builds.parse_markers(t)[0] == CHAIN


# ---- run in order ----------------------------------------------------------------------
def _runner(rcs, calls):
    def run(argv, **k):
        calls.append(argv[-1] if argv[-1] in ("--check",) else argv)
        rc = rcs.pop(0)
        return subprocess.CompletedProcess(argv, rc, "out", "err" if rc else "")
    return run


@pytest.fixture
def stub(monkeypatch, tmp_path):
    monkeypatch.setattr(builds.dispatch, "confined_argv", lambda argv, wt, **k: (list(argv), tmp_path))
    monkeypatch.setattr(builds.shutil, "which", lambda n, path=None: f"/bin/{n}")


def test_runs_all_steps_in_order(tmp_path, wt, stub):
    job = _job(wt)
    builds.save_job(tmp_path, job)
    calls = []
    ok, out = builds.run_approved_command(tmp_path, job, CHAIN, runner=_runner([0, 0, 0], calls))
    assert ok and len(calls) == 3
    assert calls[0][:2] == ["/bin/node", "--check"] and calls[1][:2] == ["/bin/git", "add"]
    assert calls[2][1] == "commit" and "[1/3]" in out and "[3/3]" in out


def test_stops_at_first_failure_and_names_it(tmp_path, wt, stub):
    job = _job(wt)
    builds.save_job(tmp_path, job)
    calls = []
    ok, out = builds.run_approved_command(tmp_path, job, CHAIN, runner=_runner([0, 1], calls))
    assert not ok and len(calls) == 2
    assert "step 2 of 3" in out and "git add webapp tools" in out


def test_only_the_stored_list_runs(tmp_path, wt, stub):
    job = _job(wt)
    builds.save_job(tmp_path, job)
    calls = []
    ok, out = builds.run_approved_command(tmp_path, job, CHAIN + " && git status", runner=_runner([0] * 4, calls))
    assert not ok and calls == []


def test_one_bad_step_runs_nothing(tmp_path, wt, stub):
    bad = "node --check webapp/sw.js && git push"
    job = _job(wt, bad)
    builds.save_job(tmp_path, job)
    calls = []
    ok, out = builds.run_approved_command(tmp_path, job, bad, runner=_runner([0, 0], calls))
    assert not ok and calls == []


# ---- card and sha ----------------------------------------------------------------------
def test_card_lists_numbered_steps(wt):
    t = builds.card_text(_job(wt), "build_command")
    assert "1. node --check webapp/sw.js" in t and "3. git commit" in t and len(t) < 600


def test_card_single_command_unchanged(wt):
    assert builds.card_text(_job(wt, "node tools/x.js"), "build_command").startswith("Run: node tools/x.js")


def test_approve_whole_list_with_one_card(tmp_path, wt):
    builds.save_job(tmp_path, _job(wt))
    (card,) = builds.issue_cards(tmp_path, 1000.0)
    spawned = []

    class P:
        pid = 1
    ok, line, *_ = builds.answer_card(tmp_path, card["id"], "yes", "t", 1001.0,
                                      spawn=lambda *a, **k: spawned.append(a) or P())
    assert ok and spawned
    assert builds._load_cards(tmp_path)[card["id"]]["cmd_sha"] == builds._sha(CHAIN)


def test_approve_refuses_list_with_a_push(tmp_path, wt):
    builds.save_job(tmp_path, _job(wt, "git add webapp && git push"))
    (card,) = builds.issue_cards(tmp_path, 1000.0)
    ok, line, *_ = builds.answer_card(tmp_path, card["id"], "yes", "t", 1001.0, spawn=lambda *a, **k: None)
    assert not ok and line.startswith("Refused")


# ---- build-ask ---------------------------------------------------------------------------
def test_ask_approval_takes_a_list(tmp_path, wt):
    builds.save_job(tmp_path, _job(wt, "", status="finished"))
    job = builds.ask_approval(tmp_path, "a1", STEPS, "check and commit")
    assert job.pending_command == CHAIN and job.status == builds.NEEDS_APPROVAL
    again = builds.list_jobs(tmp_path)[0]
    assert again.pending_command == CHAIN


def test_cli_build_ask_repeatable(tmp_path, wt, monkeypatch, capsys):
    from agentic_os import cli
    builds.save_job(tmp_path, _job(wt, "", status="finished"))
    monkeypatch.setattr(cli, "brain_root", lambda: tmp_path)
    argv = ["build-ask", "a1"]
    for s in STEPS:
        argv += ["--command", s]
    assert cli.main(argv) == 0
    assert builds.list_jobs(tmp_path)[0].pending_command == CHAIN


def test_cli_build_ask_refuses_bad_step(tmp_path, wt, monkeypatch):
    from agentic_os import cli
    builds.save_job(tmp_path, _job(wt, "", status="finished"))
    monkeypatch.setattr(cli, "brain_root", lambda: tmp_path)
    assert cli.main(["build-ask", "a1", "--command", "git push"]) == 1
