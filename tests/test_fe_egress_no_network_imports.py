import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "friction_engine"
SKIP = {"sender.py", "fetch_gh.py"}
BANNED = {"socket", "ssl", "http", "urllib", "httpx", "requests", "aiohttp",
          "websocket", "asyncio", "smtplib", "ftplib", "telnetlib", "xmlrpc"}
# sandbox.py needs socket only for the egress self-test that proves the block.
ALLOW = {"sandbox.py": {"socket"}}
CMD = re.compile(r"^(curl|wget|nc|ssh|scp|gh)(\s|$)")


def _docstrings(tree):
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            b = n.body
            if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant):
                ids.add(id(b[0].value))
    return ids


def violations(path: Path, source: str):
    tree = ast.parse(source)
    allowed = ALLOW.get(path.name, set())
    docs = _docstrings(tree)
    out = []
    for n in ast.walk(tree):
        mods = []
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            mods = [n.module]
        for m in mods:
            top = m.split(".")[0]
            if top in BANNED and top not in allowed:
                out.append(f"{path.name}: imports {m}")
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            s = n.value.strip()
            if CMD.match(s) or ("osascript" in s and "do shell script" in s):
                out.append(f"{path.name}: command string {s[:40]!r}")
    return out


def test_no_network_imports_or_commands():
    bad = []
    for p in sorted(SRC.glob("*.py")):
        if p.name not in SKIP:
            bad += violations(p, p.read_text())
    assert not bad, bad


def test_scanner_catches_violations():
    assert violations(Path("x.py"), "import socket")
    assert violations(Path("x.py"), "from urllib.request import urlopen")
    assert violations(Path("x.py"), "x='curl http://a'")
    assert violations(Path("x.py"), "x='osascript -e \"do shell script 1\"'")
    assert not violations(Path("x.py"), "import json\nx='ghost'")
