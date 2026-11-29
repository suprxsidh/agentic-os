"""Black-box harness for phone block 1a, written from the plan only.

Topology: every party (Mac CLI, stand-in phone) talks to a transparent recording
proxy, which forwards to a local `wrangler dev` relay. The proxy lets tests see
and replay real wire traffic without knowing the wire format.
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RELAY_DIR = ROOT / "phone" / "relay"


def _free_port():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
    except PermissionError:
        s.close()
        pytest.skip("sandbox does not allow binding a local socket")
    p = s.getsockname()[1]
    s.close()
    return p


class Proxy:
    """Forwards to the relay; records requests; can drop chosen POSTs."""

    def __init__(self, target):
        self.target = target
        self.reqs = []  # every forwarded request: dict(method,path,headers,body,status)
        self.sends = []  # (path, body bytes, status) for POST /send
        self.dropped = []  # bodies swallowed, never seen by the relay
        self.drop_next_sends = 0  # swallow N sends, answer 200 {} without forwarding
        self.lock = threading.Lock()
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _go(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                is_send = self.command == "POST" and self.path.split("?")[0] == "/send"
                if is_send:
                    with outer.lock:
                        if outer.drop_next_sends > 0:
                            outer.drop_next_sends -= 1
                            out = b'{"ok":true}'
                            outer.dropped.append(body)
                            self.send_response(200)
                            self.send_header("Content-Type", "application/json")
                            self.send_header("Content-Length", str(len(out)))
                            self.end_headers()
                            self.wfile.write(out)
                            return
                status, data, ctype = outer.forward(self.command, self.path, body)
                with outer.lock:
                    outer.reqs.append({"method": self.command, "path": self.path,
                                       "headers": dict(self.headers), "body": body,
                                       "status": status})
                if is_send:
                    with outer.lock:
                        outer.sends.append((self.path, body, status))
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = do_DELETE = _go

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def forward(self, method, path, body, headers=None):
        hdrs = {"Content-Type": "application/json"}
        for k, v in (headers or {}).items():
            if k.lower() not in ("host", "content-length", "connection", "accept-encoding"):
                hdrs[k] = v
        req = urllib.request.Request(
            self.target + path, data=body if method != "GET" else None, method=method,
            headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get("Content-Type", "text/plain")
        except Exception as e:  # relay down
            return 502, str(e).encode(), "text/plain"

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class Env:
    def __init__(self, tmp, proxy, relay_state, name=""):
        tmp = tmp / name if name else tmp
        tmp.mkdir(exist_ok=True)
        self.tmp = tmp
        self.proxy = proxy
        self.relay_state = relay_state
        self.mac_dir = tmp / "mac"
        self.phone_dir = tmp / "phone"
        self.log = tmp / "phone_log.jsonl"
        self.mac_dir.mkdir()
        self.phone_dir.mkdir()
        self.env = {
            **os.environ,
            "PHONE_RELAY_URL": proxy.url,
            "AGENTIC_PHONE_DIR": str(self.mac_dir),
            "PHONE_LOG_PATH": str(self.log),
            "FAKE_PHONE_DIR": str(self.phone_dir),
            "PYTHONUNBUFFERED": "1",
        }

    def mac(self, *args, timeout=60, stdin=None):
        return subprocess.run(["uv", "run", "agentic", "phone", *args], cwd=ROOT, env=self.env,
                              capture_output=True, text=True, timeout=timeout, input=stdin)

    def phone(self, *args, timeout=60):
        return subprocess.run(["uv", "run", "python", "scripts/fake_phone.py", *args], cwd=ROOT,
                              env=self.env, capture_output=True, text=True, timeout=timeout)

    def pair(self):
        """Run the full pairing handshake. Returns the finished Mac-side output."""
        p = subprocess.Popen(["uv", "run", "agentic", "phone", "pair"], cwd=ROOT, env=self.env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
        lines, payload = [], None
        deadline = time.time() + 60
        while time.time() < deadline and payload is None:
            line = p.stdout.readline()
            if not line:
                break
            lines.append(line)
            s = line.strip()
            if s.startswith("{") and s.endswith("}"):
                try:
                    json.loads(s)
                    payload = s
                except ValueError:
                    pass
        assert payload, "pair printed no JSON payload:\n" + "".join(lines)
        fp = self.phone("pair", "--payload", payload)
        assert fp.returncode == 0, f"fake phone pair failed:\n{fp.stdout}\n{fp.stderr}"
        # the Mac asks for the fingerprint: type yes (retry in case it asks later)
        try:
            p.stdin.write("yes\n")
            p.stdin.flush()
        except BrokenPipeError:
            pass
        try:
            rest, _ = p.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            rest, _ = p.communicate()
            pytest.fail("pair did not finish:\n" + "".join(lines) + rest)
        out = "".join(lines) + (rest or "")
        assert p.returncode == 0, "pair failed:\n" + out
        return out

    def log_text(self):
        return self.log.read_text() if self.log.exists() else ""


def _wait_up(url, proc, secs=90):
    end = time.time() + secs
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError("wrangler exited early")
        try:
            urllib.request.urlopen(url + "/", timeout=2)
            return
        except urllib.error.HTTPError:
            return  # any HTTP answer means it is up
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("wrangler did not answer in time")


class Relay:
    def __init__(self, state):
        self.port = _free_port()  # kept across restarts
        self.state = state
        self.proc = None

    def start(self):
        cmd = ["wrangler", "dev", "--port", str(self.port), "--inspector-port",
               str(_free_port()), "--persist-to", str(self.state)]
        self.proc = subprocess.Popen(cmd, cwd=RELAY_DIR, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True,
                                     env={**os.environ, "WRANGLER_SEND_METRICS": "false", "CI": "1"})
        _wait_up(f"http://127.0.0.1:{self.port}", self.proc)

    def stop(self):
        if not self.proc:
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc = None


class Harness:
    def __init__(self, tmp, relay, proxy):
        self.tmp, self.relay, self.proxy = tmp, relay, proxy

    def env(self, name):
        return Env(self.tmp, self.proxy, self.relay.state, name)


@pytest.fixture
def harness(tmp_path):
    if shutil.which("wrangler") is None:
        pytest.skip("wrangler not installed")
    relay = Relay(tmp_path / "relay_state")
    proxy = None
    try:
        relay.start()
        proxy = Proxy(f"http://127.0.0.1:{relay.port}")
        yield Harness(tmp_path, relay, proxy)
    finally:
        if proxy:
            proxy.stop()
        relay.stop()


@pytest.fixture
def phone_env(harness):
    """Single Mac + stand-in phone, fresh relay per test (rate limits stay clear)."""
    return Env(harness.tmp, harness.proxy, harness.relay.state)
