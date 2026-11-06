import plistlib
import subprocess

from agentic_os import presence


def _root(locked):
    return plistlib.dumps({"IOConsoleLocked": locked, "IOConsoleUsers": []})


def _fb(*states):
    return plistlib.dumps([{"IOPowerManagement": {"CurrentPowerState": s}} for s in states])


def _runner(root=None, fb=None, wrangler=None, boom=False):
    seen = []

    def run(args, **kw):
        seen.append(list(args))
        if boom:
            raise OSError("no ioreg")
        out = b""
        if "Root" in args:
            out = root if root is not None else _root(False)
        elif "IOMobileFramebufferAP" in args:
            out = fb if fb is not None else b""
        elif "IODisplayWrangler" in args:
            out = wrangler if wrangler is not None else b""
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr=b"")

    run.seen = seen
    return run


def test_awake_and_unlocked():
    assert presence.is_present(_runner(root=_root(False), fb=_fb(1, 1))) is True


def test_locked_screen():
    assert presence.is_present(_runner(root=_root(True), fb=_fb(1))) is False


def test_display_asleep():
    assert presence.is_present(_runner(root=_root(False), fb=_fb(0, 0, 0))) is False


def test_one_display_awake_is_enough():
    assert presence.is_present(_runner(root=_root(False), fb=_fb(0, 1))) is True


def test_intel_wrangler_fallback():
    w = plistlib.dumps([{"IOPowerManagement": {"CurrentPowerState": 0}}])
    assert presence.is_present(_runner(fb=b"", wrangler=w)) is False


def test_args_are_lists_no_shell():
    r = _runner(fb=_fb(1))
    presence.is_present(r)
    assert r.seen and all(isinstance(a, list) and a[0] == "ioreg" for a in r.seen)


def test_probe_error_returns_true_and_logs_once(capsys, monkeypatch):
    monkeypatch.setattr(presence, "_warned", False)
    assert presence.is_present(_runner(boom=True)) is True
    assert presence.is_present(_runner(boom=True)) is True
    out = capsys.readouterr().out
    assert out.count("managers: presence probe failed:") == 1


def test_garbage_output_returns_true(capsys, monkeypatch):
    monkeypatch.setattr(presence, "_warned", False)
    assert presence.is_present(_runner(root=b"not a plist")) is True
    assert "presence probe failed" in capsys.readouterr().out
