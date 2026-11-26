"use strict";
// Kai Terminal Bridge. Three calls only: list terminals, send text, send a named key.
// Never runs a command, never reads terminal output. Listens on 127.0.0.1 only; every
// request needs the per-window token. See docs/superpowers/specs/2026-11-26-antigravity-write.md.
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
const KEYFILE = require("./keys.json");

const MAX_BODY = 8192;
const MAX_TEXT = 2000;
const LOOPBACK = new Set(["127.0.0.1", "::ffff:127.0.0.1"]);

function stateDir() {
  return process.env.AGENTIC_STATE || path.join(os.homedir(), ".config", "agentic-os");
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

function hasControl(text) {
  for (const ch of text) {
    const c = ch.codePointAt(0);
    if (c < 32 || (c >= 127 && c <= 159)) return true;
  }
  return false;
}

// vscode: the vscode API (or a stub in tests). Returns { start(), stop(), info() }.
function createBridge(vscode, opts = {}) {
  const token = crypto.randomBytes(32).toString("hex");
  const dir = opts.dir || path.join(stateDir(), "antigravity");
  const file = path.join(dir, `${process.pid}.json`);
  const gap = KEYFILE.gap_ms;
  let server = null;
  let port = 0;

  async function terminals() {
    const out = [];
    for (const t of vscode.window.terminals) {
      let pid;
      try { pid = await t.processId; } catch (e) { pid = undefined; }
      if (Number.isInteger(pid) && pid > 0) out.push({ name: String(t.name), pid });
    }
    return out;
  }

  async function find(pid) {
    if (!Number.isInteger(pid)) return null;
    const list = vscode.window.terminals;
    for (const t of list) {
      let p;
      try { p = await t.processId; } catch (e) { p = undefined; }
      if (p === pid) return t;
    }
    return null;
  }

  async function handle(route, body) {
    if (route === "/terminals") return [200, { ok: true, terminals: await terminals() }];
    if (route === "/send") {
      if (typeof body.text !== "string" || !body.text) return [400, { ok: false, why: "text needed" }];
      if (body.text.length > MAX_TEXT) return [400, { ok: false, why: "text too long" }];
      if (hasControl(body.text)) return [400, { ok: false, why: "control characters" }];
      const t = await find(body.pid);
      if (!t) return [404, { ok: false, why: "no such terminal" }];
      t.sendText(body.text, false);
      if (body.newline === true) { await sleep(50); t.sendText("\r", false); }
      return [200, { ok: true }];
    }
    if (route === "/key") {
      const chunks = typeof body.key === "string" && Object.prototype.hasOwnProperty.call(KEYFILE.keys, body.key)
        ? KEYFILE.keys[body.key] : null;
      if (!chunks) return [400, { ok: false, why: "unknown key" }];
      const t = await find(body.pid);
      if (!t) return [404, { ok: false, why: "no such terminal" }];
      for (let i = 0; i < chunks.length; i++) {
        if (i) await sleep(gap);
        t.sendText(chunks[i], false);
      }
      return [200, { ok: true }];
    }
    return [404, { ok: false, why: "no such route" }];
  }

  function reply(res, code, obj) {
    const data = JSON.stringify(obj);
    res.writeHead(code, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) });
    res.end(data);
  }

  function authorised(req) {
    if (req.method !== "POST") return false;
    if (!LOOPBACK.has(req.socket.remoteAddress)) return false;
    if (req.headers.host !== `127.0.0.1:${port}`) return false;
    const m = /^Bearer (.+)$/.exec(req.headers.authorization || "");
    if (!m) return false;
    const a = Buffer.from(m[1]);
    const b = Buffer.from(token);
    return a.length === b.length && crypto.timingSafeEqual(a, b);
  }

  function onRequest(req, res) {
    if (!authorised(req)) { req.resume(); return reply(res, 403, { ok: false, why: "forbidden" }); }
    let size = 0;
    const parts = [];
    let dead = false;
    req.on("data", (c) => {
      size += c.length;
      if (size > MAX_BODY && !dead) { dead = true; reply(res, 413, { ok: false, why: "too big" }); req.destroy(); }
      else if (!dead) parts.push(c);
    });
    req.on("end", async () => {
      if (dead) return;
      let body;
      try { body = JSON.parse(Buffer.concat(parts).toString("utf8") || "{}"); } catch (e) {
        return reply(res, 400, { ok: false, why: "bad json" });
      }
      if (!body || typeof body !== "object" || Array.isArray(body)) return reply(res, 400, { ok: false, why: "bad json" });
      try {
        const [code, obj] = await handle(req.url, body);
        reply(res, code, obj);
      } catch (e) {
        reply(res, 500, { ok: false, why: "error" });
      }
    });
  }

  function writeInfo() {
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    const tmp = `${file}.tmp`;
    const fd = fs.openSync(tmp, "w", 0o600);
    fs.writeSync(fd, JSON.stringify({ port, token, pid: process.pid, ts: Date.now() / 1000 }));
    fs.closeSync(fd);
    fs.chmodSync(tmp, 0o600);
    fs.renameSync(tmp, file);
  }

  return {
    start() {
      return new Promise((resolve, reject) => {
        server = http.createServer(onRequest);
        server.on("error", reject);
        server.listen(0, "127.0.0.1", () => {
          port = server.address().port;
          try { writeInfo(); } catch (e) { return reject(e); }
          resolve({ port, file });
        });
      });
    },
    stop() {
      try { fs.unlinkSync(file); } catch (e) { /* already gone */ }
      if (server) { server.close(); server = null; }
    },
    info() { return { port, token, file }; },
  };
}

let bridge = null;

function activate(context) {
  const vscode = require("vscode");
  bridge = createBridge(vscode);
  bridge.start().catch((e) => vscode.window.showWarningMessage(`Kai Terminal Bridge did not start: ${e.message}`));
  context.subscriptions.push({ dispose: () => bridge && bridge.stop() });
}

function deactivate() { if (bridge) bridge.stop(); }

module.exports = { activate, deactivate, createBridge };
