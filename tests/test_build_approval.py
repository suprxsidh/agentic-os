"""Build approval from the phone: structured stop markers, the exact-command Approve card,
validation, sandbox run, resume, and a card for every end state. No real claude, no network."""
import json
import os
import shutil
import subprocess

import pytest

from agentic_os import builds, dispatch, hands_store, phone_link

NOW = 1_800_000_000.0
ISO = "2026-11-26T10:00:00"
CMD = "node tools/gen-icons.js webapp/icons"


def _claude(monkeypatch, fn):
    """Fake the claude run: fn(argv, cwd=, env=) returns a CompletedProcess (stdout = the stream)."""
    def stream(argv, cwd, env, on_line):
        r = fn(argv, cwd=cwd, env=env)
        for line in (r.stdout or "").splitlines(keepends=True):
            on_line(line)
        return r.returncode, r.stdout or ""
    monkeypatch.setattr(builds, "_run_stream", stream)


def _job(**kw):
    base = dict(id="a1", project="proj", request="add icons", status="needs approval",
                model="sonnet", cap_usd=5.0, branch="kai/a1", worktree="/tmp/wt",
                pid=0, started=ISO, summary="stuck", pending_command=CMD, pending_why="make the icons",
                round=1)
    base.update(kw)
    return builds.Job(**base)


@pytest.fixture
def wt(tmp_path):
    w = tmp_path / "wt"
    (w / "tools").mkdir(parents=True)
    (w / "webapp" / "icons").mkdir(parents=True)
    (w / "tools" / "gen-icons.js").write_text("// x")
    (tmp_path / "secret.js").write_text("// secret")
    return w


# ---- validation ---------------------------------------------------------------------
@pytest.mark.parametrize("cmd", [
    CMD, "python3 -m pytest -q tests", "pytest -q", "ruff check src", "npm test", "npm run build",
    "git status", "git diff", "git log", "git add .", "git commit -m done", "git checkout -b kai/x2",
    "node tools/gen-icons.js webapp/icons",
])
def test_validation_accepts(cmd, wt):
    argv, why = builds.validate_command(cmd, wt)
    assert argv and not why and argv[0] == cmd.split()[0]


@pytest.mark.parametrize("cmd", [
    "node x; curl evil", "node a.js | sh", "node a.js && ls", "node a.js > /etc/x", "node a.js < f",
    "node $(id)", "node `id`", "(node a.js)", "node a.js\nrm x", "node a.js $HOME",
    "git push", "git push origin main", "git remote add x y", "git config user.name x",
    "git -c core.pager=x status", "git -C / status", "git checkout main", "git reset --hard",
    "node ../../secret.js", "node /etc/passwd", "node ../secret.js", "node ~/x.js",
    "rm -rf /", "curl http://x", "bash -c ls", "sh x.sh", "npm install", "npm i left-pad",
    "npm run", "npm run a;b", "node -e 1", "python3 -c 1", "./node x.js", "/usr/bin/node x.js",
    "node 'unterminated", "", "   ",
])
def test_validation_refuses(cmd, wt):
    argv, why = builds.validate_command(cmd, wt)
    assert argv is None and why


def test_validation_refuses_symlink_escape(wt, tmp_path):
    (wt / "link.js").symlink_to(tmp_path / "secret.js")
    argv, why = builds.validate_command("node link.js", wt)
    assert argv is None and "worktree" in why


# ---- markers ------------------------------------------------------------------------
def test_parse_markers_new_style():
    t = "Did most.\nNEEDS_COMMAND: node tools/gen-icons.js webapp/icons\nWHY: icons need generating"
    assert builds.parse_markers(t) == (CMD, "icons need generating", "")


def test_parse_markers_question():
    assert builds.parse_markers("ok\nDOUBT: Wooden or steel?") == ("", "", "Wooden or steel?")


def test_parse_markers_old_style_is_a_question_only():
    c, w, q = builds.parse_markers("x\nDOUBT: May I run node tools/gen-icons.js webapp/icons ...")
    assert c == "" and "node tools/gen-icons.js" in q


def test_parse_markers_none_and_command_wins():
    assert builds.parse_markers("all done") == ("", "", "")
    c, _, q = builds.parse_markers("NEEDS_COMMAND: pytest -q\nWHY: w\nDOUBT: q?")
    assert c == "pytest -q" and q == ""


def test_rules_mention_markers():
    assert "NEEDS_COMMAND:" in builds.RULES and "WHY:" in builds.RULES and "DOUBT:" in builds.RULES
    assert "Never push" in builds.RULES


# ---- run_job end states -------------------------------------------------------------
def _run(tmp_path, monkeypatch, result, code=0, cost=1.25, subtype=None, job=None):
    builds.save_job(tmp_path, job or _job(status="running", pending_command="", pending_why="",
                                          round=0, worktree=str(tmp_path)))
    data = {"result": result, "total_cost_usd": cost}
    if subtype:
        data["subtype"] = subtype
    calls = []

    def fake(argv, *a, **k):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, code, json.dumps(data), "")
    _claude(monkeypatch, fake)
    monkeypatch.setattr(builds.dispatch, "confined_argv", lambda argv, wt, **k: (list(argv), tmp_path))
    builds.run_job(tmp_path, "proj", "a1", lambda *a: None)
    return builds.list_jobs(tmp_path, "proj")[0], calls


def test_run_job_needs_command(tmp_path, monkeypatch):
    j, _ = _run(tmp_path, monkeypatch, f"half\nNEEDS_COMMAND: {CMD}\nWHY: icons")
    assert j.status == "needs approval" and j.pending_command == CMD and j.pending_why == "icons"
    assert j.spent_usd == pytest.approx(1.25) and j.round == 1


def test_run_job_needs_answer(tmp_path, monkeypatch):
    j, _ = _run(tmp_path, monkeypatch, "half\nDOUBT: wood or steel?")
    assert j.status == "needs answer" and j.pending_question == "wood or steel?" and not j.pending_command


def test_run_job_finished_failed_and_cap(tmp_path, monkeypatch):
    j, _ = _run(tmp_path, monkeypatch, "all good")
    assert j.status == "finished" and j.round == 1
    j, _ = _run(tmp_path, monkeypatch, "boom", code=1)
    assert j.status == "failed"
    j, _ = _run(tmp_path, monkeypatch, "stopped", code=1, subtype="error_max_budget_usd")
    assert j.status == "failed" and "cap" in j.summary.lower()


def test_resume_budget_is_cumulative(tmp_path, monkeypatch):
    job = _job(status="running", pending_command="", round=1, spent_usd=3.5, worktree=str(tmp_path))
    j, calls = _run(tmp_path, monkeypatch, "done", cost=1.0, job=job, )
    argv = calls[0]
    assert argv[argv.index("--max-budget-usd") + 1] == "1.5"
    assert j.spent_usd == pytest.approx(4.5) and j.round == 2


def test_resume_with_no_budget_left_fails_without_spawning(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job(status="running", spent_usd=4.99, worktree=str(tmp_path)))
    monkeypatch.setattr(builds, "sandboxed_build_command", lambda *a, **k: pytest.fail("ran claude"))
    builds.run_job(tmp_path, "proj", "a1", lambda *a: None, brief="go on")
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert j.status == "failed" and "cap" in j.summary.lower()


def test_resume_brief_has_command_and_output():
    b = builds.resume_brief(_job(last_output="12 icons written"))
    assert CMD in b and "12 icons written" in b and "commit" in b and "Never push" in b


# ---- cards: one per end state, never silent -----------------------------------------
@pytest.mark.parametrize("job,kind", [
    (dict(status="finished", commits=2, tests="5 passed", pending_command=""), "build_ready"),
    (dict(status="finished", commits=0, pending_command=""), "build_info"),
    (dict(status="needs approval"), "build_command"),
    (dict(status="needs answer", pending_question="Wood or steel?", pending_command=""), "build_question"),
    (dict(status="failed", summary="claude exited with code 1", pending_command=""), "build_failed"),
    (dict(status="failed", summary="hit the $5 cap", pending_command=""), "build_failed"),
    (dict(status="stopped", summary="stopped by user", pending_command=""), "build_info"),
])
def test_every_end_state_gets_exactly_one_card(tmp_path, job, kind):
    builds.save_job(tmp_path, _job(**job))
    cards = builds.issue_cards(tmp_path, NOW)
    assert [c["kind"] for c in cards] == [kind]
    assert builds.issue_cards(tmp_path, NOW + 5) == []
    q = builds.card_question(cards[0])
    assert q and len(q.split()) <= 12


def test_command_card_shows_exact_command_and_why(tmp_path):
    builds.save_job(tmp_path, _job())
    c = builds.issue_cards(tmp_path, NOW)[0]
    assert CMD in c["text"] and "make the icons" in c["text"]


def test_done_card_says_commits_and_tests(tmp_path):
    builds.save_job(tmp_path, _job(status="finished", commits=2, tests="5 passed", pending_command=""))
    assert "2 commits" in builds.issue_cards(tmp_path, NOW)[0]["text"]


def test_dropped_plan_and_dismissed_failure_stay_quiet(tmp_path):
    builds.save_job(tmp_path, _job(status="stopped", summary="he said no", round=0, pending_command=""))
    builds.save_job(tmp_path, _job(id="b2", status="stopped", summary="command denied, branch kept"))
    assert builds.issue_cards(tmp_path, NOW) == []


def test_a_resumed_build_ending_again_gets_a_new_card(tmp_path):
    builds.save_job(tmp_path, _job(status="finished", commits=1, pending_command="", round=1))
    assert len(builds.issue_cards(tmp_path, NOW)) == 1
    builds.save_job(tmp_path, _job(status="finished", commits=2, pending_command="", round=2))
    assert len(builds.issue_cards(tmp_path, NOW + 1)) == 1


def test_stop_job_on_running_build_sends_a_stopped_card(tmp_path, monkeypatch):
    fake = 424242  # never a real process: every os call is faked
    killed = []
    builds.save_job(tmp_path, _job(status="running", pid=fake, pending_command="", round=0))
    monkeypatch.setattr(builds, "_alive", lambda pid: True)
    monkeypatch.setattr(builds.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(builds.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(builds, "_command_of", lambda pid: "python -m agentic_os.builds run")
    builds.stop_job(tmp_path, "proj")
    assert [k[0] for k in killed] == [fake]
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert j.status == "stopped" and j.round == 1
    assert [c["kind"] for c in builds.issue_cards(tmp_path, NOW)] == ["build_info"]


def test_failed_send_is_retried(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job(status="failed", summary="x", pending_command=""))
    monkeypatch.setattr(phone_link, "brain_root", lambda: tmp_path)
    sent = []

    def flaky(msg, ttl=0, **k):
        if not sent:
            sent.append("fail")
            raise phone_link.PhoneError("relay down")
        sent.append(msg)
    monkeypatch.setattr(phone_link, "send", flaky)
    assert phone_link.send_build_cards() == 0
    assert phone_link.send_build_cards() == 1
    assert sent[1]["confirm"]["kind"] == "build_failed"
    assert phone_link.send_build_cards() == 0  # sent once, never again


def test_question_card_arms_a_long_lived_typed_answer(tmp_path, monkeypatch):
    builds.save_job(tmp_path, _job(status="needs answer", pending_question="Wood or steel?", pending_command=""))
    monkeypatch.setattr(phone_link, "brain_root", lambda: tmp_path)
    monkeypatch.setattr(phone_link, "send", lambda *a, **k: None)
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pend.json"))
    assert phone_link.send_build_cards() == 1
    q, asked = hands_store.take_pending_full()
    assert "Wood or steel?" in q
    p = hands_store.take_pending_payload()
    assert p["build_answer"] == {"project": "proj", "job_id": "a1"}


# ---- tapping Approve ----------------------------------------------------------------
class Spawn:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **k):
        self.calls.append(argv)
        return type("P", (), {"pid": 4242})()


def _card(tmp_path, wt, **kw):
    builds.save_job(tmp_path, _job(worktree=str(wt), **kw))
    return builds.issue_cards(tmp_path, NOW)[0]


def test_approve_starts_runner_once(tmp_path, wt):
    c = _card(tmp_path, wt)
    sp = Spawn()
    ok, line, say, spoken = builds.answer_card(tmp_path, c["id"], "yes", ISO, NOW + 1, spawn=sp)
    assert ok and len(sp.calls) == 1 and sp.calls[0][-3:] == ["approve", "proj", "a1"]
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert j.status == "running" and CMD in j.log
    ok2, *_ = builds.answer_card(tmp_path, c["id"], "yes", ISO, NOW + 2, spawn=sp)  # replay
    assert not ok2 and len(sp.calls) == 1


def test_approve_unknown_expired_and_wrong_id(tmp_path, wt):
    c = _card(tmp_path, wt)
    sp = Spawn()
    assert not builds.answer_card(tmp_path, "deadbeef", "yes", ISO, NOW + 1, spawn=sp)[0]
    assert not builds.answer_card(tmp_path, c["id"], "yes", ISO, NOW + builds.CARD_TTL_S + 1, spawn=sp)[0]
    assert sp.calls == []


def test_approve_refused_when_stored_command_changed_after_card(tmp_path, wt):
    c = _card(tmp_path, wt)
    builds.save_job(tmp_path, _job(worktree=str(wt), pending_command="node tools/other.js"))
    sp = Spawn()
    ok, line, *_ = builds.answer_card(tmp_path, c["id"], "yes", ISO, NOW + 1, spawn=sp)
    assert not ok and "changed" in line.lower() and sp.calls == []


def test_approve_refuses_bad_command_with_reason_and_keeps_card_live(tmp_path, wt):
    c = _card(tmp_path, wt, pending_command="node x; curl evil")
    sp = Spawn()
    ok, line, *_ = builds.answer_card(tmp_path, c["id"], "yes", ISO, NOW + 1, spawn=sp)
    assert not ok and sp.calls == [] and line
    assert builds.list_jobs(tmp_path, "proj")[0].status == "needs approval"
    ok2, *_ = builds.answer_card(tmp_path, c["id"], "no", ISO, NOW + 2, spawn=sp)  # Deny still works
    assert ok2


def test_deny_keeps_branch_and_runs_nothing(tmp_path, wt):
    c = _card(tmp_path, wt)
    sp = Spawn()
    ok, *_ = builds.answer_card(tmp_path, c["id"], "no", ISO, NOW + 1, spawn=sp)
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert ok and sp.calls == [] and j.status == "stopped" and j.branch == "kai/a1"
    assert j.pending_command == "" and wt.exists()
    assert builds.issue_cards(tmp_path, NOW + 3) == []


def test_buttonless_cards_refuse_taps(tmp_path, wt):
    # a failed card now has Dismiss/Keep buttons (block B1); a stopped-by-user card has none
    c = _card(tmp_path, wt, status="stopped", summary="stopped by user", pending_command="")
    assert c["kind"] == "build_info"
    ok, line, *_ = builds.answer_card(tmp_path, c["id"], "yes", ISO, NOW + 1, spawn=Spawn())
    assert not ok and "no buttons" in line


# ---- running the command ------------------------------------------------------------
def test_exact_string_is_run_in_the_sandbox_without_network(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt)))
    seen = {}

    def fake_confined(argv, worktree, extra_rules=(), network=None):
        seen.update(argv=list(argv), network=network, worktree=worktree)
        return ["sandbox-exec", "-p", "P", *argv], tmp_path

    def fake_run(argv, **k):
        seen.update(run=argv, kw=k)
        return subprocess.CompletedProcess(argv, 0, "x" * 9000, "")
    monkeypatch.setattr(builds.dispatch, "confined_argv", fake_confined)
    monkeypatch.setattr(builds.shutil, "which", lambda n, path=None: f"/bin/{n}")
    job = builds.list_jobs(tmp_path, "proj")[0]
    ok, out = builds.run_approved_command(tmp_path, job, CMD, runner=fake_run)
    assert ok and seen["network"] == dispatch.NETWORK_NONE
    assert seen["argv"][1:] == CMD.split()[1:] and seen["argv"][0].endswith("node")
    assert seen["run"][:3] == ["sandbox-exec", "-p", "P"]
    assert seen["kw"]["timeout"] == 120 and not seen["kw"].get("shell")
    assert len(out) <= 4096
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert 0 < len(j.last_output) <= 4096 and "rc=0" in j.log


def test_run_refuses_a_command_that_is_not_the_stored_one(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt)))
    job = builds.list_jobs(tmp_path, "proj")[0]
    monkeypatch.setattr(builds.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    ok, why = builds.run_approved_command(tmp_path, job, "node tools/other.js")
    assert not ok and "approved" in why.lower()


def test_run_revalidates_the_stored_command(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), pending_command="git push"))
    job = builds.list_jobs(tmp_path, "proj")[0]
    monkeypatch.setattr(builds.subprocess, "run", lambda *a, **k: pytest.fail("ran"))
    ok, why = builds.run_approved_command(tmp_path, job, "git push")
    assert not ok


def test_network_none_profile_has_no_network():
    assert dispatch._network_rules(dispatch.NETWORK_NONE) == []
    assert any("network" in r for r in dispatch._network_rules(dispatch.NETWORK_WEB))


@pytest.mark.skipif(not os.path.exists("/usr/bin/sandbox-exec") or not shutil.which("git")
                    or os.environ.get("AGENTIC_BUILD_SANDBOX"),
                    reason="needs macOS sandbox-exec and git, and cannot nest inside a confined build run")
def test_real_sandbox_runs_script_and_blocks_network(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for a in (["init", "-q"], ["config", "user.email", "a@b"], ["config", "user.name", "t"]):
        subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    (repo / "hello.py").write_text(
        "import socket,sys\nprint('hello')\n"
        "try:\n  socket.create_connection(('127.0.0.1', 9), 1); print('NET')\n"
        "except OSError: print('nonet')\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "i"], check=True, capture_output=True)
    builds.save_job(tmp_path, _job(worktree=str(repo), pending_command="python3 hello.py"))
    job = builds.list_jobs(tmp_path, "proj")[0]
    ok, out = builds.run_approved_command(tmp_path, job, "python3 hello.py")
    assert ok and "hello" in out and "nonet" in out and "NET\n" not in out.replace("nonet", "")


# ---- the approve runner, resume, typed answers, build-ask ---------------------------
def test_approve_and_resume_runs_command_then_resumes(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), status="running"))
    monkeypatch.setattr(builds, "run_approved_command", lambda root, job, cmd, **k: (True, "12 icons"))
    got = {}
    monkeypatch.setattr(builds, "run_job", lambda root, p, i, notify, brief=None: got.update(brief=brief) or 0)
    builds.approve_and_resume(tmp_path, "proj", "a1", lambda *a: None)
    assert "12 icons" in got["brief"] and CMD in got["brief"]


def test_nonzero_exit_resumes_the_build_with_the_output(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), status="running"))
    monkeypatch.setattr(builds, "run_approved_command", lambda root, job, cmd, **k: (False, "exit 1: 1 failed boom"))
    got = {}
    monkeypatch.setattr(builds, "run_job", lambda root, p, i, notify, brief=None: got.update(brief=brief) or 0)
    builds.approve_and_resume(tmp_path, "proj", "a1", lambda *a: None)
    assert "boom" in got["brief"] and "failed" in got["brief"]
    assert builds.list_jobs(tmp_path, "proj")[0].status != "failed"


def test_old_rounds_do_not_use_up_the_failure_budget(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), status="running", round=9))
    monkeypatch.setattr(builds, "run_approved_command", lambda root, job, cmd, **k: (False, "exit 1: boom"))
    got = {}
    monkeypatch.setattr(builds, "run_job", lambda root, p, i, notify, brief=None: got.update(brief=brief) or 0)
    builds.approve_and_resume(tmp_path, "proj", "a1", lambda *a: None)
    assert "boom" in got["brief"]
    assert builds.list_jobs(tmp_path, "proj")[0].fail_resumes == 1


def test_nonzero_exit_stops_after_too_many_rounds(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), status="running", fail_resumes=builds.MAX_FAIL_RESUMES))
    monkeypatch.setattr(builds, "run_approved_command", lambda root, job, cmd, **k: (False, "exit 1: boom"))
    monkeypatch.setattr(builds, "run_job", lambda *a, **k: pytest.fail("resumed"))
    builds.approve_and_resume(tmp_path, "proj", "a1", lambda *a: None)
    assert builds.list_jobs(tmp_path, "proj")[0].status == "failed"


def test_failed_command_ends_failed_not_silent(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), status="running"))
    monkeypatch.setattr(builds, "run_approved_command", lambda root, job, cmd, **k: (False, "git is not installed."))
    monkeypatch.setattr(builds, "run_job", lambda *a, **k: pytest.fail("resumed"))
    builds.approve_and_resume(tmp_path, "proj", "a1", lambda *a: None)
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert j.status == "failed" and "not installed" in j.summary and j.round == 2
    assert [c["kind"] for c in builds.issue_cards(tmp_path, NOW)] == ["build_failed"]


def test_typed_answer_continues_the_build(tmp_path, wt):
    builds.save_job(tmp_path, _job(worktree=str(wt), status="needs answer", pending_question="Wood?",
                                   pending_command=""))
    sp = Spawn()
    ok, line = builds.answer_question(tmp_path, "proj", "a1", "wood", spawn=sp)
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert ok and j.status == "running" and sp.calls[0][-3:] == ["resume", "proj", "a1"]
    assert "wood" in j.last_output
    ok2, _ = builds.answer_question(tmp_path, "proj", "a1", "again", spawn=sp)
    assert not ok2 and len(sp.calls) == 1


def test_build_ask_sets_the_pending_command(tmp_path):
    builds.save_job(tmp_path, _job(status="finished", pending_command="", pending_why=""))
    j = builds.ask_approval(tmp_path, "a1", CMD, "icons")
    assert j.status == "needs approval" and j.pending_command == CMD and j.pending_why == "icons"
    assert builds.list_jobs(tmp_path, "proj")[0].pending_command == CMD
    with pytest.raises(ValueError):
        builds.ask_approval(tmp_path, "nope", CMD, "x")
    c = builds.issue_cards(tmp_path, NOW)
    assert [x["kind"] for x in c] == ["build_command"]


def test_job_file_roundtrips_new_fields(tmp_path):
    builds.save_job(tmp_path, _job(spent_usd=1.5, commits=3, tests="5 passed", last_output="o", log="l"))
    j = builds.list_jobs(tmp_path, "proj")[0]
    assert (j.spent_usd, j.commits, j.tests, j.round) == (1.5, 3, "5 passed", 1)


def test_real_stuck_job_gets_no_ready_card(tmp_path):
    """Job 19e712db: finished, nothing committed, summary ends with a stray marker and a cut DOUBT."""
    summary = ("Done with the manifest. **What is left:** icons.** DOUBT: May I run node tools/gen-icons.js "
               "webapp/icons --force to make the PNG icons the manifest points to? I could not run no")
    builds.save_job(tmp_path, _job(id="19e712db", project="anilist-continue", status="finished",
                                   summary=summary, commits=0, pending_command="", round=0))
    cards = builds.issue_cards(tmp_path, NOW)
    assert [c["kind"] for c in cards] == ["build_info"]
    t = cards[0]["text"]
    assert "nothing committed" in t and "**" not in t and "Mark it ready" not in t
    assert "Build done" not in t


def test_ready_card_text_is_clean(tmp_path):
    builds.save_job(tmp_path, _job(status="finished", commits=1, pending_command="",
                                   summary="**Done:** added dark mode. DOUBT: x?"))
    t = builds.issue_cards(tmp_path, NOW)[0]["text"]
    assert "**" not in t and "DOUBT" not in t and "1 commit" in t


def test_unknown_commit_count_keeps_the_old_ready_card(tmp_path):
    builds.save_job(tmp_path, _job(status="finished", commits=-1, pending_command=""))
    assert builds.issue_cards(tmp_path, NOW)[0]["kind"] == "build_ready"


def test_typed_answer_reaches_the_build_through_hands(tmp_path, monkeypatch):
    """B3 (G4): the model picks build_answer; code no longer takes his text unread."""
    import json
    from agentic_os import hands
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({"steps": [{"tool": "build_answer", "args": {"answer": "steel"}}],
                                                       "say": "", "actions_heard": 1}))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    monkeypatch.setattr(hands, "_start_verify", lambda ran: None)
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pend.json"))
    monkeypatch.setattr(hands, "brain_root", lambda: tmp_path)
    got = []
    def fake_answer(root, p, j, t, **k):
        got.append((p, j, t))
        builds.save_job(tmp_path, _job(status="running"))  # the real call resumes the build
        return True, "Sent."
    monkeypatch.setattr(builds, "answer_question", fake_answer)
    builds.save_job(tmp_path, _job(status=builds.NEEDS_ANSWER, pending_question="Wood?"))
    hands_store.set_pending("Wood?", payload={"build_answer": {"project": "proj", "job_id": "a1"}, "ttl": 3600})
    assert hands._run("steel") == 0
    assert got == [("proj", "a1", "steel")]
    assert hands_store.take_pending_payload() is None  # spent


def test_gone_build_question_does_not_swallow_a_new_command(tmp_path, monkeypatch):
    from agentic_os import hands
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pend.json"))
    monkeypatch.setattr(hands, "brain_root", lambda: tmp_path)
    got = []
    monkeypatch.setattr(builds, "answer_question", lambda *a, **k: got.append(a) or (True, "Sent."))
    hands_store.set_pending("Wood?", payload={"build_answer": {"project": "proj", "job_id": "gone"}, "ttl": 3600})
    assert hands._build_waits_for_answer({"project": "proj", "job_id": "gone"}) is False
    try:
        hands._run("hello")
    except Exception:
        pass
    assert got == []  # never sent to the dead build


def test_build_pending_lives_an_hour_but_others_120s(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pend.json"))
    hands_store.set_pending("q", payload={"build_answer": {}, "ttl": 3600}, now=1000.0)
    assert hands_store.take_pending_full(now=1000.0 + 1800)
    hands_store.set_pending("q", payload={"x": 1}, now=1000.0)
    assert hands_store.take_pending_full(now=1000.0 + 1800) is None


def test_sandboxed_run_sets_the_marker_env(tmp_path, wt, monkeypatch):
    builds.save_job(tmp_path, _job(worktree=str(wt), pending_command="git status"))
    job = builds.list_jobs(tmp_path, "proj")[0]
    seen = {}

    def runner(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    monkeypatch.setattr(builds.dispatch, "confined_argv", lambda argv, *a, **k: (argv, tmp_path))
    ok, _ = builds.run_approved_command(tmp_path, job, "git status", runner=runner)
    assert ok and seen.get("AGENTIC_BUILD_SANDBOX") == "1"


def test_long_multi_step_failure_keeps_its_prefix_so_the_build_resumes(tmp_path):
    """_truncate keeps the tail: a long failing step must still start with 'step N of M failed'."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "ok.py").write_text("print(1)\n")
    (repo / "bad.py").write_text("import sys\nprint('x' * 9000)\nsys.exit(1)\n")
    builds.save_job(tmp_path, _job(worktree=str(repo), pending_command="python3 ok.py && python3 bad.py"))
    job = builds.list_jobs(tmp_path, "proj")[0]
    ok, out = builds.run_approved_command(tmp_path, job, job.pending_command)
    assert not ok and builds._ran_and_failed(out)
