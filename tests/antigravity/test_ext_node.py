"""The real extension.js under node, with a stub `vscode`. Also: key table parity and the vsix."""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from agentic_os import claude_sessions as cs

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "antigravity-ext"

HARNESS = r"""
const http = require("http"), fs = require("fs"), path = require("path");
const { createBridge } = require(process.argv[2] + "/extension.js");
const dir = process.argv[3];
const sent = [];
const mk = (pid, name) => ({ name, processId: Promise.resolve(pid),
  sendText: (t, nl) => sent.push([pid, t, nl]) });
const vscode = { window: { terminals: [mk(400, "zsh"), mk(401, "node"), { name: "x", processId: Promise.resolve(undefined), sendText() {} }] } };
const b = createBridge(vscode, { dir });
function call(port, route, body, o = {}) {
  return new Promise((resolve) => {
    const data = JSON.stringify(body || {});
    const req = http.request({ host: "127.0.0.1", port, path: route, method: o.method || "POST",
      headers: Object.assign({ "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data),
        Host: "127.0.0.1:" + port }, o.headers || {}) }, (res) => {
      let s = ""; res.on("data", (c) => (s += c)); res.on("end", () => resolve([res.statusCode, s ? JSON.parse(s) : null]));
    });
    req.on("error", (e) => resolve(["err", String(e)]));
    req.end(data);
  });
}
(async () => {
  const { port, file } = await b.start();
  const info = JSON.parse(fs.readFileSync(file, "utf8"));
  const mode = fs.statSync(file).mode & 0o777;
  const auth = { Authorization: "Bearer " + info.token };
  const out = { mode, port_ok: info.port === port, token_len: info.token.length, addr: b.info().port && "127.0.0.1" };
  out.no_token = (await call(port, "/terminals"))[0];
  out.bad_token = (await call(port, "/terminals", {}, { headers: { Authorization: "Bearer nope" } }))[0];
  out.bad_host = (await call(port, "/terminals", {}, { headers: Object.assign({ Host: "evil.example:" + port }, auth) }))[0];
  out.get = (await call(port, "/terminals", {}, { method: "GET", headers: auth }))[0];
  out.terminals = (await call(port, "/terminals", {}, { headers: auth }))[1];
  out.ctrl = (await call(port, "/send", { pid: 400, text: "a\x1b[A", newline: true }, { headers: auth }))[0];
  out.empty = (await call(port, "/send", { pid: 400, text: "" }, { headers: auth }))[0];
  out.long = (await call(port, "/send", { pid: 400, text: "a".repeat(2001) }, { headers: auth }))[0];
  out.unknown_pid = (await call(port, "/send", { pid: 999, text: "hi" }, { headers: auth }))[0];
  out.send_ok = (await call(port, "/send", { pid: 400, text: "hello", newline: true }, { headers: auth }))[0];
  out.send_nonl = (await call(port, "/send", { pid: 401, text: "yo" }, { headers: auth }))[0];
  out.key_ok = (await call(port, "/key", { pid: 400, key: "esc_esc" }, { headers: auth }))[0];
  out.key_bad = (await call(port, "/key", { pid: 400, key: "rm -rf" }, { headers: auth }))[0];
  out.key_proto = (await call(port, "/key", { pid: 400, key: "__proto__" }, { headers: auth }))[0];
  out.route = (await call(port, "/run", { cmd: "ls" }, { headers: auth }))[0];
  out.big = (await call(port, "/send", { pid: 400, text: "a".repeat(20000) }, { headers: auth }))[0];
  out.sent = sent;
  b.stop();
  out.file_gone = !fs.existsSync(file);
  console.log(JSON.stringify(out));
  process.exit(0);
})();
"""


def test_extension_under_node(tmp_path):
    h = tmp_path / "harness.js"
    h.write_text(HARNESS)
    r = subprocess.run(["node", str(h), str(EXT), str(tmp_path / "ag")], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["mode"] == 0o600 and o["port_ok"] and o["token_len"] >= 32
    assert (o["no_token"], o["bad_token"], o["bad_host"], o["get"]) == (403, 403, 403, 403)
    assert o["terminals"]["terminals"] == [{"name": "zsh", "pid": 400}, {"name": "node", "pid": 401}]
    assert (o["ctrl"], o["empty"], o["long"]) == (400, 400, 400)
    assert o["unknown_pid"] == 404 and o["send_ok"] == 200 and o["send_nonl"] == 200
    assert (o["key_bad"], o["key_proto"], o["route"]) == (400, 400, 404)
    assert o["big"] in (413, "err")
    # text, then Enter as its own write; raw sends never add a newline through sendText
    assert o["sent"][:2] == [[400, "hello", False], [400, "\r", False]]
    assert o["sent"][2] == [401, "yo", False]
    assert o["sent"][3:5] == [[400, "\u001b", False], [400, "\u001b", False]]
    assert len(o["sent"]) == 5
    assert o["file_gone"]


def test_extension_binds_loopback_only():
    src = (EXT / "extension.js").read_text()
    assert 'listen(0, "127.0.0.1"' in src
    assert "0.0.0.0" not in src
    for banned in ("child_process", "execSync", "execFile", "spawn(", "eval(", "onDidWriteTerminalData", "onDidWrite"):
        assert banned not in src


def test_key_table_matches_mac_side():
    t = json.loads((EXT / "keys.json").read_text())["keys"]
    for name, raw in cs.KEYS.items():
        assert t[name] == [raw]
    for name, chunks in cs.PHONE_KEYS.items():
        assert t[name] == list(chunks)
    assert set(t) == set(cs.KEYS) | set(cs.PHONE_KEYS)


def test_vsix_builds_without_vsce(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import build_antigravity_vsix as b
    finally:
        sys.path.pop(0)
    out = b.build(tmp_path)
    names = zipfile.ZipFile(out).namelist()
    assert {"[Content_Types].xml", "extension.vsixmanifest", "extension/package.json",
            "extension/extension.js", "extension/keys.json"} <= set(names)
