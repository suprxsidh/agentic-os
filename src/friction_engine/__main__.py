"""Command line for the friction engine safeguards.

python -m friction_engine status | selftest | run | audit [--html PATH] | offers | mute ID | approve ID | block ID REASON | kill REASON | unkill

Nothing here makes a network call. `selftest` opens a TCP listener on 127.0.0.1 only
(through sandbox.py, the one module allowed to touch sockets) and proves that a
sandboxed child cannot reach it.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from friction_engine import audit, killswitch, paths, sandbox
from friction_engine.outbox import Outbox


def _lookup_fn():
    """Local token lookup for the plain form. Reads the encrypted store if it exists."""
    db = paths.data_dir() / "events.db"
    if not db.exists():
        return lambda tok: None
    from friction_engine.keys import load_or_create_key
    from friction_engine.store import Store
    st = Store(db, load_or_create_key("store"))
    try:
        mapping = st.load_tokens()
    finally:
        st.close()
    return lambda tok: (mapping.get(tok) or (None, None))[1]


def _outbox(lookup_raws=frozenset()) -> Outbox:
    return Outbox(paths.outbox_dir(), lambda: set(lookup_raws),
                  lambda: killswitch.is_killed(paths.flags_dir()))


def selftest() -> int:
    """Control: an unsandboxed child must reach a local listener. Test: a sandboxed child must not."""
    srv, port = sandbox.probe_listener()
    code = ("import sys\nfrom friction_engine.sandbox import egress_selftest, EgressOpen\n"
            f"try:\n    egress_selftest(port={port})\n    print('DENIED')\n"
            "except EgressOpen as e:\n    print('OPEN', e)\n")
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
    plain = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=30)
    boxed = subprocess.run(sandbox.sandboxed_argv([sys.executable, "-c", code]),
                           capture_output=True, text=True, env=env, timeout=30)
    srv.close()
    print(f"control (no sandbox): {plain.stdout.strip() or plain.stderr.strip()[-200:]}")
    print(f"engine  (sandboxed):  {boxed.stdout.strip() or boxed.stderr.strip()[-200:]}")
    ok = plain.stdout.startswith("OPEN") and boxed.stdout.strip() == "DENIED"
    if not ok:
        killswitch.kill(paths.flags_dir(), "selftest failed")
        print("SELFTEST FAILED: kill switch set")
        return 1
    print("SELFTEST PASSED: the sandboxed engine cannot open a network connection")
    return 0


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else "status"
    paths.ensure_dirs()
    if cmd == "status":
        ob = _outbox()
        print(f"data dir: {paths.data_dir()}")
        print(f"backup excluded: {paths.is_backup_excluded(paths.data_dir())}")
        print(f"killed: {killswitch.is_killed(paths.flags_dir())}")
        print(f"outbox: {ob.stats()}  hand approval on: {not ob.auto_ok()}")
        print("cloud sending: OFF (gated until the audit view is checked)")
        return 0
    if cmd == "selftest":
        return selftest()
    if cmd == "run":
        if selftest() != 0:
            return 1
        from friction_engine import launcher
        return launcher.main()
    if cmd == "audit":
        entries = audit.load_entries(paths.outbox_dir())
        lookup = _lookup_fn()
        if len(a) >= 3 and a[1] == "--html":
            audit.write_html(entries, lookup, Path(a[2]))
            print(f"wrote {a[2]}")
        else:
            print(audit.render_text(entries, lookup))
        return 0
    if cmd == "offers":
        from friction_engine.offers import Offers
        rows = Offers(paths.data_dir()).list_live()
        for r in rows:
            print(f"{r['id']}  {r['text']}")
        print(f"{len(rows)} offer(s). Details: python -m friction_engine audit")
        return 0
    if cmd == "mute" and len(a) == 2:
        from friction_engine.offers import Offers
        ok = Offers(paths.data_dir()).mute_id(a[1])
        print(f"muted {a[1]}" if ok else f"no offer {a[1]}")
        return 0 if ok else 1
    if cmd == "approve" and len(a) == 2:
        _outbox().approve(a[1]); print(f"approved {a[1]}"); return 0
    if cmd == "block" and len(a) >= 3:
        _outbox().block(a[1], " ".join(a[2:])); print(f"blocked {a[1]}"); return 0
    if cmd == "kill":
        killswitch.kill(paths.flags_dir(), " ".join(a[1:]) or "manual"); print("killed"); return 0
    if cmd == "unkill":
        killswitch.clear(paths.flags_dir()); print("kill switch cleared"); return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
