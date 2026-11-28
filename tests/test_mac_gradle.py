"""Mac Gradle block (B4). A fake runner stands in for Gradle and adb; nothing real runs."""
import subprocess

import pytest

from agentic_os import builds, mac_gradle as mg

NOW = 1_000_000.0
GB = 1024**3


@pytest.fixture
def env(tmp_path, monkeypatch):
    brain = tmp_path / "brain"
    wt = tmp_path / "wt"
    android = wt / "phone" / "android"
    android.mkdir(parents=True)
    (android / "gradlew").write_text("#!/bin/sh\n")
    proj = tmp_path / "proj"
    (proj / "phone" / "android").mkdir(parents=True)
    (proj / "phone" / "android" / "local.properties").write_text("sdk.dir=/x\n")
    job = builds.Job(id="abc12345", project="demo", request="r", status="finished", worktree=str(wt),
                     started="2026-11-27 10:00")
    builds.save_job(brain, job)
    calls = []

    def fake_run(argv, cwd, env_, timeout=0):
        calls.append({"argv": argv, "cwd": cwd, "env": env_, "props": (cwd / "local.properties").is_file()})
        for d in mg.SCRATCH_DIRS:
            (cwd / d).mkdir(parents=True, exist_ok=True)
        if argv[-1] == "assembleDebug" and fake_run.rc == 0:
            apk = cwd / mg.APK_REL
            apk.parent.mkdir(parents=True, exist_ok=True)
            apk.write_text("apk")
        return fake_run.rc, "out", ""

    fake_run.rc = 0
    monkeypatch.setattr(mg, "_run_process", fake_run)
    monkeypatch.setattr(mg, "_free_bytes", lambda: 100 * GB)
    monkeypatch.setattr(mg, "_project_folder", lambda b, p: proj)
    return type("E", (), {"brain": brain, "job": job, "android": android, "calls": calls, "run": fake_run})


def sync(fn):
    fn()


def card_of(env, kind):
    return next((k, v) for k, v in builds._load_cards(env.brain).items() if v["kind"] == kind)


def test_propose_saves_card_and_runs_nothing(env):
    line = mg.propose(env.brain, "demo", "apk", NOW)
    assert "Nothing runs" in line
    _, c = card_of(env, "apk_build")
    assert c["task"] == "apk" and c["sent"] is False and c["used"] is False and c["job_id"] == "abc12345"
    assert env.calls == []
    with pytest.raises(ValueError):
        mg.propose(env.brain, "demo", "deploy", NOW)
    cards = mg.pending_cards(env.brain, NOW)
    assert [x["kind"] for x in cards] == ["apk_build"] and cards[0]["to"] == "demo"
    assert mg.pending_cards(env.brain, NOW) == []


def test_1_under_20gb_free_nothing_runs(env, monkeypatch):
    monkeypatch.setattr(mg, "_free_bytes", lambda: 15 * GB)
    mg.propose(env.brain, "demo", "test", NOW)
    cid, c = card_of(env, "apk_build")
    ok, line, _, _ = mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    assert not ok and "20 GB" in line
    assert env.calls == []
    assert builds._load_cards(env.brain)[cid]["used"] is False


def test_2_install_card_only_after_assemble_passed(env):
    mg.propose(env.brain, "demo", "apk", NOW)
    cid, _ = card_of(env, "apk_build")
    env.run.rc = 1
    ok, *_ = mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    assert ok
    assert not any(v["kind"] == "apk_install" for v in builds._load_cards(env.brain).values())
    # passing run
    env.run.rc = 0
    mg.propose(env.brain, "demo", "apk", NOW + 1)
    cid2, _ = next((k, v) for k, v in builds._load_cards(env.brain).items()
                   if v["kind"] == "apk_build" and not v["used"])
    mg.answer(env.brain, cid2, "yes", "t", NOW + 1, spawn=sync)
    assert any(v["kind"] == "apk_install" for v in builds._load_cards(env.brain).values())
    # the test task never makes an install card
    c = env.calls[-1]
    assert c["argv"] == ["./gradlew", "--no-daemon", "-Dorg.gradle.jvmargs=-Xmx2g",
                         "-Pkotlin.compiler.execution.strategy=in-process", "assembleDebug"]
    assert c["cwd"] == env.android and c["props"] is True
    assert c["env"]["JAVA_HOME"] == mg.JAVA_HOME


def test_test_task_makes_no_install_card_and_cleans(env):
    mg.propose(env.brain, "demo", "test", NOW)
    cid, _ = card_of(env, "apk_build")
    ok, *_ = mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    assert ok and env.calls[0]["argv"][-1] == "testDebugUnitTest"
    assert not any(v["kind"] == "apk_install" for v in builds._load_cards(env.brain).values())
    assert builds._load_cards(env.brain)[cid]["used"] is True
    for d in mg.SCRATCH_DIRS:
        assert not (env.android / d).exists()


class FakeProc:
    pid = 4242

    def __init__(self):
        self.dead = False

    def poll(self):
        return 0 if self.dead else None


def test_3_tree_at_7gb_is_killed():
    proc, killed = FakeProc(), []

    def kill(p):
        killed.append(p.pid)
        p.dead = True

    why = mg._supervise(proc, 900, rss_of=lambda pid: 7 * GB, kill=kill, poll=0, sleep=lambda s: None)
    assert why == "memory" and killed == [4242]
    # a 2 GB tree is left alone and ends on its own
    proc2, calls = FakeProc(), []

    def rss(pid):
        calls.append(pid)
        if len(calls) > 2:
            proc2.dead = True
        return 2 * GB

    assert mg._supervise(proc2, 900, rss_of=rss, kill=kill, poll=0, sleep=lambda s: None) == ""


def test_timeout_kills(env):
    proc, killed, t = FakeProc(), [], [0.0]

    def clock():
        t[0] += 400
        return t[0]

    why = mg._supervise(proc, 900, rss_of=lambda p: 0, kill=lambda p: killed.append(1), poll=0,
                        clock=clock, sleep=lambda s: None)
    assert why == "time" and killed == [1]


def test_memory_kill_reported_and_cleaned(env, monkeypatch):
    def killed_run(argv, cwd, env_, timeout=0):
        (cwd / "build").mkdir(exist_ok=True)
        return -9, "", "memory"
    monkeypatch.setattr(mg, "_run_process", killed_run)
    mg.propose(env.brain, "demo", "apk", NOW)
    cid, _ = card_of(env, "apk_build")
    mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    assert "6 GB" in mg.result_file(env.brain, "demo", "abc12345").read_text()
    assert not (env.android / "build").exists()
    assert not any(v["kind"] == "apk_install" for v in builds._load_cards(env.brain).values())


def install_card(env):
    mg.propose(env.brain, "demo", "apk", NOW)
    cid, _ = card_of(env, "apk_build")
    mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    return next(k for k, v in builds._load_cards(env.brain).items() if v["kind"] == "apk_install")


@pytest.mark.parametrize("devices", [[], ["a", "b"]])
def test_4_zero_or_two_devices_no_install(env, monkeypatch, devices):
    iid = install_card(env)
    monkeypatch.setattr(mg, "_adb_devices", lambda: devices)
    installs = []
    monkeypatch.setattr(mg, "_adb_install", lambda s, a: installs.append(s) or (True, ""))
    ok, line, *_ = mg.answer(env.brain, iid, "yes", "t", NOW, spawn=sync)
    assert not ok and installs == []
    assert (env.android / mg.APK_REL).is_file()  # still there for a retry
    assert builds._load_cards(env.brain)[iid]["used"] is False


def test_one_device_installs_then_cleans(env, monkeypatch):
    iid = install_card(env)
    monkeypatch.setattr(mg, "_adb_devices", lambda: ["R5"])
    installs = []
    monkeypatch.setattr(mg, "_adb_install", lambda s, a: installs.append((s, a.name)) or (True, "Success"))
    ok, *_ = mg.answer(env.brain, iid, "yes", "t", NOW, spawn=sync)
    assert ok and installs == [("R5", "app-debug.apk")]
    assert builds._load_cards(env.brain)[iid]["used"] is True
    assert not (env.android / "app").exists() or not (env.android / mg.APK_REL).exists()


def test_5_scratch_dirs_gone_after_skip_and_install(env, monkeypatch):
    iid = install_card(env)
    for d in mg.SCRATCH_DIRS:
        assert (env.android / d).is_dir()  # the APK needs them until the tap
    ok, *_ = mg.answer(env.brain, iid, "no", "t", NOW, spawn=sync)
    assert ok
    for d in mg.SCRATCH_DIRS:
        assert not (env.android / d).exists()
    assert not (env.android / "local.properties").exists()
    assert builds._load_cards(env.brain)[iid]["used"] is True


def test_skip_on_build_card_cleans_only(env):
    mg.propose(env.brain, "demo", "apk", NOW)
    cid, _ = card_of(env, "apk_build")
    (env.android / "build").mkdir()
    ok, *_ = mg.answer(env.brain, cid, "no", "t", NOW, spawn=sync)
    assert ok and env.calls == [] and not (env.android / "build").exists()


def test_used_expired_and_unknown_refused(env):
    mg.propose(env.brain, "demo", "test", NOW)
    cid, c = card_of(env, "apk_build")
    assert not mg.answer(env.brain, "nope", "yes", "t", NOW)[0]
    assert not mg.answer(env.brain, cid, "yes", "t", c["expires"] + 1)[0]


def test_no_worktree_job_raises(env):
    with pytest.raises(ValueError):
        mg.propose(env.brain, "other", "test", NOW)


def test_tree_pids_walks_children():
    table = {1: (0, 10), 2: (1, 20), 3: (2, 30), 9: (0, 5)}
    assert sorted(mg._tree_pids(1, table)) == [1, 2, 3]


def test_adb_is_found_even_when_path_is_short(monkeypatch):
    monkeypatch.setattr(mg.shutil, "which", lambda name: None)
    monkeypatch.setattr(mg.os, "access", lambda p, m: p == "/opt/homebrew/bin/adb")
    monkeypatch.delenv("ANDROID_HOME", raising=False)
    monkeypatch.delenv("ANDROID_SDK_ROOT", raising=False)
    assert mg._adb() == "/opt/homebrew/bin/adb"


# ---- changed build files card -----------------------------------------------------------------

@pytest.mark.parametrize("rel,expected", [
    ("phone/android/build.gradle.kts", True), ("phone/android/app/build.gradle", True),
    ("phone/android/gradlew", True), ("phone/android/gradle/wrapper/gradle-wrapper.jar", True),
    ("phone/android/buildSrc/src/Main.kt", True), ("phone/android/gradle/libs.versions.toml", True),
    ("phone/android/gradle.properties", True), ("phone/android/app/src/Main.kt", False),
    ("src/agentic_os/mac_gradle.py", False)])
def test_is_build_file(rel, expected):
    assert mg.is_build_file(rel) is expected


def test_card_lists_changed_build_files(env, monkeypatch):
    monkeypatch.setattr(mg, "changed_build_files", lambda job: ["phone/android/build.gradle.kts"])
    mg.propose(env.brain, "demo", "apk", NOW)
    card = mg.pending_cards(env.brain, NOW)[0]
    assert "phone/android/build.gradle.kts" in card["text"] and "no sandbox" in card["text"]


def test_card_says_when_none_or_unknown(env, monkeypatch):
    monkeypatch.setattr(mg, "changed_build_files", lambda job: [])
    mg.propose(env.brain, "demo", "test", NOW)
    assert "No Gradle build files changed" in mg.pending_cards(env.brain, NOW)[0]["text"]
    monkeypatch.setattr(mg, "changed_build_files", lambda job: None)
    mg.propose(env.brain, "demo", "apk", NOW + 1)
    assert "could not check" in mg.pending_cards(env.brain, NOW + 1)[0]["text"]


def test_tap_refused_when_build_files_change_after_card(env, monkeypatch):
    monkeypatch.setattr(mg, "changed_build_files", lambda job: ["build.gradle"])
    mg.propose(env.brain, "demo", "apk", NOW)
    mg.pending_cards(env.brain, NOW)
    cid, _ = card_of(env, "apk_build")
    monkeypatch.setattr(mg, "changed_build_files", lambda job: ["build.gradle", "settings.gradle"])
    ok, line, _, _ = mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    assert not ok and "changed after the card" in line and env.calls == []
    assert card_of(env, "apk_build")[1]["used"] is True


def test_tap_runs_when_build_files_unchanged(env, monkeypatch):
    monkeypatch.setattr(mg, "changed_build_files", lambda job: ["build.gradle"])
    mg.propose(env.brain, "demo", "test", NOW)
    mg.pending_cards(env.brain, NOW)
    cid, _ = card_of(env, "apk_build")
    ok, *_ = mg.answer(env.brain, cid, "yes", "t", NOW, spawn=sync)
    assert ok and len(env.calls) == 1


def test_changed_build_files_reads_git(tmp_path, monkeypatch):
    out = {"rev-parse": "abc\n", "merge-base": "base\n",
           "diff": "src/x.py\nphone/android/app/build.gradle.kts\n",
           "status": " M phone/android/gradlew\n?? notes.md\n"}
    monkeypatch.setattr(builds, "_git_out", lambda wt, *a: out[a[0]])
    job = builds.Job(id="j", project="demo", request="r", status="finished", worktree=str(tmp_path))
    assert mg.changed_build_files(job) == ["phone/android/app/build.gradle.kts", "phone/android/gradlew"]
    monkeypatch.setattr(builds, "_git_out", lambda wt, *a: None)
    assert mg.changed_build_files(job) is None
