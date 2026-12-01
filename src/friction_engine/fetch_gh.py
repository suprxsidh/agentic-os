"""Inbound-only code-host fetcher. Runs OUTSIDE the sandbox.

It only reads from the code host with fixed queries. It never reads the engine
store, the token map or any log, and it sends no engine data anywhere.
It writes one JSON snapshot into the spool dir. It never prints titles or names.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import killswitch, paths

KEEP = 3
SEARCH_Q = "is:pr is:open author:@me"


class FetchError(Exception):
    """Fixed-text error. Never carries host data."""


def _api(gh: str, endpoint: str, *fields: str):
    argv = [gh, "api", endpoint]
    for f in fields:
        argv += ["-f", f]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                           shell=False)
    except (OSError, subprocess.SubprocessError):
        raise FetchError("gh_unavailable") from None
    if r.returncode != 0:
        raise FetchError("gh_failed")
    try:
        return json.loads(r.stdout or "null")
    except ValueError:
        raise FetchError("bad_json") from None


def _login(u) -> str | None:
    return u.get("login") if isinstance(u, dict) else None


def _repo_from_url(url: str) -> str:
    return "/".join(url.rstrip("/").split("/")[-2:])


def _snapshot(gh: str) -> dict:
    me = _login(_api(gh, "user")) or ""
    found = _api(gh, "search/issues", f"q={SEARCH_Q}", "per_page=50") or {}
    prs = []
    for it in found.get("items", []):
        repo = _repo_from_url(it.get("repository_url", ""))
        n = it.get("number")
        if not repo or not isinstance(n, int):
            continue
        base = f"repos/{repo}"
        pr = _api(gh, f"{base}/pulls/{n}") or {}
        reviews = _api(gh, f"{base}/pulls/{n}/reviews", "per_page=100") or []
        comments = _api(gh, f"{base}/issues/{n}/comments", "per_page=100") or []
        prs.append({
            "repo": repo,
            "number": n,
            "updated_at": pr.get("updated_at") or it.get("updated_at"),
            "requested": [l for l in map(_login, pr.get("requested_reviewers", [])) if l],
            "reviews": [{"login": _login(r.get("user")), "state": r.get("state"),
                         "submitted_at": r.get("submitted_at")} for r in reviews],
            "comments": [{"login": _login(c.get("user")), "at": c.get("created_at")}
                         for c in comments],
        })
    return {"fetched": time.time(), "me": me, "prs": prs}


def _prune(spool: Path) -> None:
    snaps = sorted(spool.glob("gh-*.json"))
    for old in snaps[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            pass


def fetch(spool_dir, gh: str = "gh"):
    """Write one snapshot. Returns its Path, or None if killed."""
    if killswitch.is_killed(paths.flags_dir()):
        return None
    spool = Path(spool_dir)
    spool.mkdir(parents=True, exist_ok=True)
    data = _snapshot(gh)
    final = spool / f"gh-{int(time.time())}.json"
    tmp = spool / (final.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, final)
    _prune(spool)
    return final


def main() -> int:
    try:
        out = fetch(paths.spool_dir())
    except FetchError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print("killed" if out is None else "ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
