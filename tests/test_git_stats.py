import subprocess

from agentic_os import builds


def _git(cwd, *a):
    subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/opt/homebrew/bin"})


def test_commits_on_a_slash_named_job_branch_are_counted(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a").write_text("1")
    _git(repo, "add", "a")
    _git(repo, "commit", "-q", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "kai/build-x-12345678")
    job = builds.Job(id="12345678", project="p", request="r", status="finished",
                     branch="kai/build-x-12345678", worktree=str(repo))
    assert builds._git_stats(job) == (0, 0)  # nothing committed yet
    (repo / "b").write_text("2")
    assert builds._git_stats(job) == (0, 1)  # uncommitted file only
    _git(repo, "add", "b")
    _git(repo, "commit", "-q", "-m", "work")
    assert builds._git_stats(job) == (1, 0)  # one commit that no other branch has
