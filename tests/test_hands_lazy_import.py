"""Guard: the hands import path must not load the anthropic SDK (0.2 s on every command)."""
import subprocess
import sys


def test_import_hands_does_not_load_anthropic():
    code = "import sys, agentic_os.hands; sys.exit(1 if 'anthropic' in sys.modules else 0)"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr or "anthropic was imported by agentic_os.hands"
