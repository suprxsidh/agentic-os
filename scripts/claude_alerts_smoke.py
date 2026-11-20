"""Smoke: AlertWatcher on a fixture events file, send/pair stubbed. No network."""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agentic_os import claude_alerts as ca, phone_link as pl

sent = []
pl.load_pair = lambda: {"state": "paired"}
pl.send = lambda m, ttl=0: sent.append((m, ttl)) or len(sent)
pl.log_event = lambda *a, **k: None
t = [1000.0]
d = Path(tempfile.mkdtemp()); f = d / "ev.jsonl"
row = lambda **k: json.dumps({"ts": 1, "session_id": "s1", "pane_id": "7", "cwd": "/x/proj", "event": "Notification", "text": "needs permission", **k}) + "\n"
f.write_text(row())                      # old event: must not fire
w = ca.AlertWatcher(f, clock=lambda: t[0])
assert w.poll() == 0
with open(f, "a") as o:
    o.write(row(text="Claude is waiting for your input"))  # idle: skip
    o.write(row(event="Stop"))                              # not a Notification
    o.write(row())                                          # alert
    o.write(row())                                          # same session <120 s: skip
    o.write(row(session_id="s2", pane_id=""))               # other session, no pane
    o.write("{partial")                                     # partial line: wait
assert w.poll() == 2, sent
m = sent[0][0]
assert m == {"type": "alert", "session_id": "s1", "pane": 7, "folder": "proj", "is_work": False, "text": "Claude needs you"}, m
assert sent[1][0]["pane"] == -1 and sent[0][1] == 3600
t[0] += 130
with open(f, "a") as o:
    o.write('"}\n'); o.write(row())
assert w.poll() == 1
pl.load_pair = lambda: None              # unpaired: nothing, no crash
with open(f, "a") as o: o.write(row(session_id="s3"))
assert w.poll() == 0
print("ok", len(sent), json.dumps(m))
