"""Run ONE room turn on a brain copy. Usage:
  run_room.py --brain <copy> [--session NAME] [--project P] "<message>"
Prints JSON: the reply, changed files, model calls, blocked job spawns.
Without --session the chat history is cleared first. With it, history stays.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REAL = Path.home() / "brain"
sys.path.insert(0, str(Path.home() / "agentic-os" / "src"))


def snap(root: Path) -> dict[str, str]:
    out = {}
    for p in root.rglob("*"):
        if p.is_file() and "_harness" not in p.parts and "_state" not in p.parts:
            out[str(p.relative_to(root))] = hashlib.md5(p.read_bytes()).hexdigest()
    return out


def real_snap() -> dict[str, float]:
    """Cheap fingerprint of the real brain places a room turn could write."""
    out = {}
    for sub in ("kai/managers", "kai/room-chats", "kai/builds", "projects", "kai/about"):
        for p in (REAL / sub).rglob("*"):
            if p.is_file():
                out[str(p)] = p.stat().st_mtime
    for f in ("kai/ledger.jsonl", "kai/inbox.jsonl", "kai/evening.json"):
        if (REAL / f).exists():
            out[f] = (REAL / f).stat().st_mtime
    return out


def branches(copy: Path) -> dict[str, str]:
    """Branch list of each project repo, so a job could not create one unseen."""
    sys.path.insert(0, str(Path.home() / "agentic-os" / "src"))
    from agentic_os import managers
    out = {}
    for name, path in managers.project_paths(copy).items():
        if (Path(path) / ".git").exists():
            r = subprocess.run(["git", "-C", path, "for-each-ref", "refs/heads"],
                               capture_output=True, text=True)
            out[name] = hashlib.md5(r.stdout.encode()).hexdigest()
    return out


def install_guards(h: Path, spawns: list, prompts: list):
    """Block job runners and worktrees. Log every model prompt in full."""
    real_popen = subprocess.Popen

    class Guard(real_popen):
        def __init__(self, args, *a, **kw):
            argv = [str(x) for x in (args if isinstance(args, (list, tuple)) else [args])]
            joined = " ".join(argv)
            # A job runner, or a claude call that may edit files. Model calls never do.
            if "agentic_os.builds" in joined or "acceptEdits" in joined \
                    or "--allowedTools" in joined:
                spawns.append(argv[:6])
                super().__init__(["true"], *a, **{**kw, "cwd": None})
                return
            super().__init__(args, *a, **kw)

    subprocess.Popen = Guard
    from agentic_os import cli, dispatch
    fake = h / "fake-worktree"

    def fake_worktree(project_path, dispatch_id, branch=None, **kw):
        spawns.append(["worktree-blocked", str(project_path), str(branch)])
        d = fake / str(dispatch_id)
        d.mkdir(parents=True, exist_ok=True)
        return d

    dispatch.create_dispatch_worktree = fake_worktree
    orig_build = cli._build_chain

    class Logging:
        def __init__(self, inner):
            self.inner = inner

        def complete(self, tier, system, messages):
            user = "\n".join(getattr(m, "content", str(m)) for m in messages)
            prompts.append({"tier": tier, "system": system, "user": user})
            return self.inner.complete(tier, system, messages)

        def __getattr__(self, name):
            return getattr(self.inner, name)

    cli._build_chain = lambda: Logging(orig_build())
    return cli


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brain", required=True)
    ap.add_argument("--session")
    ap.add_argument("--project")
    ap.add_argument("--entry", default="kai", help="kai (room) or say (one manager)")
    ap.add_argument("message")
    a = ap.parse_args()
    copy = Path(a.brain).expanduser().resolve()
    if not (copy / "_harness" / "COPY").exists() or copy == REAL.resolve():
        print("refuse: not a harness brain copy (no _harness/COPY marker)")
        return 1
    h = copy / "_harness"
    if not a.session:
        for f in (copy / "kai" / "room-chats").glob("*.jsonl"):
            f.unlink()
    os.environ["AGENTIC_BRAIN"] = str(copy)
    os.environ["AGENTIC_STATE"] = str(h / "state")
    os.environ["KAI_ROOM_LOG_DIR"] = str(copy / "kai" / "room-chats")
    for k in ("KAI_CALL_LOG", "KAI_STUB_MODEL"):
        os.environ.pop(k, None)
    (h / "state").mkdir(exist_ok=True)

    before, real_before, br_before = snap(copy), real_snap(), branches(copy)
    texts_before = {k: (copy / k).read_text(errors="replace") for k in before
                    if k.endswith((".md", ".json"))}
    spawns: list = []
    prompts: list = []
    cli = install_guards(h, spawns, prompts)
    argv = ["managers", "kai", "--", a.message] if a.entry == "kai" else \
        ["managers", "say", "--", a.project or "", a.message]
    buf = io.StringIO()
    t0 = time.time()
    err = ""
    with contextlib.redirect_stdout(buf):
        try:
            cli.main(argv)
        except SystemExit as e:
            err = f"SystemExit {e.code}"
        except Exception as e:  # report, do not hide
            err = f"{type(e).__name__}: {e}"
    raw = buf.getvalue().strip()
    try:
        reply = json.loads(raw.splitlines()[-1]) if raw else {}
    except ValueError:
        reply = {"unparsed": raw}
    after = snap(copy)
    changed = {"added": sorted(set(after) - set(before)),
               "removed": sorted(set(before) - set(after)),
               "modified": sorted(k for k in after if k in before and after[k] != before[k])}
    import difflib
    diffs = {}
    for k in changed["modified"]:
        if k in texts_before:
            d = list(difflib.unified_diff(texts_before[k].splitlines(),
                                          (copy / k).read_text(errors="replace").splitlines(),
                                          lineterm="", n=0))
            diffs[k] = d[:40]
    added_text = {k: (copy / k).read_text(errors="replace")[:2000]
                  for k in changed["added"] if k.startswith("kai/builds/")}
    real_after = real_snap()
    out = {"message": a.message, "reply": reply, "error": err,
           "seconds": round(time.time() - t0, 1), "changed_files": changed, "diffs": diffs, "added_text": added_text,
           "model_calls": len(prompts), "blocked_spawns": spawns,
           "branches_changed": sorted(k for k, v in branches(copy).items()
                                      if br_before.get(k) != v),
           "real_brain_changed": sorted(k for k in set(real_before) | set(real_after)
                                        if real_before.get(k) != real_after.get(k))}
    hist = h / "turns.jsonl"
    with hist.open("a") as f:
        f.write(json.dumps({"session": a.session, "message": a.message, "reply": reply,
                            "prompts": prompts, "spawns": spawns}, ensure_ascii=False) + "\n")
    (h / "last-prompts.json").write_text(json.dumps(prompts, ensure_ascii=False))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
