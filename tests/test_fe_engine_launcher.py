import os
import subprocess
import sys
from pathlib import Path
from friction_engine import launcher, sandbox, killswitch

SRC = str(Path(__file__).resolve().parent.parent / "src")


def test_engine_argv_is_sandboxed():
    a = launcher.engine_argv(4321)
    assert a[0] == sandbox.SANDBOX_EXEC and a[1] == "-p"
    assert a[-4:] == ["-m", "friction_engine.engine", "--probe-port", "4321"]


def test_no_data_modules_imported():
    code = ("import sys, friction_engine.launcher\n"
            "bad=[m for m in ('friction_engine.store','friction_engine.tokens',"
            "'friction_engine.keys','friction_engine.engine','nacl') if m in sys.modules]\n"
            "bad+= [m for m in sys.modules if m.startswith('friction_engine.collect_')]\n"
            "print(bad)")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=SRC))
    assert r.stdout.strip() == "[]", r.stdout + r.stderr


class P:
    def __init__(self, argv, alive=True):
        self.argv, self.alive, self.term = argv, alive, False

    def poll(self):
        return None if self.alive else 1

    def terminate(self):
        self.term = True


def test_restart_cap_sets_kill(tmp_path):
    spawned = []

    def spawn(argv):
        p = P(argv, alive=False)
        spawned.append(p)
        return p
    t = [0.0]
    r = launcher.supervise(tmp_path, 1, spawn=spawn, now_fn=lambda: t[0],
                           sleep_fn=lambda s: t.__setitem__(0, t[0] + s), max_loops=50)
    assert r == "killed" and killswitch.is_killed(tmp_path)
    assert len(spawned) == 1 + launcher.MAX_RESTARTS_PER_HOUR


def test_fetch_every_15_min_and_stop_on_kill(tmp_path):
    spawned = []

    def spawn(argv):
        p = P(argv, alive='fetch_gh' not in ' '.join(argv))
        spawned.append(p)
        return p
    t = [0.0]

    def sleep(s):
        t[0] += s
        if t[0] > 1900:
            killswitch.kill(tmp_path, "t")
    r = launcher.supervise(tmp_path, 1, spawn=spawn, now_fn=lambda: t[0],
                           sleep_fn=sleep, tick_s=60)
    assert r == "killed"
    fetches = [p for p in spawned if "friction_engine.fetch_gh" in p.argv]
    assert len(fetches) == 2
    assert spawned[0].term
