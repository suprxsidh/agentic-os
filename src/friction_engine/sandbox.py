"""Egress guard: the engine process must be unable to open a network socket.

PROFILE denies all `network*` operations under macOS sandbox-exec. Measured
on this Mac: the profile also blocks AF_UNIX bind/connect (EPERM), but
socket.socketpair() still works. A local socketpair is fine to allow.
This is the only engine module besides sender.py that may import socket,
and only for the self-test.
"""
import errno
import os
import socket
from pathlib import Path

from . import killswitch

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PROFILE = "(version 1)(allow default)(deny network*)"
ENV_MARKER = "FRICTION_ENGINE_SANDBOXED"


class EgressOpen(RuntimeError):
    """A network call succeeded or was not denied by the sandbox."""


class SandboxUnavailable(RuntimeError):
    """sandbox-exec is missing, so the engine fails closed."""


def sandboxed_argv(argv):
    return [SANDBOX_EXEC, "-p", PROFILE, "/usr/bin/env", f"{ENV_MARKER}=1", *argv]


def egress_selftest(host="127.0.0.1", port=None) -> None:
    """Return only if every network attempt is denied. Else raise EgressOpen."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    except PermissionError:
        s = None
    if s is not None:
        try:
            s.settimeout(2)
            s.connect((host, port if port is not None else 80))
        except PermissionError:
            pass
        except OSError as e:
            if e.errno not in (errno.EPERM, errno.EACCES):
                raise EgressOpen(f"connect not denied: {e!r}") from e
        else:
            raise EgressOpen(f"connected to {host}")
        finally:
            s.close()
    if port is None:
        try:
            socket.getaddrinfo("example.com", 80)
        except socket.gaierror:
            pass
        except PermissionError:
            pass
        else:
            raise EgressOpen("DNS lookup resolved")


def in_sandbox() -> bool:
    if os.environ.get(ENV_MARKER) != "1":
        return False
    try:
        egress_selftest()
    except EgressOpen:
        return False
    return True


def require_sandbox(flags_dir: Path, probe_port: int) -> None:
    if not os.path.exists(SANDBOX_EXEC):
        killswitch.kill(flags_dir, "sandbox-exec missing")
        raise SandboxUnavailable(SANDBOX_EXEC)
    try:
        egress_selftest(port=probe_port)
    except EgressOpen as e:
        killswitch.kill(flags_dir, f"egress self-test failed: {e}")
        raise


def probe_listener():
    """Open a TCP listener on 127.0.0.1 (random port) for the self-test. Returns (socket, port).
    Lives here because sandbox.py is the only engine module allowed to import socket."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    return srv, srv.getsockname()[1]
