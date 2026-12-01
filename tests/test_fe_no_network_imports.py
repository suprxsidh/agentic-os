import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "friction_engine"
BANNED = {"socket", "requests", "httpx", "urllib", "http"}


def bad_imports(source: str) -> list:
    out = []
    for n in ast.walk(ast.parse(source)):
        mods = []
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            mods = [n.module]
        out += [m for m in mods if m.split(".")[0] in BANNED]
    return out


def test_only_sandbox_imports_network_libraries():
    bad = {p.name: b for p in sorted(SRC.glob("*.py"))
           if p.name != "sandbox.py" and (b := bad_imports(p.read_text()))}
    assert not bad, bad


def test_new_modules_exist_and_are_scanned():
    assert (SRC / "present.py").exists() and (SRC / "llm_gateway.py").exists()


def test_detector_catches_banned_imports():
    for src in ("import socket", "import http.client", "from urllib.request import x",
                "import requests", "from httpx import get"):
        assert bad_imports(src)
    assert not bad_imports("import json\nfrom . import x")
