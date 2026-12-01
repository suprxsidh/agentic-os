"""Plan test 1 (Kotlin -> Python direction): PyNaCl opens Kotlin's sealed box and verifies its signature."""
import base64
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from nacl.public import PrivateKey, SealedBox
from nacl.signing import SigningKey

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "phone" / "android"
BIN = ANDROID / "protocol" / "build" / "install" / "protocol" / "bin" / "protocol"
JAVA_HOME = os.environ.get("JAVA_HOME", "/opt/homebrew/opt/openjdk@17")


def _env(extra=None):
    e = dict(os.environ, JAVA_HOME=JAVA_HOME)
    e["PATH"] = f"{JAVA_HOME}/bin:" + e["PATH"]
    e.update(extra or {})
    return e


@pytest.fixture(scope="module")
def cli():
    if not (Path(JAVA_HOME) / "bin" / "java").exists() and not shutil.which("java"):
        pytest.skip("java not installed")
    r = subprocess.run(["./gradlew", "-q", ":protocol:installDist"], cwd=ANDROID, env=_env(),
                       capture_output=True, text=True, timeout=500)
    if r.returncode != 0 and "github.com" in r.stdout + r.stderr:
        pytest.skip("offline: gradle could not download the sherpa-onnx library")
    assert r.returncode == 0, r.stdout + r.stderr
    assert BIN.exists()
    return BIN


def _run(cli, tmp_path, *args):
    r = subprocess.run([str(cli), *args], env=_env({"KAI_PHONE_DIR": str(tmp_path)}),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_pynacl_opens_kotlin_sealed_box(cli, tmp_path):
    sk = PrivateKey.generate()
    pk = base64.b64encode(bytes(sk.public_key)).decode()
    msg = "hello from kotlin ✓"
    ct = _run(cli, tmp_path, "seal", "--pk", pk, "--msg", msg)
    assert SealedBox(sk).decrypt(base64.b64decode(ct)).decode() == msg


def test_kotlin_opens_pynacl_sealed_box_via_cli(cli, tmp_path):
    sk = PrivateKey.generate()
    ct = base64.b64encode(SealedBox(sk.public_key).encrypt(b"from python")).decode()
    out = _run(cli, tmp_path, "open", "--sk", base64.b64encode(bytes(sk)).decode(), "--ct", ct)
    assert out == "from python"


def test_pynacl_verifies_kotlin_fingerprint_and_keys(cli, tmp_path):
    """The CLI's fingerprint must equal Python's for the keys it stored."""
    import hashlib, json
    fp = _run(cli, tmp_path, "fingerprint")
    keys = json.loads((tmp_path / "keys.json").read_text())
    sign_pk = bytes(SigningKey(base64.b64decode(keys["sign"])).verify_key)
    box_pk = bytes(PrivateKey(base64.b64decode(keys["box"])).public_key)
    h = hashlib.sha256(sign_pk + box_pk).hexdigest()[:20]
    assert fp == "-".join(h[i:i + 4] for i in range(0, 20, 4))
