"""Smoke check for phone block 4 step 2. Stubs wezterm and the relay: types into nothing.
Run: UV_PROJECT=/Users/Suprasidh/agentic-os uv run python scripts/phone_sessions_smoke.py"""
import json, os, tempfile, time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["PHONE_LOG_PATH"] = str(tmp / "log.jsonl")
os.environ["AGENTIC_STATE"] = str(tmp)
from agentic_os import claude_sessions as cs, phone_link as pl

PROMPT = "text " + "x" * 300 + "\n" + "─" * 40 + "\n❯ \n" + "─" * 40 + "\n"
st = {"screen": PROMPT, "sent": [], "cmds": ["claude"]}

def fake(*a, input_text=None):
    if a[0] == "list":
        return json.dumps([{"pane_id": 7, "title": "t", "cwd": "file://h" + str(Path.home()) + "/proj", "tty_name": "/dev/x"}])
    if a[0] == "get-text":
        return st["screen"]
    if a[0] == "send-text":
        st["sent"].append(list(a[1:])); return ""
    raise AssertionError(a)

cs._wezterm, cs._foreground_commands = fake, lambda t: st["cmds"]
h = cs.handle_phone_message
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or c
res = []
r = h({"type": "sessions"}); res.append(ok(r["ok"] and r["sessions"][0]["state"] == "idle" and r["sessions"][0]["folder"] == "~/proj", f"sessions {r}"[:90]))
r = h({"type": "tail", "pane": 7, "n": 500}); res.append(ok(r["ok"] and len(r["lines"]) <= 60 and all(len(x) <= 400 for x in r["lines"]), "tail clamps"))
res.append(ok(not h({"type": "tail", "pane": "7"})["ok"], "tail bad pane refused"))
for kw in ({"key": "1"}, {"text": "1"}, {"key": "Enter"}, {"key": "2", "tap": "true"}, {"key": "2", "tap": 1}):
    res.append(ok(not h({"type": "say", "pane": 7, **kw})["ok"] and not st["sent"], f"no tap refused {kw}"))
res.append(ok(h({"type": "say", "pane": 7, "key": "1", "tap": True})["ok"] and st["sent"], "tap key sent"))
st["sent"].clear()
res.append(ok(h({"type": "say", "pane": 7, "text": "hello"})["ok"], "free text sent"))
res.append(ok(not h({"type": "say", "pane": 7, "text": "a", "key": "1", "tap": True})["ok"], "text+key refused"))
st["cmds"] = ["zsh"]; st["sent"].clear()
res.append(ok(not h({"type": "say", "pane": 7, "text": "ls"})["ok"] and not st["sent"], "shell pane refused"))
st["cmds"] = ["claude"]
cs._get_text = lambda *a: (_ for _ in ()).throw(RuntimeError("boom"))
res.append(ok(not h({"type": "say", "pane": 7, "text": "x"})["ok"], "unexpected error contained"))

# drain path with a stubbed relay
sent = []
env = lambda s, m: {"seq": s, "expires": int(time.time()) + 99, "_m": m}
msgs = [env(1, {"type": "tail", "pane": 7, "n": 5}), env(2, {"type": "say", "pane": 7, "text": "sk-" + "a" * 30})]
pair = {"last_seen_seq": 0}
pl.retry_pending_revoke = lambda: None; pl._paired = lambda: pair; pl._save_pair = lambda p: pair.update(p)
pl._poll = lambda *a: msgs; pl._ack = lambda *a: None; pl.verify_envelope = lambda p, e: True
pl.open_envelope = lambda p, e: e["_m"]; pl.send = lambda m, ttl=0: sent.append((m, ttl)) or 1
cs._get_text = lambda pid, n: PROMPT
r = pl._drain_locked(0)
res.append(ok(r["claude"] == 2 and [m["ack"] for m, _ in sent] == [1, 2] and sent[0][1] == 3600, f"drain replies {r}"))
rows = [json.loads(x) for x in (tmp / "log.jsonl").read_text().splitlines()]
rec = [x for x in rows if x["kind"] == "received" and x["type"] == "say"][0]
res.append(ok(rec["message"]["text"] == "[redacted]", "received secret text redacted in log"))
lg = pl._loggable({"type": "tail_reply", "lines": ["y" * 500]})
res.append(ok(len(lg["lines"][0]) == 200, "log cuts lines to 200"))
print("ALL PASS" if all(res) else "SOME FAIL")
