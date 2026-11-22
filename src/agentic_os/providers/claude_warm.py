"""One warm `claude` process, fed by stream-json input, so a Kai command skips the ~1 s start-up.

Each Kai command runs as its own short child process (`agentic hands`), so the warm process cannot live
there. A small broker process owns it and listens on a Unix socket in the state dir. The first command
spawns the broker; the broker exits when idle. BrokerClient (used by the adapter) talks to it.

Started on the first command. Quits after IDLE_S with no command (one timer, no polling thread).
Restarts after MAX_COMMANDS commands, when the model or system prompt changes, or after any error.
Any failure raises WarmError: the caller falls back to the cold one-shot call."""
from __future__ import annotations

import json
import os
import selectors
import shutil
import subprocess
import tempfile
import threading
import time

IDLE_S = 600
MAX_COMMANDS = 20
_MAX_BUDGET_USD = "1.00"  # a cap for the whole process life (20 cheap commands), not per command


class WarmError(Exception):
    pass


class _PopenProc:
    """Thin wrapper: write one line, read one line with a timeout."""

    def __init__(self, argv, cwd, env):
        self._p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=False)
        self._buf = b""
        self._sel = selectors.DefaultSelector()
        self._sel.register(self._p.stdout, selectors.EVENT_READ)

    def write(self, line: str) -> None:
        self._p.stdin.write(line.encode("utf-8"))
        self._p.stdin.flush()

    def readline(self, timeout: float):
        deadline = time.monotonic() + timeout
        while b"\n" not in self._buf:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            if not self._sel.select(min(left, 0.5)):
                if self._p.poll() is not None:
                    raise WarmError("claude exited")
                continue
            chunk = os.read(self._p.stdout.fileno(), 65536)
            if not chunk:
                raise WarmError("claude closed its output")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def alive(self) -> bool:
        return self._p.poll() is None

    def kill(self) -> None:
        try:
            self._p.kill()
            self._p.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self._sel.close()


def _popen_spawn(argv, cwd, env):
    return _PopenProc(argv, cwd, env)


class WarmClaude:
    def __init__(self, spawn=_popen_spawn, timer_factory=threading.Timer, idle_s: float = IDLE_S,
                 max_commands: int = MAX_COMMANDS, on_idle=None):
        self._on_idle = on_idle
        self._spawn, self._timer_factory = spawn, timer_factory
        self._idle_s, self._max = idle_s, max_commands
        self._lock = threading.Lock()
        self._proc = None
        self._key: tuple[str, str] | None = None
        self._count = 0
        self._cwd: str | None = None
        self._timer = None

    # -- process life --
    def _stop(self) -> None:
        if self._proc is not None:
            self._proc.kill()
        self._proc, self._key, self._count = None, None, 0
        if self._cwd:
            shutil.rmtree(self._cwd, ignore_errors=True)
            self._cwd = None

    def _start(self, model: str, system: str) -> None:
        from .claude_cli_adapter import _env  # same allowlist env as the cold call

        argv = [
            "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--setting-sources", "", "--disable-slash-commands", "--strict-mcp-config",
            "--settings", '{"disableAllHooks":true}', "--no-session-persistence",
            "--model", model, "--system-prompt", system,
            "--max-budget-usd", _MAX_BUDGET_USD, "--tools", "",
        ]
        self._cwd = tempfile.mkdtemp(prefix="kai-claude-warm-")
        try:
            self._proc = self._spawn(argv, self._cwd, _env())
        except (OSError, WarmError) as exc:
            self._stop()
            raise WarmError(f"could not start claude: {type(exc).__name__}") from exc
        self._key, self._count = (model, system), 0

    def _idle_quit(self) -> None:
        if self._lock.acquire(blocking=False):
            try:
                self._stop()
            finally:
                self._lock.release()
            if self._on_idle:
                self._on_idle()

    def _arm_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = self._timer_factory(self._idle_s, self._idle_quit)
        self._timer.daemon = True
        self._timer.start()

    def close(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._stop()

    # -- one command --
    def ask(self, model: str, system: str, text: str, timeout: float) -> str:
        with self._lock:
            if (self._proc is None or self._key != (model, system) or self._count >= self._max
                    or not self._proc.alive()):
                self._stop()
                self._start(model, system)
            try:
                result = self._exchange(text, timeout)
            except BaseException:
                self._stop()  # a broken process is never reused
                raise
            finally:
                self._arm_timer()
            self._count += 1
            return result

    def _exchange(self, text: str, timeout: float) -> str:
        line = json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"
        try:
            self._proc.write(line)
        except (OSError, ValueError) as exc:
            raise WarmError(f"write failed: {type(exc).__name__}") from exc
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise WarmError(f"no answer in {timeout:g}s")
            raw = self._proc.readline(left)
            if raw is None:
                raise WarmError(f"no answer in {timeout:g}s")
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            if isinstance(ev, dict) and ev.get("type") == "result":
                if ev.get("is_error"):
                    raise WarmError("claude returned an error")
                return str(ev.get("result", ""))


# ---- broker: owns the warm process, serves one request at a time over a Unix socket ----
def socket_path() -> str:
    from ..config import state_dir

    return str(state_dir() / "warm_claude.sock")


def serve(path: str, warm: WarmClaude | None = None, idle_s: float = IDLE_S) -> None:
    """Blocks until idle. One thread (this one) plus WarmClaude's single idle timer."""
    import socket

    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        try:
            srv.bind(path)
        except OSError:
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                probe.connect(path)
                return  # another broker is alive
            except OSError:
                os.unlink(path)  # stale socket file
                srv.bind(path)
            finally:
                probe.close()
        os.chmod(path, 0o600)
        srv.listen(8)
        stop = threading.Event()

        def on_idle():
            stop.set()
            try:  # wake accept()
                w = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                w.connect(path)
                w.close()
            except OSError:
                pass

        warm = warm or WarmClaude(idle_s=idle_s, on_idle=on_idle)
        warm._on_idle = warm._on_idle or on_idle
        while not stop.is_set():
            conn, _ = srv.accept()
            with conn:
                _handle(conn, warm)
        warm.close()
    finally:
        srv.close()
        try:
            os.unlink(path)
        except OSError:
            pass


def _handle(conn, warm) -> None:
    f = conn.makefile("rwb")
    try:
        raw = f.readline()
        if not raw:
            return
        try:
            req = json.loads(raw)
            out = {"ok": True, "result": warm.ask(req["model"], req["system"], req["text"], float(req["timeout"]))}
        except Exception as exc:  # the client falls back to the cold call
            out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        f.write((json.dumps(out) + "\n").encode("utf-8"))
        f.flush()
    except OSError:
        pass
    finally:
        try:
            f.close()
        except OSError:
            pass


def _spawn_broker() -> None:
    import sys

    subprocess.Popen([sys.executable, "-m", "agentic_os.providers.claude_warm"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


class BrokerClient:
    """Same `ask` as WarmClaude, but through the broker. Starts the broker when none is listening."""

    def __init__(self, path: str | None = None, spawn_broker=_spawn_broker, start_wait_s: float = 5.0):
        self._path, self._spawn_broker, self._start_wait = path, spawn_broker, start_wait_s

    def _connect(self, timeout: float):
        import socket

        path = self._path or socket_path()
        deadline = time.monotonic() + self._start_wait
        spawned = False
        while True:
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            c.settimeout(timeout)
            try:
                c.connect(path)
                return c
            except OSError:
                c.close()
            if not spawned:
                try:
                    self._spawn_broker()
                except OSError as exc:
                    raise WarmError(f"could not start broker: {type(exc).__name__}") from exc
                spawned = True
            if time.monotonic() >= deadline:
                raise WarmError("broker did not start")
            time.sleep(0.05)

    def ask(self, model: str, system: str, text: str, timeout: float) -> str:
        c = self._connect(timeout)
        try:
            f = c.makefile("rwb")
            f.write((json.dumps({"model": model, "system": system, "text": text, "timeout": timeout}) + "\n").encode("utf-8"))
            f.flush()
            raw = f.readline()
        except OSError as exc:
            raise WarmError(f"broker I/O failed: {type(exc).__name__}") from exc
        finally:
            c.close()
        try:
            resp = json.loads(raw)
        except ValueError as exc:
            raise WarmError("broker sent no answer") from exc
        if not resp.get("ok"):
            raise WarmError(str(resp.get("error", "broker error")))
        return str(resp.get("result", ""))


_shared: BrokerClient | None = None


def shared() -> BrokerClient:
    global _shared
    if _shared is None:
        _shared = BrokerClient()
    return _shared


if __name__ == "__main__":
    serve(socket_path())
