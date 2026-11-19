// Relay for the Kai phone link. Stores sealed messages. Never decrypts.
import { DurableObject } from "cloudflare:workers";

const MAX_BODY = 64 * 1024;
const MAX_MAILBOX = 500;
const KEEP_S = 7 * 24 * 3600;
const TOKEN_S = 120;
const MAX_WAIT_S = 25;
const SKEW_S = 600;
const LISTEN_SKEW_S = 60; // plan: a /listen signature is valid for 60 s, and only once
const MAX_SEQ_JUMP = 10000;
const CREATE_LIMIT = 10;          // pair creates allowed per IP per window
const CREATE_WINDOW_S = 3600;
const PAIR_RE = /^[0-9a-f]{32}$/;
const enc = new TextEncoder();

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), { status, headers: { "content-type": "application/json" } });
const bad = (status, error) => json({ ok: false, error }, status);
const now = () => Math.floor(Date.now() / 1000);

function b64d(s) {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function verify(pkB64, message, sigB64) {
  try {
    const key = await crypto.subtle.importKey("raw", b64d(pkB64), { name: "Ed25519" }, false, ["verify"]);
    return await crypto.subtle.verify({ name: "Ed25519" }, key, b64d(sigB64), enc.encode(message));
  } catch {
    return false;
  }
}

async function sha256hex(s) {
  const d = await crypto.subtle.digest("SHA-256", enc.encode(s));
  return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const route = `${request.method} ${url.pathname}`;
    const routes = ["POST /pair/start", "POST /pair/finish", "POST /send", "GET /poll", "POST /ack", "GET /listen"];
    if (!routes.includes(route)) return bad(404, "not found");
    let pairId, body = null;
    if (request.method === "POST") {
      const text = await request.text();
      if (text.length > MAX_BODY) return bad(413, "too large");
      try { body = JSON.parse(text); } catch { return bad(400, "bad json"); }
      if (typeof body !== "object" || body === null) return bad(400, "bad json");
      pairId = body.pair_id;
    } else {
      pairId = url.searchParams.get("pair");
    }
    if (typeof pairId !== "string" || !PAIR_RE.test(pairId)) return bad(400, "bad pair id");
    const stub = env.PAIR.get(env.PAIR.idFromName(pairId));
    if (route === "GET /listen") {
      if (request.headers.get("Upgrade") !== "websocket") return bad(426, "websocket required");
      return stub.fetch(request);   // keep the upgrade headers; the object answers 101
    }
    if (route === "POST /pair/start" && (body.op || "create") === "create") {
      const ip = request.headers.get("cf-connecting-ip") || "unknown";
      if (!(await env.PAIR.get(env.PAIR.idFromName("ratelimit")).fetch(new Request(request.url, {
        method: "POST",
        headers: { "content-type": "application/json", "x-route": "RATE", "x-ip": ip },
        body: "{}",
      }))).ok) return bad(429, "too many pairings");
    }
    return stub.fetch(new Request(request.url, {
      method: "POST",
      headers: { "content-type": "application/json", "x-route": route },
      body: JSON.stringify({ body, query: Object.fromEntries(url.searchParams) }),
    }));
  },
};

export class PairDO extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.tables();
    this.waiters = { mac: [], phone: [] };
    // Answered by the runtime without waking the object, so idle sockets stay hibernated.
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  // Hibernation API: the object may sleep while sockets stay open. Mac sends nothing we need.
  async webSocketMessage(ws, message) {}
  async webSocketClose(ws, code, reason, wasClean) {
    try { ws.close(code === 1005 || code === 1006 ? 1000 : code, "bye"); } catch {}
  }
  async webSocketError(ws) {
    try { ws.close(1011, "error"); } catch {}
  }

  async listen(url) {
    if (this.get("state") !== "paired") return bad(404, "unknown pair");
    const q = Object.fromEntries(url.searchParams);
    const ts = Number.parseInt(q.ts ?? "", 10);
    if (q.from !== "mac" || !this.fresh(ts, LISTEN_SKEW_S) || !q.sig) return bad(400, "bad request");
    if (!(await verify(this.get("mac_sign"), `listen|${q.pair}|mac|${ts}`, q.sig))) return bad(401, "bad signature");
    // Each signed URL works once: ts must rise. A captured URL cannot be replayed.
    const last = Number.parseInt(this.get("listen_ts") ?? "0", 10);
    if (ts <= last) return bad(409, "listen signature already used");
    this.set("listen_ts", String(ts));
    // One Mac listener per pair: a new socket replaces older ones.
    for (const old of this.ctx.getWebSockets()) { try { old.close(4000, "replaced"); } catch {} }
    const pair = new WebSocketPair();
    this.ctx.acceptWebSocket(pair[1]);
    return new Response(null, { status: 101, webSocket: pair[0] });
  }

  nudge() {
    for (const ws of this.ctx.getWebSockets()) {
      try { ws.send('{"t":"new"}'); } catch {}
    }
  }

  closeSockets() {
    for (const ws of this.ctx.getWebSockets()) {
      try { ws.close(1008, "revoked"); } catch {}
    }
  }

  // deleteAll() drops the tables, so re-create them on every request.
  tables() {
    this.sql.exec("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)");
    this.sql.exec(
      "CREATE TABLE IF NOT EXISTS msgs (dir TEXT, seq INTEGER, expires INTEGER, stored INTEGER, body TEXT, PRIMARY KEY (dir, seq))");
  }

  get(k) {
    const r = this.sql.exec("SELECT v FROM kv WHERE k = ?", k).toArray();
    return r.length ? r[0].v : null;
  }
  set(k, v) {
    this.sql.exec("INSERT OR REPLACE INTO kv (k, v) VALUES (?, ?)", k, String(v));
  }
  count(dir) {
    return this.sql.exec("SELECT COUNT(*) AS c FROM msgs WHERE dir = ? AND expires > ?", dir, now()).toArray()[0].c;
  }

  async fetch(request) {
    this.tables();
    if (request.headers.get("Upgrade") === "websocket") return this.listen(new URL(request.url));
    const { body, query } = await request.json();
    switch (request.headers.get("x-route")) {
      case "RATE": return this.rate(request.headers.get("x-ip"));
      case "POST /pair/start": return this.pairStart(body);
      case "POST /pair/finish": return this.pairFinish(body);
      case "POST /send": return this.send(body);
      case "GET /poll": return this.poll(query);
      case "POST /ack": return this.ack(body);
    }
    return bad(404, "not found");
  }

  // Per-IP create limit, kept in this object's SQLite. Used by the "ratelimit" object only.
  rate(ip) {
    this.sql.exec("CREATE TABLE IF NOT EXISTS rl (ip TEXT, t INTEGER)");
    const t = now();
    this.sql.exec("DELETE FROM rl WHERE t <= ?", t - CREATE_WINDOW_S);
    const c = this.sql.exec("SELECT COUNT(*) AS c FROM rl WHERE ip = ?", ip).toArray()[0].c;
    if (c >= CREATE_LIMIT) return bad(429, "too many pairings");
    this.sql.exec("INSERT INTO rl (ip, t) VALUES (?, ?)", ip, t);
    return json({ ok: true });
  }

  fresh(ts, skew = SKEW_S) {
    return Number.isInteger(ts) && Math.abs(now() - ts) <= skew;
  }

  async pairStart(b) {
    const op = b.op || "create";
    if (op === "create") {
      if (this.get("state")) return bad(409, "pair exists");
      const need = ["mac_sign", "mac_box", "token_hash", "sig"];
      if (need.some((k) => typeof b[k] !== "string")) return bad(400, "missing field");
      const msg = `pair-start|${b.pair_id}|${b.mac_sign}|${b.mac_box}|${b.token_hash}`;
      if (!(await verify(b.mac_sign, msg, b.sig))) return bad(401, "bad signature");
      this.set("mac_sign", b.mac_sign);
      this.set("mac_box", b.mac_box);
      this.set("token_hash", b.token_hash);
      this.set("token_exp", now() + TOKEN_S);
      this.set("state", "pending");
      this.set("tries", 0);
      this.set("last_seq_mac", 0);
      this.set("last_seq_phone", 0);
      await this.ctx.storage.setAlarm(Date.now() + (TOKEN_S + 5) * 1000);
      return json({ ok: true, expires: now() + TOKEN_S });
    }
    // check and revoke are signed by the Mac key
    const macSign = this.get("mac_sign");
    if (!macSign) return bad(404, "unknown pair");
    if (!this.fresh(b.ts) || typeof b.sig !== "string") return bad(400, "bad request");
    if (!(await verify(macSign, `pair-${op}|${b.pair_id}|${b.ts}`, b.sig))) return bad(401, "bad signature");
    if (op === "check") {
      return json({ ok: true, state: this.get("state"),
        phone_sign: this.get("phone_sign"), phone_box: this.get("phone_box") });
    }
    if (op === "revoke") {
      await this.ctx.storage.deleteAlarm();
      await this.ctx.storage.deleteAll();
      this.closeSockets();
      this.waiters.mac.concat(this.waiters.phone).forEach((r) => r());
      return json({ ok: true });
    }
    return bad(400, "bad op");
  }

  async pairFinish(b) {
    if (this.get("state") !== "pending") return bad(409, "not pending");
    if (now() > Number(this.get("token_exp"))) return bad(410, "token expired");
    const need = ["token", "phone_sign", "phone_box", "sig"];
    if (need.some((k) => typeof b[k] !== "string")) return bad(400, "missing field");
    const tries = Number(this.get("tries")) + 1;
    this.set("tries", tries);
    if (tries > 5) { this.set("token_exp", 0); return bad(410, "token burnt"); }
    if ((await sha256hex(b.token)) !== this.get("token_hash")) return bad(403, "bad token");
    const msg = `pair-finish|${b.pair_id}|${b.phone_sign}|${b.phone_box}|${b.token}`;
    if (!(await verify(b.phone_sign, msg, b.sig))) return bad(401, "bad signature");
    this.set("phone_sign", b.phone_sign);
    this.set("phone_box", b.phone_box);
    this.set("token_hash", "");   // one use
    this.set("state", "paired");
    return json({ ok: true, mac_sign: this.get("mac_sign"), mac_box: this.get("mac_box") });
  }

  async send(e) {
    if (this.get("state") !== "paired") return bad(404, "unknown pair");
    if (e.from !== "mac" && e.from !== "phone") return bad(400, "bad sender");
    if (!Number.isInteger(e.seq) || !Number.isInteger(e.expires)) return bad(400, "bad envelope");
    for (const k of ["nonce", "ciphertext", "sig"]) if (typeof e[k] !== "string") return bad(400, "bad envelope");
    if (e.ciphertext.length > 40000) return bad(413, "too large");
    const msg = [e.pair_id, e.from, e.seq, e.expires, e.nonce, e.ciphertext].join("|");
    if (!(await verify(this.get(`${e.from}_sign`), msg, e.sig))) return bad(401, "bad signature");
    const lastSeq = Number(this.get(`last_seq_${e.from}`));
    if (e.seq <= lastSeq) return bad(409, "seq not above last");
    if (e.seq > lastSeq + MAX_SEQ_JUMP) return bad(400, "seq too far ahead");
    if (e.expires <= now()) return bad(410, "expired");
    const dest = e.from === "mac" ? "phone" : "mac";
    if (this.count(dest) >= MAX_MAILBOX) return bad(429, "mailbox full");
    this.sql.exec("INSERT INTO msgs (dir, seq, expires, stored, body) VALUES (?, ?, ?, ?, ?)",
      dest, e.seq, e.expires, now(), JSON.stringify(e));
    this.set(`last_seq_${e.from}`, e.seq);
    this.waiters[dest].splice(0).forEach((r) => r());
    if (dest === "mac") this.nudge();
    if ((await this.ctx.storage.getAlarm()) === null) await this.ctx.storage.setAlarm(Date.now() + 3600 * 1000);
    return json({ ok: true, seq: e.seq });
  }

  mailbox(dir, after) {
    return this.sql.exec(
      "SELECT body FROM msgs WHERE dir = ? AND seq > ? AND expires > ? AND stored > ? ORDER BY seq LIMIT 100",
      dir, after, now(), now() - KEEP_S).toArray().map((r) => JSON.parse(r.body));
  }

  async poll(q) {
    if (this.get("state") !== "paired") return bad(404, "unknown pair");
    const from = q.from;
    if (from !== "mac" && from !== "phone") return bad(400, "bad sender");
    const after = Number.parseInt(q.after ?? "0", 10);
    const ts = Number.parseInt(q.ts ?? "", 10);
    if (!Number.isInteger(after) || !this.fresh(ts) || !q.sig) return bad(400, "bad request");
    const msg = `poll|${q.pair}|${from}|${after}|${ts}`;
    if (!(await verify(this.get(`${from}_sign`), msg, q.sig))) return bad(401, "bad signature");
    let msgs = this.mailbox(from, after);
    const wait = Math.min(Math.max(Number.parseInt(q.wait ?? String(MAX_WAIT_S), 10) || 0, 0), MAX_WAIT_S);
    if (!msgs.length && wait > 0) {
      let wake;
      const woken = new Promise((r) => { wake = r; this.waiters[from].push(r); });
      await Promise.race([woken, new Promise((r) => setTimeout(r, wait * 1000))]);
      this.waiters[from] = this.waiters[from].filter((r) => r !== wake);
      if (this.get("state") !== "paired") return bad(404, "unknown pair");
      msgs = this.mailbox(from, after);
    }
    return json({ ok: true, messages: msgs });
  }

  async ack(b) {
    if (this.get("state") !== "paired") return bad(404, "unknown pair");
    if ((b.from !== "mac" && b.from !== "phone") || !Number.isInteger(b.upto) || !this.fresh(b.ts)
        || typeof b.sig !== "string") return bad(400, "bad request");
    const msg = `ack|${b.pair_id}|${b.from}|${b.upto}|${b.ts}`;
    if (!(await verify(this.get(`${b.from}_sign`), msg, b.sig))) return bad(401, "bad signature");
    this.sql.exec("DELETE FROM msgs WHERE dir = ? AND seq <= ?", b.from, b.upto);
    return json({ ok: true });
  }

  async alarm() {
    const t = now();
    if (this.get("state") === "pending" && t > Number(this.get("token_exp"))) {
      await this.ctx.storage.deleteAll();   // pairing never finished
      return;
    }
    this.sql.exec("DELETE FROM msgs WHERE stored < ? OR expires <= ?", t - KEEP_S, t);
    const left = this.sql.exec("SELECT COUNT(*) AS c FROM msgs").toArray()[0].c;
    if (left > 0) await this.ctx.storage.setAlarm(Date.now() + 3600 * 1000);
  }
}
