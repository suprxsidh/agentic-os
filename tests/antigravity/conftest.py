"""Fakes for the Antigravity write tests. Written from the spec only.

A real HTTP server on 127.0.0.1 plays the extension. No real editor, no real ps, no real wezterm.
"""
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agentic_os import claude_sessions as cs
from agentic_os import claude_transcripts as ct

HOME_APP = "/Applications/Antigravity IDE.app/Contents/MacOS/Electron"
CWD = "/Users/x/coding-projects/app"


class FakeExt:
    def __init__(self, state_dir, window="4242"):
        self.token = secrets.token_hex(32)
        self.terminals = [{"name": "zsh", "pid": 400}]
        self.calls = []          # (route, body)
        self.fail = None         # HTTP status to answer with
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if self.headers.get("Authorization") != f"Bearer {outer.token}":
                    return self._send(403, {"ok": False, "why": "forbidden"})
                if outer.fail:
                    return self._send(outer.fail, {"ok": False, "why": "boom"})
                outer.calls.append((self.path, body))
                if self.path == "/terminals":
                    return self._send(200, {"ok": True, "terminals": outer.terminals})
                return self._send(200, {"ok": True})

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.dir = state_dir / "antigravity"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.file = self.dir / f"{window}.json"
        self.write_file()

    def write_file(self, mode=0o600, token=None, port=None):
        self.file.write_text(json.dumps({"port": port or self.port, "token": token or self.token}))
        os.chmod(self.file, mode)

    def sent(self):
        return [c for c in self.calls if c[0] in ("/send", "/key")]

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ext(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("AGENTIC_STATE", str(state))
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "phone_log.jsonl"))
    e = FakeExt(state)
    e.log = tmp_path / "phone_log.jsonl"
    yield e
    e.stop()


class World:
    """Process table, transcripts and the cwd of Claude processes."""

    def __init__(self):
        self.procs = [
            {"pid": 300, "ppid": 1, "tty": "??", "comm": HOME_APP},
            {"pid": 400, "ppid": 300, "tty": "ttys010", "comm": "/bin/zsh"},
            {"pid": 500, "ppid": 400, "tty": "ttys010", "comm": "/usr/local/bin/claude"},
        ]
        self.cwds = {500: CWD}
        self.transcripts = [{"session_id": "sid-1", "cwd": CWD, "state": "idle", "mtime": 1000,
                             "title": "t", "last_assistant": "hello"}]
        self.lines = ["you: hi", "claude: hello"]

    def state(self, st):
        self.transcripts[0] = {**self.transcripts[0], "state": st}


@pytest.fixture
def world(ext, monkeypatch):
    w = World()

    def wez(*a, **k):
        raise cs.SessionError("wezterm not running")

    monkeypatch.setattr(cs, "_wezterm", wez)
    monkeypatch.setattr(cs, "_process_table", lambda: [dict(p) for p in w.procs])
    monkeypatch.setattr(cs, "_proc_cwd", lambda pid: w.cwds.get(pid, ""))
    monkeypatch.setattr(cs, "_transcripts", lambda: list(w.transcripts))
    monkeypatch.setattr(ct, "tail", lambda sid, n=60: list(w.lines))
    monkeypatch.setattr(ct, "pane_sessions", lambda: {})
    monkeypatch.setattr(ct, "list_recent", lambda: list(w.transcripts))
    monkeypatch.setattr(cs, "KEY_GAP_S", 0)
    w.ext = ext
    return w
