import errno
import socket
import subprocess
import sys
import threading

import pytest

from friction_engine import killswitch, sandbox

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="darwin only")

CONNECT = (
    "import socket,sys\n"
    "s=socket.socket(); s.settimeout(2)\n"
    "try:\n s.connect(('127.0.0.1',int(sys.argv[1]))); print('OK')\n"
    "except OSError as e: print('ERRNO',e.errno)\n"
)
DNS = (
    "import socket\n"
    "try:\n socket.getaddrinfo('example.com',80); print('RESOLVED')\n"
    "except socket.gaierror as e: print('GAIERROR',e.errno)\n"
    "except OSError as e: print('ERRNO',e.errno)\n"
)
SELFTEST = (
    "import sys\nsys.path.insert(0,sys.argv[2])\n"
    "from friction_engine import sandbox\n"
    "try:\n sandbox.egress_selftest(port=int(sys.argv[1])); print('PASS')\n"
    "except sandbox.EgressOpen as e: print('OPEN',e)\n"
)


@pytest.fixture
def listener():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    stop = False

    def loop():
        srv.settimeout(0.2)
        while not stop:
            try:
                c, _ = srv.accept()
                c.close()
            except OSError:
                pass

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    yield srv.getsockname()[1]
    stop = True
    t.join()
    srv.close()


def run(code, *args, sandboxed):
    argv = [sys.executable, "-c", code, *map(str, args)]
    if sandboxed:
        argv = sandbox.sandboxed_argv(argv)
    return subprocess.run(argv, capture_output=True, text=True, timeout=30).stdout.strip()


def test_connect_blocked_with_control(listener):
    assert run(CONNECT, listener, sandboxed=False) == "OK"
    out = run(CONNECT, listener, sandboxed=True)
    assert out == f"ERRNO {errno.EPERM}", f"child errno output: {out!r}"


def test_dns_blocked_in_sandbox():
    control = run(DNS, sandboxed=False)
    if control != "RESOLVED":
        pytest.xfail(f"control DNS did not resolve (offline?): {control}")
    out = run(DNS, sandboxed=True)
    assert out != "RESOLVED", out


def test_selftest_open_outside_passes_inside(listener):
    with pytest.raises(sandbox.EgressOpen):
        sandbox.egress_selftest(port=listener)
    import friction_engine
    src = str(__import__("pathlib").Path(friction_engine.__file__).parent.parent)
    assert run(SELFTEST, listener, src, sandboxed=True) == "PASS"
    assert run(SELFTEST, listener, src, sandboxed=False).startswith("OPEN")


def test_in_sandbox_marker():
    assert sandbox.in_sandbox() is False


def test_require_sandbox_writes_kill(tmp_path, listener):
    flags = tmp_path / "flags"
    with pytest.raises(sandbox.EgressOpen):
        sandbox.require_sandbox(flags, listener)
    assert killswitch.is_killed(flags)


def test_sandbox_missing_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "SANDBOX_EXEC", "/nonexistent/sandbox-exec")
    with pytest.raises(sandbox.SandboxUnavailable):
        sandbox.require_sandbox(tmp_path, 1)
    assert killswitch.is_killed(tmp_path)
