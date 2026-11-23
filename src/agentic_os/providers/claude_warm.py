"""Warm `claude` processes, fed by stream-json input, so a Kai command skips the ~1 s start-up.

Each Kai command runs as its own short child process (`agentic hands`), so the warm process cannot live
there. A small broker process owns it and listens on a Unix socket in the state dir. The first command
spawns the broker; the broker exits when idle. BrokerClient (used by the adapter) talks to it.

One process answers ONE command, then it is killed and the next one for the same system prompt starts in
the background. So every command starts a clean conversation (no earlier command leaks in) and the
start-up cost is off the critical path. One ready process is kept per (model, system prompt) key, at most
MAX_KEYS keys (hands plus one other caller such as the room). Quits after IDLE_S with no command (one
timer, no polling thread). Any failure raises WarmError: the caller falls back to the cold one-shot call."""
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
MAX_KEYS = 2
_MAX_BUDGET_USD = "0.10"  # a cap for one process life, which is one command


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


def _thread_bg(fn) -> None:
    threading.Thread(target=fn, daemon=True).start()


class WarmClaude:
    def __init__(self, spawn=_popen_spawn, timer_factory=threading.Timer, idle_s: float = IDLE_S,
                 max_keys: int = MAX_KEYS, on_idle=None, background=_thread_bg):
        self._on_idle = on_idle
        self._spawn, self._timer_factory, self._bg = spawn, timer_factory, background
        self._idle_s, self._max_keys = idle_s, max_keys
        self._lock = threading.Lock()
        self._slots: dict[tuple[str, str], tuple] = {}  # key -> (proc, cwd), oldest first
        self._gen = 0  # bumped by close/idle so a late refill does not respawn
        self._timer = None

    # -- process life --
    @staticmethod
    def _retire(slot) -> None:
        proc, cwd = slot
        proc.kill()
        shutil.rmtree(cwd, ignore_errors=True)

    def _stop_all(self) -> None:
        self._gen += 1
        slots, self._slots = list(self._slots.values()), {}
        for slot in slots:
            self._retire(slot)

    def _make(self, model: str, system: str) -> tuple:
        from .claude_cli_adapter import _env  # same allowlist env as the cold call

        argv = [
            "claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--setting-sources", "", "--disable-slash-commands", "--strict-mcp-config",
            "--settings", '{"disableAllHooks":true}', "--no-session-persistence",
            "--model", model, "--system-prompt", system,
            "--max-budget-usd", _MAX_BUDGET_USD, "--tools", "",
        ]
        cwd = tempfile.mkdtemp(prefix="kai-claude-warm-")
        try:
            return self._spawn(argv, cwd, _env()), cwd
        except (OSError, WarmError) as exc:
            shutil.rmtree(cwd, ignore_errors=True)
            raise WarmError(f"could not start claude: {type(exc).__name__}") from exc

    def _refill(self, key, gen: int) -> None:
        """Background: have one ready process for `key`; drop the oldest key beyond the limit."""
        with self._lock:
            if gen != self._gen or key in self._slots:
                return
            try:
                self._slots[key] = self._make(*key)
            except WarmError:
                return  # the next command starts one on demand
            while len(self._slots) > self._max_keys:
                self._retire(self._slots.pop(next(iter(self._slots))))

    def _idle_quit(self) -> None:
        if self._lock.acquire(blocking=False):
            try:
                self._stop_all()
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
            self._stop_all()

    # -- one command --
    def ask(self, model: str, system: str, text: str, timeout: float) -> str:
        key = (model, system)
        with self._lock:
            slot = self._slots.pop(key, None)
            if slot is not None and not slot[0].alive():
                self._retire(slot)
                slot = None
            if slot is None:
                slot = self._make(model, system)
            try:
                result = self._exchange(slot[0], text, timeout)
            except BaseException:
                self._retire(slot)  # a broken process is never reused
                raise
            finally:
                self._arm_timer()
            gen = self._gen
        # This process has seen a command: retire it and start the next clean one off the critical path.
        def next_one():
            self._retire(slot)
            self._refill(key, gen)

        self._bg(next_one)
        return result

    def prewarm(self, model: str, system: str) -> None:
        """Have one ready process for this key, off the caller's path. A no-op when one is ready."""
        key = (model, system)
        with self._lock:
            slot = self._slots.get(key)
            if slot is not None and slot[0].alive():
                self._arm_timer()
                return
            gen = self._gen
            self._arm_timer()
        self._bg(lambda: self._refill(key, gen))

    def _exchange(self, proc, text: str, timeout: float) -> str:
        line = json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"
        try:
            proc.write(line)
        except (OSError, ValueError) as exc:
            raise WarmError(f"write failed: {type(exc).__name__}") from exc
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise WarmError(f"no answer in {timeout:g}s")
            raw = proc.readline(left)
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
            if req.get("op") == "warm":
                warm.prewarm(req["model"], req["system"])
                out = {"ok": True, "result": ""}
                f.write((json.dumps(out) + "\n").encode("utf-8"))
                f.flush()
                return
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

    def warm(self, model: str, system: str, timeout: float = 3.0) -> bool:
        """Ask the broker to have one process ready for this key. Starts the broker if needed. Never raises."""
        try:
            c = self._connect(timeout)
        except (WarmError, OSError):
            return False
        try:
            f = c.makefile("rwb")
            f.write((json.dumps({"op": "warm", "model": model, "system": system}) + "\n").encode("utf-8"))
            f.flush()
            return bool(json.loads(f.readline() or b"{}").get("ok"))
        except (OSError, ValueError):
            return False
        finally:
            c.close()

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
