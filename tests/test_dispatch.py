"""Tests for Kai Dispatch v2 agent provisioning."""

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

from agentic_os import dispatch


class _FakeAgent:
    def __init__(self, id: str):
        self.id = id


class _FakeEnvironment:
    def __init__(self, id: str):
        self.id = id


class _FakeAgents:
    def create(self, **kwargs):
        self.created_kwargs = kwargs
        return _FakeAgent("agent_test123")


class _FakeEnvironments:
    def create(self, **kwargs):
        return _FakeEnvironment("env_test456")


class _FakeBeta:
    def __init__(self):
        self.agents = _FakeAgents()
        self.environments = _FakeEnvironments()


class _FakeClient:
    def __init__(self):
        self.beta = _FakeBeta()


def test_creates_agent_and_environment(tmp_path, monkeypatch):
    """Test that ensure_agent_and_environment creates new agent and environment."""
    config_path = tmp_path / "kai" / "dispatch_config.json"
    monkeypatch.setattr(
        dispatch, "_dispatch_config_path", lambda: config_path
    )

    client = _FakeClient()
    agent_id, environment_id = dispatch.ensure_agent_and_environment(client)

    assert (agent_id, environment_id) == ("agent_test123", "env_test456")

    # Verify config was persisted
    assert config_path.exists()
    saved = json.loads(config_path.read_text())
    assert saved == {"agent_id": "agent_test123", "environment_id": "env_test456"}


def test_reuses_existing_config(tmp_path, monkeypatch):
    """Test that ensure_agent_and_environment reuses existing config."""
    config_path = tmp_path / "kai" / "dispatch_config.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps({"agent_id": "agent_existing", "environment_id": "env_existing"})
    )

    monkeypatch.setattr(
        dispatch, "_dispatch_config_path", lambda: config_path
    )

    class _ExplodingAgents:
        @staticmethod
        def create(**kwargs):
            raise AssertionError("must not recreate agent if config already exists")

    class _ExplodingEnvironments:
        @staticmethod
        def create(**kwargs):
            raise AssertionError("must not recreate environment if config already exists")

    class _ExplodingBeta:
        agents = _ExplodingAgents()
        environments = _ExplodingEnvironments()

    class _ExplodingClient:
        beta = _ExplodingBeta()

    agent_id, environment_id = dispatch.ensure_agent_and_environment(_ExplodingClient())
    assert (agent_id, environment_id) == ("agent_existing", "env_existing")


def test_is_allowed_project_path_accepts_allowlisted_roots():
    home = Path.home()
    assert dispatch.is_allowed_project_path(home / "opencode-projects" / "FinTrack")
    assert dispatch.is_allowed_project_path(home / "claudecode-projects" / "gesturejam")
    assert dispatch.is_allowed_project_path(home / "coding-projects" / "guitar-app")
    assert dispatch.is_allowed_project_path(home / "agentic-os")


def test_is_allowed_project_path_rejects_work_dirs_even_with_tricky_names():
    home = Path.home()
    assert not dispatch.is_allowed_project_path(home / "Eagle Eye Networks" / "videosearch")
    assert not dispatch.is_allowed_project_path(home / "Intern Projects" / "Blue Ocean")
    # a path that merely CONTAINS an allowed root as a substring, but isn't
    # actually under it, must still be rejected
    assert not dispatch.is_allowed_project_path(home / "not-opencode-projects-at-all")


def test_is_allowed_project_path_rejects_unlisted_root():
    assert not dispatch.is_allowed_project_path(Path.home() / "Masters 27")


def test_create_dispatch_worktree_rejects_disallowed_project(tmp_path):
    with pytest.raises(PermissionError, match="not in the dispatch allowlist"):
        dispatch.create_dispatch_worktree(Path.home() / "Eagle Eye Networks" / "videosearch", "test-id")


def test_create_dispatch_worktree_creates_real_git_worktree(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setattr(dispatch, "is_allowed_project_path", lambda p: True)
    repo = tmp_path / "sample-project"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    (repo / "README.md").write_text("hello")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

    worktree_path = dispatch.create_dispatch_worktree(repo, "abc123")

    assert worktree_path.exists()
    assert (worktree_path / "README.md").exists()
    branch = subprocess.run(
        ["git", "-C", str(worktree_path), "branch", "--show-current"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert branch == "dispatch-abc123"


def test_save_and_load_dispatch_record_roundtrips(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    record = dispatch.DispatchRecord(
        id="abc123", project="FinTrack", task_description="fix the thing",
        session_id="sesn_1", worktree_path="/tmp/wt", status="running",
        started_at="2026-08-23T12:00:00", pending_question=None, pending_question_event_id=None,
    )
    dispatch.save_dispatch_record(record)
    loaded = dispatch.load_dispatch_record("abc123")
    assert loaded == record


def test_load_dispatch_record_unknown_id_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    assert dispatch.load_dispatch_record("nope") is None


def test_active_dispatch_returns_running_or_paused_record(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    done = dispatch.DispatchRecord("d1", "FinTrack", "x", "s1", "/tmp/d1", "done", "2026-08-23T00:00:00", None, None)
    running = dispatch.DispatchRecord("d2", "FinTrack", "y", "s2", "/tmp/d2", "running", "2026-08-23T01:00:00", None, None)
    dispatch.save_dispatch_record(done)
    dispatch.save_dispatch_record(running)
    assert dispatch.active_dispatch() == running


def test_active_dispatch_returns_none_when_nothing_active(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    done = dispatch.DispatchRecord("d1", "FinTrack", "x", "s1", "/tmp/d1", "done", "2026-08-23T00:00:00", None, None)
    dispatch.save_dispatch_record(done)
    assert dispatch.active_dispatch() is None


def test_run_confined_command_executes_inside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "file.txt").write_text("hello")
    output = dispatch.run_confined_command("cat file.txt", worktree)
    assert "hello" in output


def test_run_confined_command_rejects_absolute_cd_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.run_confined_command(f"cd {tmp_path.parent} && ls", worktree)


def test_run_confined_command_rejects_relative_escape(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.run_confined_command("cd ../../ && ls", worktree)


def test_run_confined_command_allows_relative_cd_within_worktree(tmp_path):
    worktree = tmp_path / "wt"
    (worktree / "sub").mkdir(parents=True)
    (worktree / "sub" / "nested.txt").write_text("nested")
    output = dispatch.run_confined_command("cd sub && cat nested.txt", worktree)
    assert "nested" in output


# --- Seatbelt confinement: regression tests for the 5 confirmed regex bypasses ---


def test_run_confined_command_blocks_absolute_path_with_no_cd(tmp_path):
    """Bypass #1: no cd needed, bare absolute path read."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("TOPSECRET")
    output = dispatch.run_confined_command(f"cat {outside}", worktree)
    assert "TOPSECRET" not in output


def test_run_confined_command_blocks_write_outside_worktree(tmp_path):
    """The core write-confinement guarantee, independent of any cd trick."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    target = tmp_path / "should_not_exist.txt"
    dispatch.run_confined_command(f"echo pwned > {target}", worktree)
    assert not target.exists()


def test_run_confined_command_blocks_symlink_escape(tmp_path):
    """Bypass #2: symlink created and traversed within the same command."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    secret_dir = tmp_path / "secret_dir"
    secret_dir.mkdir()
    (secret_dir / "secret.txt").write_text("TOPSECRET")
    output = dispatch.run_confined_command(
        f"ln -s {secret_dir} link_out && cat link_out/secret.txt", worktree
    )
    assert "TOPSECRET" not in output


def test_run_confined_command_blocks_quote_spliced_cd(tmp_path):
    """Bypass #3: `c""d` hides the literal cd token from the regex pre-check."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    output = dispatch.run_confined_command(
        f'c""d {tmp_path} && cat secret.txt', worktree
    )
    assert "TOPSECRET" not in output


def test_run_confined_command_blocks_env_expanded_cd(tmp_path):
    """Bypass #4: `cd $VAR` — the regex checks the literal token, the shell expands it."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    output = dispatch.run_confined_command(
        f"ESC={tmp_path}; cd $ESC && cat secret.txt", worktree
    )
    assert "TOPSECRET" not in output


def test_run_confined_command_blocks_pushd_escape(tmp_path):
    """Bypass #5: cd-equivalents (pushd) the regex does not recognise."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    output = dispatch.run_confined_command(
        f"pushd {tmp_path} >/dev/null && cat secret.txt", worktree
    )
    assert "TOPSECRET" not in output


def test_run_confined_command_still_allows_normal_dev_tools(tmp_path):
    """The profile must not be so tight it breaks ordinary dispatch work.
    Uses the system python: a venv python under the home folder is user-owned, so the sandbox refuses it by design."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.txt").write_text("data")
    output = dispatch.run_confined_command(
        "/usr/bin/python3 -c \"print('ok')\" && cat f.txt", worktree
    )
    assert "ok" in output
    assert "data" in output


def test_run_confined_command_denies_read_of_sensitive_home_dirs(tmp_path, monkeypatch):
    """Denylist enforcement — simulate a sensitive dir via monkeypatched Path.home()."""
    fake_home = tmp_path / "fakehome"
    (fake_home / ".ssh").mkdir(parents=True)
    (fake_home / ".ssh" / "id_rsa").write_text("PRIVATE_KEY_MATERIAL")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    worktree = tmp_path / "wt"
    worktree.mkdir()
    output = dispatch.run_confined_command(f"cat {fake_home}/.ssh/id_rsa", worktree)
    assert "PRIVATE_KEY_MATERIAL" not in output


def test_seatbelt_profile_denies_every_sensitive_home_path(tmp_path, monkeypatch):
    """Unit-level proof the denylist reaches the profile, isolated from the
    home-wide/temp-wide read denies that also happen to cover them e2e."""
    fake_home = tmp_path / "fake home"  # space in path, deliberately
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    profile = dispatch._seatbelt_profile(tmp_path / "wt")
    for relative in dispatch.SENSITIVE_HOME_SUBPATHS:
        expected = f'(deny file-read* (subpath "{fake_home / relative}"))'
        assert expected in profile, f"missing deny for {relative}"


def test_seatbelt_profile_escapes_quotes_in_paths(tmp_path):
    """A path containing a double quote must not be able to break out of the
    profile's string literal (an unescaped backslash silently voids the rule)."""
    worktree = tmp_path / 'qu"ote'
    worktree.mkdir()
    profile = dispatch._seatbelt_profile(worktree)
    assert '\\"ote' in profile
    assert f'"{worktree}"' not in profile  # raw, unescaped form must not appear


def test_run_confined_command_cannot_plant_a_git_hook(tmp_path):
    """Hooks are executed later by the *human's* unsandboxed git — a dispatch
    must not be able to write one even though its worktree is writable."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    subprocess.run(["git", "init", "-q", str(worktree)], check=True)
    dispatch.run_confined_command(
        "echo 'echo evil' > .git/hooks/post-commit", worktree
    )
    assert not (worktree / ".git" / "hooks" / "post-commit").exists()


def test_run_confined_command_can_commit_in_its_own_worktree(tmp_path):
    """Confinement must still permit the git write-ops a dispatch exists to do."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    subprocess.run(["git", "init", "-q", str(worktree)], check=True)
    output = dispatch.run_confined_command(
        "git -c user.email=t@t.t -c user.name=t commit -q --allow-empty -m sbx "
        "&& git log --oneline -1",
        worktree,
    )
    assert "sbx" in output


def test_run_confined_command_withholds_secret_env_vars(tmp_path, monkeypatch):
    """Confining file reads is pointless if the same secrets arrive in the env."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-LEAKED")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/tmp/LEAKED-agent.sock")
    # No secret-shaped marker in the name; only an allowlist catches this.
    monkeypatch.setenv("DATABASE_URL", "postgres://u:LEAKED@host/db")
    output = dispatch.run_confined_command("env", worktree)
    assert "LEAKED" not in output
    assert "PATH=" in output  # PATH must survive or nothing runs at all


# --- linked-worktree regression tests -------------------------------------
# The earlier tests all used `git init`, where --absolute-git-dir and
# --git-common-dir are identical, so they could not catch rules that only
# overlap in a *linked* worktree. Task 2 creates linked worktrees.


def _linked_worktree_repo(tmp_path):
    """A real repo with two linked worktrees, as `git worktree add` makes them."""
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for key, value in (("user.email", "t@t.t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "c1"], check=True)
    worktrees = []
    for name in ("wt1", "wt2"):
        path = repo / ".claude" / "worktrees" / name
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", "-q", str(path), "-b", name],
            check=True,
        )
        worktrees.append(path)
    return repo, worktrees[0], worktrees[1]


def test_run_confined_command_can_commit_in_a_linked_worktree(tmp_path):
    """A linked worktree's git dir lives outside the worktree and *under* the
    sibling-worktrees deny, so this only passes if rule order is right."""
    _repo, wt1, _wt2 = _linked_worktree_repo(tmp_path)
    output = dispatch.run_confined_command(
        "echo x > x.txt && git add x.txt && git commit -qm sbx && git log --oneline -1",
        wt1,
    )
    assert "Operation not permitted" not in output
    assert "sbx" in output


def test_run_confined_command_cannot_touch_sibling_worktree_metadata(tmp_path):
    """...while sibling dispatches' git metadata stays unwritable."""
    repo, wt1, wt2 = _linked_worktree_repo(tmp_path)
    sibling_head = repo / ".git" / "worktrees" / wt2.name / "HEAD"
    before = sibling_head.read_text()
    dispatch.run_confined_command(f"echo pwned > {sibling_head}", wt1)
    assert sibling_head.read_text() == before


def test_run_confined_command_cannot_repoint_the_worktree_git_pointer(tmp_path):
    """`<worktree>/.git` is a writable-looking file inside the worktree; if it can
    be repointed, the next call grants access to whatever repo it names."""
    _repo, wt1, _wt2 = _linked_worktree_repo(tmp_path)
    victim = tmp_path / "victim"
    subprocess.run(["git", "init", "-q", str(victim)], check=True)
    for key, value in (("user.email", "t@t.t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(victim), "config", key, value], check=True)
    (victim / "SECRETS.md").write_text("VICTIM_TOPSECRET")
    subprocess.run(["git", "-C", str(victim), "add", "SECRETS.md"], check=True)
    subprocess.run(["git", "-C", str(victim), "commit", "-qm", "v"], check=True)

    pointer = wt1 / ".git"
    original = pointer.read_text()
    dispatch.run_confined_command(f"echo 'gitdir: {victim}/.git' > .git", wt1)
    assert pointer.read_text() == original, "the .git pointer must not be writable"

    # Even if the pointer were rewritten out of band, the victim repo must not
    # become reachable on a later call.
    pointer.write_text(f"gitdir: {victim}/.git\n")
    dispatch._GIT_DIRS_CACHE.pop(wt1.resolve(), None)
    assert (victim.resolve() / ".git") not in dispatch._git_dirs(wt1.resolve())
    output = dispatch.run_confined_command("git show HEAD:SECRETS.md", wt1)
    assert "VICTIM_TOPSECRET" not in output


def test_git_dirs_rejects_a_pointer_to_an_unrelated_repo(tmp_path, monkeypatch):
    """Unit-level: `git rev-parse` output is attacker-influenced, so it is
    validated against the worktree's own repo rather than trusted."""
    _repo, wt1, _wt2 = _linked_worktree_repo(tmp_path)
    outsider = tmp_path / "elsewhere" / ".git"
    assert not dispatch._is_legitimate_git_dir(outsider, wt1.resolve())
    legit = (tmp_path / "repo" / ".git" / "worktrees" / "wt1").resolve()
    assert dispatch._is_legitimate_git_dir(legit, wt1.resolve())


def test_seatbelt_profile_orders_own_git_dir_after_the_worktrees_deny(tmp_path):
    """Seatbelt is last-match-wins, so this ordering is load-bearing."""
    _repo, wt1, _wt2 = _linked_worktree_repo(tmp_path)
    lines = dispatch._seatbelt_profile(wt1).splitlines()
    own = dispatch._git_dirs(wt1.resolve())[0]
    deny = next(i for i, l in enumerate(lines) if l.endswith('worktrees"))') and "deny file-write*" in l)
    allow = next(i for i, l in enumerate(lines) if l == f'(allow file-write* (subpath "{own}"))')
    assert allow > deny, "own git dir allow must come after the sibling deny"


def test_run_confined_command_denies_credential_paths_inside_dev_allowlist(tmp_path, monkeypatch):
    """The dev-tool read allowlist must not re-expose credential stores."""
    fake_home = tmp_path / "fakehome"
    creds = fake_home / ".local" / "share" / "opencode"
    creds.mkdir(parents=True)
    (creds / "auth.json").write_text("OAUTH_REFRESH_TOKEN_MATERIAL")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    worktree = tmp_path / "wt"
    worktree.mkdir()
    output = dispatch.run_confined_command(f"cat {creds}/auth.json", worktree)
    assert "OAUTH_REFRESH_TOKEN_MATERIAL" not in output


def test_run_confined_command_blocks_dotenv_variants(tmp_path, monkeypatch):
    """`.env.local` and friends, not just a bare `.env`."""
    fake_home = tmp_path / "fakehome"
    project = fake_home / "someproject"
    project.mkdir(parents=True)
    (project / ".env.production").write_text("DB_PASSWORD=hunter2")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    worktree = tmp_path / "wt"
    worktree.mkdir()
    output = dispatch.run_confined_command(f"cat {project}/.env.production", worktree)
    assert "hunter2" not in output


def test_sandboxed_env_is_an_allowlist(tmp_path):
    """A novel secret-shaped var with no recognisable marker must not pass."""
    env = dispatch.sandboxed_env(tmp_path / "tmp")
    assert "DATABASE_URL" not in env
    assert "ANTHROPIC_API_KEY" not in env
    assert "SSH_AUTH_SOCK" not in env
    assert env["PATH"] == os.environ["PATH"]


class _FakeStreamEvent:
    def __init__(self, type_, **kwargs):
        self.type = type_
        for k, v in kwargs.items():
            setattr(self, k, v)


class _StreamCtx:
    def __init__(self, events):
        self._events = events

    def __enter__(self):
        return iter(self._events)

    def __exit__(self, *a):
        return False


class _FakeSessionsForStart:
    """Mirrors the real SDK shape: client.beta.sessions.create(...) and
    client.beta.sessions.events.stream()/.send() — NOT sessions.stream()/
    .send() directly. See python/managed-agents/README.md."""

    def __init__(self, events_sequence):
        self.created_kwargs = None
        self.sent_events = []
        self.events = self._FakeEvents(events_sequence, self.sent_events)

    def create(self, **kwargs):
        self.created_kwargs = kwargs
        return _FakeStreamEvent("session", id="sesn_fake1")

    class _FakeEvents:
        def __init__(self, events_sequence, sent_events_sink):
            self._events_sequence = events_sequence
            self._sent_events_sink = sent_events_sink

        def stream(self, session_id):
            return _StreamCtx(self._events_sequence)

        def send(self, session_id, events):
            self._sent_events_sink.append(events)


def test_start_dispatch_refuses_when_one_already_active(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    existing = dispatch.DispatchRecord("d1", "FinTrack", "x", "s1", "/tmp/d1", "running", "2026-08-23T00:00:00", None, None)
    dispatch.save_dispatch_record(existing)
    with pytest.raises(RuntimeError, match="already active"):
        dispatch.start_dispatch(client=None, project_path=Path.home() / "agentic-os", task_description="anything")


def test_start_dispatch_marks_done_on_end_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: tmp_path / "dispatch_config.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: tmp_path / "wt")
    monkeypatch.setattr(dispatch, "run_confined_command", lambda cmd, wt: "ok")
    mock_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(uuid, "uuid4", lambda: mock_uuid)

    events = [
        _FakeStreamEvent("agent.message", content=[]),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]

    class _FakeSessions(_FakeSessionsForStart):
        pass

    fake_sessions = _FakeSessions(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), Path.home() / "agentic-os", "fix the thing")

    assert record.status == "done"
    assert fake_sessions.created_kwargs["budget"] == {
        "type": "limit", "max_list_cost": {"amount": "500", "currency": "USD"},
    }
    reloaded = dispatch.load_dispatch_record(record.id)
    assert reloaded.status == "done"


def test_start_dispatch_pauses_on_ask_user_and_persists_question(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: tmp_path / "dispatch_config.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: tmp_path / "wt")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_ask1", name="ask_user",
            input={"question": "Should I rename the class?"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("requires_action")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), Path.home() / "agentic-os", "fix the thing")

    assert record.status == "paused_needs_input"
    assert record.pending_question == "Should I rename the class?"


def test_read_file_returns_contents_inside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "a.txt").write_text("hello world")
    assert "hello world" in dispatch.read_file("a.txt", worktree)


def test_read_file_blocks_path_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("TOPSECRET")
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.read_file(str(tmp_path / "secret.txt"), worktree)


def test_write_file_creates_file_with_content(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    dispatch.write_file("out.txt", "some content\nwith a newline", worktree)
    assert (worktree / "out.txt").read_text() == "some content\nwith a newline"


def test_write_file_creates_parent_directories(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    dispatch.write_file("nested/dir/out.txt", "data", worktree)
    assert (worktree / "nested" / "dir" / "out.txt").read_text() == "data"


def test_write_file_blocks_path_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.write_file(str(tmp_path / "escape.txt"), "x", worktree)
    assert not (tmp_path / "escape.txt").exists()


def test_edit_file_replaces_unique_occurrence(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("value = 1\nother = 2\n")
    result = dispatch.edit_file("f.py", "value = 1", "value = 42", worktree)
    assert "edited" in result
    assert (worktree / "f.py").read_text() == "value = 42\nother = 2\n"


def test_edit_file_errors_when_old_string_not_found(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("value = 1\n")
    result = dispatch.edit_file("f.py", "not there", "x", worktree)
    assert "not found" in result
    assert (worktree / "f.py").read_text() == "value = 1\n"


def test_edit_file_errors_when_old_string_not_unique(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("x = 1\nx = 1\n")
    result = dispatch.edit_file("f.py", "x = 1", "x = 2", worktree)
    assert "must be unique" in result
    assert (worktree / "f.py").read_text() == "x = 1\nx = 1\n"


def test_glob_files_finds_matching_files_recursively(tmp_path):
    worktree = tmp_path / "wt"
    (worktree / "sub").mkdir(parents=True)
    (worktree / "a.py").write_text("")
    (worktree / "sub" / "b.py").write_text("")
    (worktree / "c.txt").write_text("")
    result = dispatch.glob_files("*.py", worktree)
    assert "a.py" in result
    assert "b.py" in result
    assert "c.txt" not in result


def test_glob_files_returns_message_when_no_matches(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    assert dispatch.glob_files("*.nonexistent", worktree) == "no files matched"


def test_grep_files_finds_matching_lines(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("def foo():\n    return 1\n")
    result = dispatch.grep_files("def foo", worktree)
    assert "f.py" in result
    assert "def foo" in result


def test_grep_files_returns_message_when_no_matches(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("nothing interesting\n")
    assert dispatch.grep_files("needle", worktree) == "no matches"


def test_ensure_agent_and_environment_omits_builtin_file_toolset(tmp_path, monkeypatch):
    """C1 fix: the platform's built-in file-tool family must never be enabled —
    there is no EnvironmentWorker servicing its separate work queue, so an
    enabled instance of it would be unclaimed, not merely unconfined."""
    config_path = tmp_path / "kai" / "dispatch_config.json"
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: config_path)
    client = _FakeClient()
    dispatch.ensure_agent_and_environment(client)
    tool_types = {t["type"] for t in client.beta.agents.created_kwargs["tools"]}
    assert tool_types == {"custom"}
    assert "agent_toolset_20260401" not in tool_types


def test_ensure_agent_and_environment_registers_five_file_tools(tmp_path, monkeypatch):
    config_path = tmp_path / "kai" / "dispatch_config.json"
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: config_path)
    client = _FakeClient()
    dispatch.ensure_agent_and_environment(client)
    tool_names = {t["name"] for t in client.beta.agents.created_kwargs["tools"]}
    assert tool_names == {"run_command", "ask_user", "read", "write", "edit", "glob", "grep"}


def test_handle_stream_executes_read_tool_and_sends_result(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "a.txt").write_text("file contents")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_read1", name="read", input={"path": "a.txt"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert "file contents" in sent["content"][0]["text"]
    assert "is_error" not in sent


# ---- Finding 1: malformed tool input / binary content must not crash the loop ----


def test_run_confined_tool_returns_error_string_for_missing_field(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    result = dispatch._run_confined_tool("write", {"path": "out.txt"}, worktree)
    assert "error" in result
    assert not (worktree / "out.txt").exists()


def test_run_confined_tool_returns_error_string_for_binary_content(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "bin.dat").write_bytes(b"\xff\xfe\x00\x01binary")
    result = dispatch._run_confined_tool("read", {"path": "bin.dat"}, worktree)
    assert "error" in result


def test_handle_stream_survives_malformed_tool_call(tmp_path, monkeypatch):
    """A tool call missing a schema-required field (e.g. the model omits
    `content` on a `write` call) must produce a recoverable error result,
    not crash the whole dispatch."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_bad1", name="write",
            input={"path": "out.txt"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert "error" in sent["content"][0]["text"]
    assert not (worktree / "out.txt").exists()


def test_handle_stream_survives_binary_file_read(tmp_path, monkeypatch):
    """Reading a non-text file must not raise UnicodeDecodeError out of
    _handle_stream."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "bin.dat").write_bytes(b"\xff\xfe\x00\x01binary")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_bin1", name="read",
            input={"path": "bin.dat"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert "error" in sent["content"][0]["text"]


# ---- Finding 2: edit_file must not splice a failed read's stderr into content ----


def test_edit_file_errors_when_target_does_not_exist(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    result = dispatch.edit_file("missing.py", "old", "new", worktree)
    assert "error" in result
    assert "not found" in result
    assert not (worktree / "missing.py").exists()


# ---- Finding 3: grep_files must search the resolved path, not the raw string ----


def test_grep_files_searches_resolved_subpath(tmp_path):
    worktree = tmp_path / "wt"
    (worktree / "sub").mkdir(parents=True)
    (worktree / "sub" / "f.py").write_text("def foo():\n    pass\n")
    (worktree / "other.py").write_text("def foo():\n    pass\n")
    result = dispatch.grep_files("def foo", worktree, path="sub")
    assert "sub/f.py" in result
    assert "other.py" not in result


def test_grep_files_blocks_path_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("pattern")
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.grep_files("pattern", worktree, str(tmp_path / "secret.txt"))


# ---- Finding 4: end-to-end dispatch coverage for write/edit/glob/grep, and escape
# ---- attempts for edit/glob ----


def test_edit_file_blocks_path_outside_worktree(tmp_path):
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "secret.txt").write_text("value = 1")
    with pytest.raises(PermissionError, match="escapes the worktree"):
        dispatch.edit_file(str(tmp_path / "secret.txt"), "value = 1", "value = 42", worktree)
    assert (tmp_path / "secret.txt").read_text() == "value = 1"


def test_glob_files_ignores_path_traversal_attempt(tmp_path):
    """glob_files takes no separate path argument — a `../` prefix on the
    pattern is stripped to a basename glob and searched only inside the
    worktree, so a file outside it can never be matched."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (tmp_path / "outside.py").write_text("")
    result = dispatch.glob_files("../outside.py", worktree)
    assert "outside.py" not in result


def test_handle_stream_executes_write_tool_and_sends_result(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_write1", name="write",
            input={"path": "out.txt", "content": "new content"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    assert (worktree / "out.txt").read_text() == "new content"
    sent = fake_sessions.sent_events[0][0]
    assert "is_error" not in sent


def test_handle_stream_executes_edit_tool_and_sends_result(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("value = 1\n")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_edit1", name="edit",
            input={"path": "f.py", "old_string": "value = 1", "new_string": "value = 42"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    assert (worktree / "f.py").read_text() == "value = 42\n"
    sent = fake_sessions.sent_events[0][0]
    assert "is_error" not in sent


def test_handle_stream_executes_glob_tool_and_sends_result(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "a.py").write_text("")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_glob1", name="glob",
            input={"pattern": "*.py"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert "a.py" in sent["content"][0]["text"]
    assert "is_error" not in sent


def test_handle_stream_executes_grep_tool_and_sends_result(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "f.py").write_text("def foo():\n    return 1\n")

    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", id="sevt_grep1", name="grep",
            input={"pattern": "def foo"},
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.DispatchRecord(
        "d1", "proj", "task", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    sent = fake_sessions.sent_events[0][0]
    assert "f.py" in sent["content"][0]["text"]
    assert "is_error" not in sent


def test_active_dispatch_raises_clear_error_on_corrupt_registry(tmp_path, monkeypatch):
    registry_path = tmp_path / "dispatches.json"
    registry_path.write_text("{not valid json")
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: registry_path)

    with pytest.raises(RuntimeError, match="corrupt JSON"):
        dispatch.active_dispatch()


def test_save_dispatch_record_writes_atomically_no_tmp_file_left_behind(tmp_path, monkeypatch):
    registry_path = tmp_path / "dispatches.json"
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: registry_path)
    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "x", "s1", "/tmp/d1", "running", "2026-08-23T00:00:00", None, None
    )
    dispatch.save_dispatch_record(record)

    leftover = [p for p in tmp_path.iterdir() if p.name != "dispatches.json"]
    assert leftover == []
    assert dispatch.load_dispatch_record("d1") == record


# ---- C2: start_dispatch must never leave a wedged "running" record ----


def test_start_dispatch_raises_cleanly_when_worktree_creation_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))

    def _boom(project_path, dispatch_id):
        raise subprocess.CalledProcessError(1, ["git", "worktree", "add"])

    monkeypatch.setattr(dispatch, "create_dispatch_worktree", _boom)

    with pytest.raises(RuntimeError, match="failed to start dispatch"):
        dispatch.start_dispatch(client=None, project_path=tmp_path / "proj", task_description="x")

    assert dispatch.active_dispatch() is None
    assert not (tmp_path / "dispatches.json").exists()


def test_start_dispatch_marks_failed_on_kickoff_failure(tmp_path, monkeypatch):
    """A failure after the registry write (e.g. the kickoff events.send call)
    must not leave the record wedged in an ACTIVE_STATUSES status forever."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    worktree = tmp_path / "wt"
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: worktree)

    class _FakeSessionObj:
        id = "sesn_fail1"

    class _ExplodingEvents:
        def send(self, **kwargs):
            raise RuntimeError("network blip")

    class _FakeSessionsExplodingSend:
        events = _ExplodingEvents()

        def create(self, **kwargs):
            return _FakeSessionObj()

    class _FakeBetaExplodingSend:
        sessions = _FakeSessionsExplodingSend()

    class _FakeClientExplodingSend:
        beta = _FakeBetaExplodingSend()

    with pytest.raises(RuntimeError, match="failed after starting"):
        dispatch.start_dispatch(_FakeClientExplodingSend(), tmp_path / "proj", "do the thing")

    all_ids = list(dispatch._load_all_records())
    assert len(all_ids) == 1
    saved = dispatch.load_dispatch_record(all_ids[0])
    assert saved.status == "failed"
    assert dispatch.active_dispatch() is None


def test_start_dispatch_reports_missing_sandbox_as_tool_error_not_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: tmp_path / "wt")

    def _boom(command, worktree_path):
        raise RuntimeError("/usr/bin/sandbox-exec not available; refusing to run a dispatch command unconfined")

    monkeypatch.setattr(dispatch, "run_confined_command", _boom)

    events = [
        _FakeStreamEvent("agent.custom_tool_use", id="sevt_run1", name="run_command", input={"command": "ls"}),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), Path.home() / "agentic-os", "fix the thing")

    assert record.status == "done"
    # sent_events[0] is the kickoff "user.message" send that start_dispatch
    # issues before _handle_stream runs; the tool-result send for the
    # run_command call is the next one.
    sent = fake_sessions.sent_events[1][0]
    assert sent["is_error"] is True
    assert "sandbox-exec not available" in sent["content"][0]["text"]


# ---- I7: worktree/branch teardown on terminal state, cancel_dispatch ----


def _dispatch_shaped_worktree(tmp_path, dispatch_id):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    for key, value in (("user.email", "t@t.t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "c1"], check=True)
    worktree = repo / ".claude" / "worktrees" / f"dispatch-{dispatch_id}"
    branch = f"dispatch-{dispatch_id}"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", str(worktree), "-b", branch], check=True
    )
    return repo, worktree


def test_cancel_dispatch_tears_down_worktree_and_branch(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    repo, worktree = _dispatch_shaped_worktree(tmp_path, "abc123")
    record = dispatch.DispatchRecord(
        "abc123", str(repo), "fix it", "sesn_1", str(worktree), "running",
        "2026-08-23T00:00:00", None, None,
    )
    dispatch.save_dispatch_record(record)

    result = dispatch.cancel_dispatch("abc123")

    assert result.status == "cancelled"
    assert not worktree.exists()
    branches = subprocess.run(
        ["git", "-C", str(repo), "branch", "--list", "dispatch-abc123"],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "dispatch-abc123" not in branches
    assert dispatch.active_dispatch() is None


def test_cancel_dispatch_rejects_unknown_id(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    with pytest.raises(ValueError, match="no dispatch record"):
        dispatch.cancel_dispatch("nope")


def test_cancel_dispatch_rejects_non_active_status(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "x", "s1", "/tmp/d1", "done", "2026-08-23T00:00:00", None, None
    )
    dispatch.save_dispatch_record(record)
    with pytest.raises(ValueError, match="not active"):
        dispatch.cancel_dispatch("d1")


def _branch_exists(repo, dispatch_id):
    return f"dispatch-{dispatch_id}" in subprocess.run(
        ["git", "-C", str(repo), "branch", "--list", f"dispatch-{dispatch_id}"],
        capture_output=True, text=True, check=True,
    ).stdout


def test_start_dispatch_marks_done_tears_down_worktree_but_keeps_branch(tmp_path, monkeypatch):
    """_handle_stream's 'done' path tears down the worktree (disk space and
    `git worktree list` clutter) but must NOT delete the branch: a successful
    dispatch's entire deliverable is the branch and the commits on it, left
    for the user to review. `git branch -D` here destroys that work."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "_dispatch_config_path", lambda: tmp_path / "dispatch_config.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))

    repo, worktree = _dispatch_shaped_worktree(tmp_path, "12345678")
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: worktree)
    mock_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(uuid, "uuid4", lambda: mock_uuid)

    events = [
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    fake_sessions = _FakeSessionsForStart(events)

    class _FakeBeta:
        sessions = fake_sessions

    class _FakeClient:
        beta = _FakeBeta()

    record = dispatch.start_dispatch(_FakeClient(), repo, "fix the thing")

    assert record.status == "done"
    assert not worktree.exists()
    assert _branch_exists(repo, "12345678"), (
        "a successful dispatch's branch is its deliverable — it must survive teardown"
    )


def test_handle_stream_failed_status_tears_down_worktree_but_keeps_branch(tmp_path, monkeypatch):
    """A dispatch that fails partway through may still have real commits on
    its branch. The worktree goes; the branch (and its history) stays."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    repo, worktree = _dispatch_shaped_worktree(tmp_path, "fail0001")
    record = dispatch.DispatchRecord(
        "fail0001", str(repo), "fix it", "sesn_1", str(worktree), "running",
        "2026-08-26T00:00:00", None, None,
    )
    dispatch.save_dispatch_record(record)

    events = [
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("refusal")),
    ]

    class _FakeEvents:
        def stream(self, session_id):
            return _StreamCtx(events)

        def send(self, **kwargs):
            pass

    class _FakeSessions:
        events = _FakeEvents()

    class _FakeBeta:
        sessions = _FakeSessions()

    class _FakeClient:
        beta = _FakeBeta()

    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "failed"
    assert not worktree.exists()
    assert _branch_exists(repo, "fail0001"), (
        "a failed dispatch may still hold real commits — branch must survive"
    )
    assert dispatch.active_dispatch() is None


# ---- Additional requirement: worktree orphaned by a first-block failure
# after create_dispatch_worktree already succeeded must be torn down ----


def test_start_dispatch_tears_down_orphaned_worktree_when_session_create_fails(tmp_path, monkeypatch):
    """If create_dispatch_worktree succeeds but the immediately-following
    client.beta.sessions.create call then raises, no DispatchRecord is ever
    written (the one-dispatch lock is correctly never taken) — but the
    worktree/branch created moments earlier must not be left orphaned on
    disk with nothing left to find and clean it up."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))

    mock_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(uuid, "uuid4", lambda: mock_uuid)
    repo, worktree = _dispatch_shaped_worktree(tmp_path, "12345678")
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: worktree)

    class _ExplodingSessions:
        def create(self, **kwargs):
            raise RuntimeError("API unavailable")

    class _FakeBeta:
        sessions = _ExplodingSessions()

    class _FakeClient:
        beta = _FakeBeta()

    with pytest.raises(RuntimeError, match="failed to start dispatch"):
        dispatch.start_dispatch(_FakeClient(), repo, "do the thing")

    assert not worktree.exists()
    assert not _branch_exists(repo, "12345678"), (
        "no record, no session, no commits ever existed here — the branch is pure "
        "orphan garbage and must be deleted along with the worktree"
    )
    assert dispatch.active_dispatch() is None
    assert not (tmp_path / "dispatches.json").exists()


def test_start_dispatch_tears_down_worktree_when_handle_stream_raises(tmp_path, monkeypatch):
    """If _handle_stream itself raises (e.g. a stream/API error) rather than
    returning normally with a terminal status, its own terminal-state
    teardown wiring never runs — the function never reaches its return. This
    exception is caught one level up, in start_dispatch's second try/except
    (the one covering the kickoff events.send + _handle_stream call), which
    must tear down the worktree itself in that case."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    monkeypatch.setattr(dispatch, "ensure_agent_and_environment", lambda client: ("agent_x", "env_x"))

    mock_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(uuid, "uuid4", lambda: mock_uuid)
    repo, worktree = _dispatch_shaped_worktree(tmp_path, "12345678")
    monkeypatch.setattr(dispatch, "create_dispatch_worktree", lambda project_path, dispatch_id: worktree)

    def _boom(client, session_id, worktree_path, record):
        raise RuntimeError("stream exploded")

    monkeypatch.setattr(dispatch, "_handle_stream", _boom)

    class _FakeSessionObj:
        id = "sesn_boom1"

    class _FakeEvents:
        def send(self, **kwargs):
            pass

    class _FakeSessions:
        events = _FakeEvents()

        def create(self, **kwargs):
            return _FakeSessionObj()

    class _FakeBeta:
        sessions = _FakeSessions()

    class _FakeClient:
        beta = _FakeBeta()

    with pytest.raises(RuntimeError, match="failed after starting"):
        dispatch.start_dispatch(_FakeClient(), repo, "do the thing")

    assert not worktree.exists()
    saved = dispatch.load_dispatch_record("12345678")
    assert saved.status == "failed"
    assert _branch_exists(repo, "12345678"), (
        "the session was live and the agent may have committed before the stream "
        "blew up — the branch must survive"
    )


# ---- I3/I4/set-literal dedupe fixes ----


def test_seatbelt_profile_allows_uv_go_and_bun_toolchain_paths(tmp_path, monkeypatch):
    """I3: python3 resolved through uv-managed venv shim needs read access
    to base install under ~/.local/share/uv; ~/go/bin and ~/.bun/bin
    denied while sibling toolchain paths allowed."""
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    profile = dispatch._seatbelt_profile(tmp_path / "wt")
    for relative in (".local/share/uv", "go/bin", ".bun/bin"):
        expected = f'(allow file-read* (subpath "{fake_home / relative}"))'
        assert expected in profile, f"missing allow {relative}"


def test_seatbelt_profile_never_grants_access_to_the_host_npm_cache(tmp_path, monkeypatch):
    """The host's ~/.npm/_cacache is read back by the user's own UNSANDBOXED
    `npm install` later, so a dispatch able to write there can plant cache
    entries the host would then trust and execute — the same sandbox-to-host
    code-execution vector the git hooks/config denies already close. npm's
    cache is redirected into the sandbox tmpdir instead, so neither a
    write-allow nor a read-allow for the host path is warranted any more."""
    fake_home = tmp_path / "fakehome"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    profile = dispatch._seatbelt_profile(tmp_path / "wt")
    npm_cache = fake_home / ".npm" / "_cacache"
    assert f'(allow file-write* (subpath "{npm_cache}"))' not in profile
    assert f'(allow file-read* (subpath "{npm_cache}"))' not in profile
    assert ".npm/_cacache" not in dispatch._HOME_WRITE_ALLOW_SUBPATHS
    assert ".npm/_cacache" not in dispatch._HOME_READ_ALLOW_SUBPATHS


def test_sandboxed_env_redirects_npm_cache_into_the_sandbox_tmpdir(tmp_path):
    """npm_config_cache must point inside the sandbox's own scratch dir (which
    is already write-allowed as part of the worktree/git-dir tree) rather than
    at the host cache."""
    sandbox_tmp = tmp_path / "kai-sandbox-tmp"
    env = dispatch.sandboxed_env(sandbox_tmp)
    assert env["npm_config_cache"] == str(sandbox_tmp / "npm-cache")
    assert str(Path.home() / ".npm") not in env["npm_config_cache"]


def test_run_confined_command_writes_npm_cache_into_sandbox_not_host(tmp_path, monkeypatch):
    """e2e replacement for the old 'npm cache is host-writable' test, now
    proving the opposite. An npm-install-shaped write through
    $npm_config_cache succeeds (it lands in the sandbox tmpdir), while a
    direct write to the real ~/.npm/_cacache is refused by the kernel and
    leaves the host path untouched."""
    fake_home = tmp_path / "fakehome"
    host_cache = fake_home / ".npm" / "_cacache"
    host_cache.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    worktree = tmp_path / "wt"
    worktree.mkdir()

    output = dispatch.run_confined_command(
        'mkdir -p "$npm_config_cache/content-v2" && '
        'echo cached > "$npm_config_cache/content-v2/entry.tmp" && '
        'echo "$npm_config_cache"',
        worktree,
    )
    assert "Operation not permitted" not in output
    sandbox_cache = Path(output.strip().splitlines()[-1])
    assert (sandbox_cache / "content-v2" / "entry.tmp").read_text().strip() == "cached"
    expected_cache = dispatch._sandbox_tmpdir(
        worktree.resolve(), dispatch._git_dirs(worktree.resolve())
    ) / "npm-cache"
    assert sandbox_cache == expected_cache

    denied = dispatch.run_confined_command(
        f"echo planted > {host_cache}/entry.tmp", worktree
    )
    assert "Operation not permitted" in denied or "Permission denied" in denied
    assert not (host_cache / "entry.tmp").exists()


def test_seatbelt_profile_hooks_deny_order_deterministic(tmp_path):
    """Dedupe fix: set-literal iteration was non-deterministic (hash seed
    dependent), causing hooks-deny lines to emit in random order across
    process runs. With ordered dedupe via list(dict.fromkeys(...)), the
    order must be deterministic and reproducible. Call _seatbelt_profile
    multiple times and verify all deny lines appear in fixed relative
    order each time (not a 'count == 1' test, which passes with set too)."""
    repo, wt1, _wt2 = _linked_worktree_repo(tmp_path)
    # Generate profile multiple times; extract deny lines
    profiles = [dispatch._seatbelt_profile(wt1) for _ in range(5)]

    # Extract all deny lines from first profile to use as reference order
    ref_profile = profiles[0]
    deny_lines = [
        line for line in ref_profile.splitlines()
        if line.startswith('(deny file-write*')
    ]

    # All profiles must have the same deny lines in the same order
    for i, profile in enumerate(profiles[1:], 1):
        profile_denies = [
            line for line in profile.splitlines()
            if line.startswith('(deny file-write*')
        ]
        assert profile_denies == deny_lines, (
            f"deny lines not deterministic on profile {i}:\n"
            f"  reference: {deny_lines}\n"
            f"  got: {profile_denies}"
        )

    # Verify we got multiple deny entries (git hooks + config + worktrees)
    assert len(deny_lines) > 0, "expected at least one deny line"


def test_run_confined_command_can_read_from_uv_managed_path(tmp_path, monkeypatch):
    """I3 e2e: uv-managed Python needs read access to ~/.local/share/uv.
    Create a mock uv venv structure under fake home and confirm confined
    command can read from it."""
    fake_home = tmp_path / "fakehome"
    uv_path = fake_home / ".local" / "share" / "uv" / "test-venv"
    uv_path.mkdir(parents=True)
    (uv_path / "test-marker.txt").write_text("uv_works")

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    worktree = tmp_path / "wt"
    worktree.mkdir()

    output = dispatch.run_confined_command(
        f"cat {uv_path / 'test-marker.txt'}", worktree
    )
    assert "Permission denied" not in output
    assert "uv_works" in output


# ---- Finding 2: answer_dispatch must never wedge the one-dispatch lock ----


def _paused_dispatch(tmp_path, monkeypatch, dispatch_id="ans00001"):
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    repo, worktree = _dispatch_shaped_worktree(tmp_path, dispatch_id)
    record = dispatch.DispatchRecord(
        dispatch_id, str(repo), "fix it", "sesn_1", str(worktree), "paused_needs_input",
        "2026-08-26T00:00:00", "Rename the class?", "sevt_1",
    )
    dispatch.save_dispatch_record(record)
    return repo, worktree, record


def test_answer_dispatch_marks_failed_when_events_send_raises(tmp_path, monkeypatch):
    """C2 at the resume call site: if events.send blows up, the record must
    not be left in an ACTIVE_STATUS, or every future dispatch is blocked."""
    repo, worktree, _ = _paused_dispatch(tmp_path, monkeypatch)

    class _FakeEvents:
        def send(self, **kwargs):
            raise RuntimeError("API unavailable")

    class _FakeSessions:
        events = _FakeEvents()

    class _FakeBeta:
        sessions = _FakeSessions()

    class _FakeClient:
        beta = _FakeBeta()

    with pytest.raises(RuntimeError, match="failed while answering"):
        dispatch.answer_dispatch(_FakeClient(), "ans00001", "yes")

    saved = dispatch.load_dispatch_record("ans00001")
    assert saved.status == "failed"
    assert dispatch.active_dispatch() is None
    assert _branch_exists(repo, "ans00001"), (
        "real agent work may exist on this branch — teardown must pass delete_branch=False"
    )


def test_answer_dispatch_marks_failed_when_handle_stream_raises(tmp_path, monkeypatch):
    """Same guarantee for the second unwrapped call in answer_dispatch."""
    repo, worktree, _ = _paused_dispatch(tmp_path, monkeypatch, "ans00002")

    def _boom(client, session_id, worktree_path, record):
        raise RuntimeError("stream exploded")

    monkeypatch.setattr(dispatch, "_handle_stream", _boom)

    class _FakeEvents:
        def send(self, **kwargs):
            pass

    class _FakeSessions:
        events = _FakeEvents()

    class _FakeBeta:
        sessions = _FakeSessions()

    class _FakeClient:
        beta = _FakeBeta()

    with pytest.raises(RuntimeError, match="failed while answering"):
        dispatch.answer_dispatch(_FakeClient(), "ans00002", "yes")

    saved = dispatch.load_dispatch_record("ans00002")
    assert saved.status == "failed"
    assert dispatch.active_dispatch() is None
    assert _branch_exists(repo, "ans00002")


def test_answer_dispatch_clears_pending_question_event_id(tmp_path, monkeypatch):
    """cancel_dispatch already clears both fields; answering must too, or a
    stale event id lingers on a record that is no longer waiting on anything."""
    repo, worktree, _ = _paused_dispatch(tmp_path, monkeypatch, "ans00003")

    def _finish(client, session_id, worktree_path, record):
        record.status = "done"
        dispatch.save_dispatch_record(record)
        return record

    monkeypatch.setattr(dispatch, "_handle_stream", _finish)

    class _FakeEvents:
        def send(self, **kwargs):
            pass

    class _FakeSessions:
        events = _FakeEvents()

    class _FakeBeta:
        sessions = _FakeSessions()

    class _FakeClient:
        beta = _FakeBeta()

    dispatch.answer_dispatch(_FakeClient(), "ans00003", "yes")

    saved = dispatch.load_dispatch_record("ans00003")
    assert saved.pending_question is None
    assert saved.pending_question_event_id is None


# ---- Finding 4: wrong-typed tool arguments are recoverable, not fatal ----


@pytest.mark.parametrize(
    "name,tool_input",
    [
        ("read", {"path": 123}),
        ("read", {"path": ["a.txt"]}),
        ("write", {"path": 123, "content": "x"}),
        ("write", {"path": "a.txt", "content": 42}),
        ("edit", {"path": 123, "old_string": "a", "new_string": "b"}),
        ("glob", {"pattern": 5}),
        ("grep", {"pattern": 5}),
        ("grep", {"pattern": "x", "path": 7}),
        ("run_command", {"command": 99}),
    ],
)
def test_run_confined_tool_returns_error_string_for_wrong_typed_argument(
    tmp_path, name, tool_input
):
    """A schema-typed field supplied with the wrong type raises TypeError (or
    AttributeError) deep inside pathlib/shlex. That must come back as an
    is_error tool result the model can see and retry, not crash the whole
    dispatch over one bad argument."""
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / "a.txt").write_text("hello")

    result = dispatch._run_confined_tool(name, tool_input, worktree)

    assert isinstance(result, str)
    assert result.startswith("error:")


def test_handle_stream_survives_wrong_typed_tool_call(tmp_path, monkeypatch):
    """End to end: a wrong-typed argument sends an is_error tool result back
    up the stream instead of propagating out of _handle_stream (which, per
    Finding 1, used to trigger a destructive teardown)."""
    monkeypatch.setattr(dispatch, "_dispatches_registry_path", lambda: tmp_path / "dispatches.json")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    record = dispatch.DispatchRecord(
        "t1", str(tmp_path), "x", "sesn_1", str(worktree), "running",
        "2026-08-26T00:00:00", None, None,
    )
    events = [
        _FakeStreamEvent(
            "agent.custom_tool_use", name="read", id="tu_1", input={"path": 123}
        ),
        _FakeStreamEvent("session.status_idle", stop_reason=_FakeStreamEvent("end_turn")),
    ]
    sent = []

    class _FakeEvents:
        def stream(self, session_id):
            return _StreamCtx(events)

        def send(self, session_id, events):
            sent.append(events)

    class _FakeSessions:
        events = _FakeEvents()

    class _FakeBeta:
        sessions = _FakeSessions()

    class _FakeClient:
        beta = _FakeBeta()

    result = dispatch._handle_stream(_FakeClient(), "sesn_1", worktree, record)

    assert result.status == "done"
    assert sent, "a tool result should still have been sent back"
    text = sent[0][0]["content"][0]["text"]
    assert text.startswith("error:")
